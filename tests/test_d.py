"""D 파트 단위 테스트. 실행: python tests/test_d.py  (마지막에 'ALL OK (21 groups)'가 나오면 통과)

장치(스피커·마이크)와 두 번째 노트북 없이 돈다. PyAudio가 없어도 가짜 모듈로 대신한다.
"""
import csv
import os
import random
import socket
import struct
import sys
import tempfile
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ('sender', 'receiver', 'tests'):
    sys.path.insert(0, os.path.join(HERE, '..', sub))
sys.modules.setdefault('pyaudio', types.ModuleType('pyaudio'))

from protocol import (HEADER_FORMAT, HEADER_SIZE, MEDIA_AUDIO, MEDIA_VIDEO,  # noqa: E402
                      MEDIA_TIME_REP, make_flags, flags_cond, flags_version, VERSION)
from fake_bc import make_packet, parse_packet  # noqa: E402
from net_emulator import LossModel, NetEmulator, sample_delay_ms  # noqa: E402
from time_echo import start_echo_thread  # noqa: E402
from conditions import (CONDITIONS, MATRIX_FULL, MATRIX_QUICK,  # noqa: E402
                        ConditionRunner, write_conditions_csv)
from jitter_buffer import JitterBuffer  # noqa: E402
from player import PlaybackThread, make_tone_blocks  # noqa: E402
from clock_sync import ClockSync  # noqa: E402
from quality import QualityMonitor, MetricsLogger, FIELDS, jitter_induced_blocks  # noqa: E402
from av_sync import VideoSync, suggest_delay_ms  # noqa: E402

GROUPS = []


def group(fn):
    GROUPS.append(fn)
    return fn


def blk(i):
    return bytes([i % 256]) * 320


def udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if hasattr(socket, 'SIO_UDP_CONNRESET'):
        s.ioctl(socket.SIO_UDP_CONNRESET, False)
    return s


# 1. 규약
@group
def protocol_constants():
    assert HEADER_SIZE == 30
    f = make_flags(17)
    assert flags_version(f) == VERSION and flags_cond(f) == 17
    assert make_flags(1) == 0x41


@group
def fake_packet_roundtrip():
    p = make_packet(MEDIA_VIDEO, 7, 123456789, b'J' * 900, frame_no=3, frag_idx=11, frag_cnt=12, cond_id=5)
    assert len(p) == 930
    q = parse_packet(p)
    assert (q['media_type'], q['seq'], q['capture_ts'], q['frame_no'], q['frag_idx'], q['frag_cnt']) == \
        (MEDIA_VIDEO, 7, 123456789, 3, 11, 12)
    assert flags_cond(q['flags']) == 5 and q['payload'] == b'J' * 900
    assert len(make_packet(MEDIA_AUDIO, 0, 0, blk(0))) == 350


# 2. 에뮬레이터
@group
def loss_and_delay_models():
    rng = random.Random(1)
    m = LossModel(0.1, 'random', rng=rng)
    n = 100_000
    rate = sum(m.drop() for _ in range(n)) / n
    assert abs(rate - 0.1) < 0.006, rate
    for _ in range(1000):
        d = sample_delay_ms(20, 100, rng)
        assert 20 <= d <= 120
    assert sample_delay_ms(0, 0) == 0
    assert not LossModel(0.0).drop()


@group
def burst_loss_model():
    m = LossModel(0.1, 'burst', burst_len=3.0, rng=random.Random(2))
    seq = [m.drop() for _ in range(200_000)]
    rate = sum(seq) / len(seq)
    runs, cur = [], 0
    for d in seq:
        if d:
            cur += 1
        elif cur:
            runs.append(cur)
            cur = 0
    assert abs(rate - 0.1) < 0.01, rate
    assert 2.6 < sum(runs) / len(runs) < 3.4, sum(runs) / len(runs)


@group
def emulator_non_blocking():
    got = []
    emu = NetEmulator(got.append, delay_ms=200)
    t = time.perf_counter()
    for i in range(50):
        emu.send(make_packet(MEDIA_AUDIO, i, 0, blk(i)))
    assert time.perf_counter() - t < 0.05          # send는 기다리지 않는다
    assert got == [] and emu.pending() == 50
    emu.close()
    assert len(got) == 50 and emu.pending() == 0


@group
def emulator_udp_loss_and_reorder():
    rx = udp()
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)     # 몰려 오는 패킷이 넘치지 않게
    rx.bind(('127.0.0.1', 0))
    rx.settimeout(0.5)
    tx = udp()
    emu = NetEmulator(lambda b: tx.sendto(b, rx.getsockname()), loss_rate=0.2, jitter_ms=40, seed=3)
    n = 600
    for i in range(n):
        emu.send(make_packet(MEDIA_AUDIO, i, 0, blk(i)))
    emu.close()
    seqs = []
    while True:
        try:
            seqs.append(parse_packet(rx.recvfrom(2048)[0])['seq'])
        except socket.timeout:
            break
    rx.close()
    tx.close()
    st = emu.stats()
    assert st['audio_submitted'] == n
    assert len(seqs) == n - st['audio_dropped']
    assert abs(len(seqs) / n - 0.8) < 0.05, len(seqs) / n
    assert any(b < a for a, b in zip(seqs, seqs[1:]))       # 순서가 뒤바뀐다


@group
def emulator_set_params_runtime():
    emu = NetEmulator(lambda b: None)
    emu.set_params(loss_rate=1.0, cond_id=9)
    assert emu.cond_id == 9 and emu.loss.loss_rate == 0.9      # 상한 0.9
    drops = sum(not emu.send(make_packet(MEDIA_VIDEO, i, 0, b'x')) for i in range(2000))
    assert 1650 < drops < 1950, drops
    emu.set_params(loss_rate=0, jitter_ms=300, loss_mode='burst', burst_len=4)
    assert emu.loss.mode == 'burst' and emu.loss.burst_len == 4 and emu.jitter_ms == 300
    assert all(emu.send(make_packet(MEDIA_VIDEO, i, 0, b'x')) for i in range(100))
    assert emu.stats()['video_submitted'] == 2100
    emu.set_params(jitter_ms=0)
    emu.close()


# 3. 실험 조건
@group
def conditions_table():
    assert len(CONDITIONS) == 25 and MATRIX_FULL == list(range(1, 26))
    assert len(MATRIX_QUICK) == 9
    assert CONDITIONS[1] == {'loss_pct': 0, 'jitter_ms': 0}
    assert CONDITIONS[25] == {'loss_pct': 30, 'jitter_ms': 300}
    assert CONDITIONS[13] == {'loss_pct': 10, 'jitter_ms': 100}
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'conditions.csv')
        write_conditions_csv(p)
        rows = list(csv.DictReader(open(p, encoding='utf-8')))
        assert len(rows) == 25 and rows[12] == {'cond_id': '13', 'loss_pct': '10', 'jitter_ms': '100'}


@group
def condition_runner():
    calls = []

    class FakeEmu:
        def set_params(self, **kw):
            calls.append(kw)

    r = ConditionRunner(FakeEmu(), [1, 13, 25], seconds=0.01, repeats=2, loss_mode='burst')
    r.start()
    assert r.done.wait(2)
    ids = [c['cond_id'] for c in calls]
    assert ids == [1, 13, 25, 1, 13, 25, 0], ids
    assert calls[1]['loss_rate'] == 0.1 and calls[1]['jitter_ms'] == 100 and calls[1]['loss_mode'] == 'burst'


# 4. 지터 버퍼
@group
def jb_reorder():
    jb = JitterBuffer(delay_ms=60)
    for s in [1, 0, 3, 2, 5, 4]:
        jb.push(s, s * 20_000_000, blk(s))
    out = [jb.pop() for _ in range(6)]
    assert [o[0][0] for o in out] == [0, 1, 2, 3, 4, 5]
    assert all(o[2] == 'data' for o in out) and out[3][1] == 60_000_000
    assert jb.stats()['gaps'] == 0


@group
def jb_conceal():
    for mode in ('silence', 'repeat'):
        jb = JitterBuffer(delay_ms=60, conceal=mode)
        for s in [0, 1, 2, 5, 6]:                  # 3, 4 손실
            jb.push(s, s * 20_000_000, blk(s + 1))
        out = [jb.pop() for _ in range(7)]
        kinds = [o[2] for o in out]
        assert kinds == ['data'] * 3 + ['conceal'] * 2 + ['data'] * 2, kinds
        first = out[3][0]
        assert first == (blk(3) if mode == 'repeat' else b'\x00' * 320)
        assert out[4][0] == b'\x00' * 320          # 반복은 1회만
        assert out[3][1] == 60_000_000             # 채움 블록도 시각이 20ms씩 증가
        st = jb.stats()
        assert st['gaps'] == 1 and st['concealed'] == 2 and st['repeated'] == (1 if mode == 'repeat' else 0)


@group
def jb_late_drop():
    jb = JitterBuffer(delay_ms=40)
    for s in [0, 1, 3]:
        jb.push(s, 0, blk(s))
    assert [jb.pop()[2] for _ in range(3)] == ['data', 'data', 'conceal']
    assert jb.push(2, 0, blk(2)) is False          # 차례가 지난 블록
    assert jb.push(3, 0, blk(3)) is False          # 중복
    st = jb.stats()
    assert st['late_dropped'] == 1 and st['duplicates'] == 1


@group
def jb_rebuffer():
    jb = JitterBuffer(delay_ms=60, max_conceal_run=5)
    for s in range(3):
        jb.push(s, 0, blk(s))
    for _ in range(3):
        jb.pop()
    kinds = [jb.pop()[2] for _ in range(8)]
    assert kinds == ['conceal'] * 6 + ['wait'] * 2, kinds      # 5블록 넘게 비면 멈추고 다시 모은다
    assert jb.stats()['rebuffers'] == 1
    for s in range(20, 23):                        # 다시 3블록 모이면 재개
        jb.push(s, 0, blk(s))
    assert jb.pop()[0] == blk(20)


@group
def jb_catch_up():
    jb = JitterBuffer(delay_ms=60, tol_blocks=2)
    for s in range(10):
        jb.push(s, 0, blk(s))
    played = [jb.pop()[0][0] for _ in range(6)]
    assert jb.stats()['overflow_dropped'] >= 3
    assert jb.stats()['depth'] <= 3 + 2
    assert played == sorted(played)


@group
def jb_off_and_toggle():
    jb = JitterBuffer(enabled=False)
    assert jb.pop()[2] == 'wait'
    for s in [0, 2, 1, 3]:
        jb.push(s, 0, blk(s))
    assert [jb.pop()[0][0] for _ in range(4)] == [0, 2, 1, 3]       # 도착 순서 그대로
    assert jb.stats()['reordered'] == 1
    assert jb.pop()[2] == 'conceal'
    jb.set_enabled(True)
    assert jb.stats()['buffer'] == 'on' and jb.stats()['depth'] == 0
    for s in [11, 10, 12]:
        jb.push(s, 0, blk(s))
    assert jb.pop()[0] == blk(10)
    jb.set_delay_ms(120)                           # 지연을 늘리면 다시 모은다
    assert jb.target == 6 and jb.pop()[2] == 'wait'


@group
def playback_thread():
    class FakeStream:
        def __init__(self):
            self.n = 0

        def write(self, b):
            assert len(b) == 320
            self.n += 1
            time.sleep(0.002)

    jb = JitterBuffer(delay_ms=200)                # 10블록을 한 번에 넣으므로 따라잡기가 일어나지 않게
    blocks = make_tone_blocks(0.2)
    assert len(blocks) == 10 and all(len(b) == 320 for b in blocks)
    for i, b in enumerate(blocks):
        jb.push(i, i * 20_000_000, b)
    seen = []
    pt = PlaybackThread(jb, FakeStream(), on_block=lambda ts, kind: seen.append((ts, kind)))
    pt.start()
    time.sleep(0.1)
    pt.stop()
    pt.join(1)
    assert pt.error is None
    data_ts = [ts for ts, k in seen if k == 'data']
    assert data_ts[:10] == [i * 20_000_000 for i in range(10)]


# 5. 시계 보정
@group
def clock_sync_offset():
    class S:
        def sendto(self, *a):
            pass

    rng = random.Random(4)
    clk = [10_000_000_000]
    cs = ClockSync(S(), now_ns=lambda: clk[0])
    assert cs.one_way_ms(0, 0) is None and cs.send_probe() is False
    cs.set_peer(('x', 1))
    true_off = 5_000_000_000                       # 송신 PC 시계가 5초 빠르다
    for _ in range(8):
        up, down = rng.uniform(1e6, 20e6), rng.uniform(1e6, 20e6)     # 비대칭 왕복
        t1 = clk[0]
        t2 = int(t1 + up + true_off)
        t3 = t2 + 200_000
        t4 = int(t3 - true_off + down)
        rep = struct.pack(HEADER_FORMAT, MEDIA_TIME_REP, make_flags(0), 0, 0, t3, 0, 0, 1) + \
            struct.pack('!QQQ', t1, t2, t3)
        cs.handle_reply(rep, t4)
        clk[0] += 1_000_000_000
    assert abs(cs.offset_ns - true_off) < 3_000_000, cs.offset_ns - true_off      # 3ms 이내
    send = 50_000_000_000
    recv = send - true_off + 30_000_000
    assert abs(cs.one_way_ms(send, recv) - 30) < 3
    assert cs.handle_reply(b'\x01' * 60) is None


@group
def clock_sync_loopback():
    rx = udp()
    rx.bind(('127.0.0.1', 0))
    rx.settimeout(0.3)
    tx = udp()
    tx.bind(('127.0.0.1', 0))
    th, stop = start_echo_thread(tx)
    cs = ClockSync(rx)
    cs.set_peer(tx.getsockname())
    for _ in range(5):
        cs.send_probe()
        data, _ = rx.recvfrom(2048)
        assert data[0] == MEDIA_TIME_REP
        cs.handle_reply(data)
    stop.set()
    th.join(1)
    rx.close()
    tx.close()
    assert cs.ready and abs(cs.offset_ns) < 2_000_000, cs.offset_ns     # 같은 PC는 0 근처


# 6. 품질 지표
@group
def quality_metrics():
    t = [0.0]
    qm = QualityMonitor(clock=lambda: t[0])
    for s in range(50):
        if s % 10 == 3:
            continue                               # 5개 손실
        jitter = 4_000_000 if s % 2 else 0
        qm.record_audio(s, s * 20_000_000, s * 20_000_000 + 10_000_000 + jitter, 12.0)
    for _ in range(15):
        qm.record_video_shown(30.0)
    t[0] = 1.0
    row = qm.snapshot({'buffer': 'on', 'gaps': 2, 'concealed': 5, 'late_dropped': 0,
                       'overflow_dropped': 0, 'depth': 3}, cond_id=13, seg=2)
    assert row['loss_pct'] == 10.0 and row['recv_audio'] == 45
    assert row['delay_ms'] == 12.0 and row['fps'] == 15.0 and row['skew_ms'] == 30.0
    assert 1.0 < row['jitter_ms'] < 4.0, row['jitter_ms']
    assert row['cond_id'] == 13 and row['seg'] == 2 and row['gaps'] == 2 and row['buffer'] == 'on'
    for s in range(50, 100):
        qm.record_audio(s, 0, 0)
    t[0] = 2.0
    assert qm.snapshot()['loss_pct'] == 0.0
    tot = qm.totals()
    assert tot['expected'] == 100 and tot['received'] == 95
    assert jitter_induced_blocks(12, 5) == 7 and jitter_induced_blocks(3, 5) == 0
    q2 = QualityMonitor(clock=lambda: t[0])
    for s in [1, 0, 2, 3]:                         # 1번이 0번보다 먼저 도착
        q2.record_audio(s, 0, 0)
    assert q2.totals()['loss_pct'] == 0.0 and q2.snapshot()['loss_pct'] == 0.0
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, 'r', 'm.csv')
        lg = MetricsLogger(p)
        lg.write(row)
        lg.write(row)
        rows = list(csv.reader(open(p, encoding='utf-8')))
        assert rows[0] == FIELDS and len(rows) == 3


# 7. A/V 동기화
@group
def av_sync():
    v = VideoSync()
    assert v.pick(None) == (None, None) and v.pick(0) == (None, None)
    for i in [0, 2, 1, 3]:                          # 늦게 온 프레임도 시각 순서로 정렬
        v.push(i * 66_000_000, f'f{i}')
    f, skew = v.pick(140_000_000)
    assert f == 'f2' and skew == 8.0 and v.discarded == 2
    assert v.pick(150_000_000) == (None, 18.0)       # 새 프레임이 없으면 화면 유지
    assert v.pick(250_000_000) == ('f3', 52.0)
    assert v.pick(700_000_000) == (None, 502.0) and v.stale == 1
    v2 = VideoSync(look_ahead_ms=40)
    v2.push(130_000_000, 'a')
    assert v2.pick(100_000_000)[0] == 'a'
    assert suggest_delay_ms(60, 30) == 60
    assert suggest_delay_ms(60, 80, oneway_ms=30) == 100
    assert suggest_delay_ms(100, 200, oneway_ms=30) == 120          # 150ms 예산 안에서만
    assert suggest_delay_ms(60, None) == 60


# 8. 오프라인 시뮬레이션 (역할분담서 6번 절 표와 같은 값이 나오는지)
@group
def sim_matches_document():
    sys.path.insert(0, os.path.join(HERE, '..', 'tools'))
    from sim_experiment import simulate
    off = simulate(10, 100, enabled=False)
    on = simulate(10, 100, delay_ms=60, conceal='silence')
    assert (off['gaps'], off['reordered'], off['concealed']) == (254, 1024, 320), off
    assert (on['gaps'], on['reordered'], on['concealed'], on['late_dropped']) == (275, 0, 320, 0), on
    deep = simulate(10, 300, delay_ms=200, conceal='silence')
    assert deep['late_dropped'] == 0 and deep['gaps'] == 274


if __name__ == '__main__':
    t0 = time.perf_counter()
    for i, g in enumerate(GROUPS, 1):
        g()
        print(f'[{i:2d}] {g.__name__} OK')
    assert len(GROUPS) == 21, len(GROUPS)
    print(f'ALL OK ({len(GROUPS)} groups)  {time.perf_counter() - t0:.1f}s')
