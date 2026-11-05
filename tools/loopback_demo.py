"""D 혼자 돌려 보는 음성 경로 통합 데모 (A·B·C 코드 없이, 한 PC의 루프백).

가짜 송신(사인파 20ms 블록) -> NetEmulator -> UDP -> 수신
    -> ClockSync / QualityMonitor / JitterBuffer -> 재생
실행:  python tools/loopback_demo.py                    (버퍼 ON/OFF를 같은 조건으로 비교, 각 8초)
       python tools/loopback_demo.py 10 100 12          (손실 10%, 지터 100ms, 12초)
       python tools/loopback_demo.py 10 100 12 speaker  (실제 스피커로 재생)
"""
import os
import socket
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ('sender', 'receiver', 'tests'):
    sys.path.insert(0, os.path.join(HERE, '..', sub))

from protocol import MEDIA_AUDIO, MEDIA_TIME_REP  # noqa: E402
from fake_bc import make_packet, parse_packet  # noqa: E402
from net_emulator import NetEmulator  # noqa: E402
from time_echo import start_echo_thread  # noqa: E402
from clock_sync import ClockSync  # noqa: E402
from quality import QualityMonitor, jitter_induced_blocks  # noqa: E402
from jitter_buffer import JitterBuffer  # noqa: E402


class _FakeStream:
    """스피커 대신 20ms 박자를 흉내 낸다. sleep 오차가 쌓이지 않게 절대 시각 기준으로 맞춘다."""
    def __init__(self):
        self._next = None

    def write(self, b):
        now = time.monotonic()
        self._next = now + 0.02 if self._next is None else self._next + 0.02
        wait = self._next - now
        if wait > 0:
            time.sleep(wait)


def _udp_socket():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if hasattr(socket, 'SIO_UDP_CONNRESET'):        # 윈도우: 닫힌 포트로 보낸 뒤 recvfrom 오류 방지
        s.ioctl(socket.SIO_UDP_CONNRESET, False)
    return s


def run(loss_pct, jitter_ms, buffer_on, seconds=8, delay_ms=60, conceal='silence', speaker=False):
    if speaker:
        import player
        pa, out = player.open_speaker_stream()
    else:
        import types
        sys.modules.setdefault('pyaudio', types.ModuleType('pyaudio'))
        import player
        pa, out = None, _FakeStream()
    blocks = player.make_tone_blocks(1)

    rx = _udp_socket()
    rx.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 << 20)
    rx.bind(('127.0.0.1', 0))
    rx.settimeout(0.05)
    tx = _udp_socket()
    tx.bind(('127.0.0.1', 0))
    echo_th, echo_stop = start_echo_thread(tx)
    emu = NetEmulator(lambda b: tx.sendto(b, rx.getsockname()), loss_rate=loss_pct / 100,
                      jitter_ms=jitter_ms, seed=7, cond_id=1)

    jb = JitterBuffer(delay_ms=delay_ms, enabled=buffer_on, conceal=conceal)
    qm = QualityMonitor()
    cs = ClockSync(rx)
    cs.set_peer(tx.getsockname())
    cs.start(0.5)
    pt = player.PlaybackThread(jb, out)
    stop = threading.Event()

    def sender():
        t0 = time.monotonic()
        for seq in range(int(seconds * 50)):
            if stop.is_set():
                break
            pcm = blocks[seq % len(blocks)]
            emu.send(make_packet(MEDIA_AUDIO, seq, time.perf_counter_ns(), pcm, cond_id=1))
            wait = t0 + (seq + 1) * 0.02 - time.monotonic()
            if wait > 0:
                time.sleep(wait)

    def receiver():
        while not stop.is_set():
            try:
                data, addr = rx.recvfrom(2048)
            except (socket.timeout, ConnectionResetError):
                continue
            now = time.perf_counter_ns()
            p = parse_packet(data)
            if p is None:
                continue
            if p['media_type'] == MEDIA_TIME_REP:
                cs.handle_reply(data)
            elif p['media_type'] == MEDIA_AUDIO:
                qm.record_audio(p['seq'], p['send_ts'], now, cs.one_way_ms(p['send_ts'], now))
                jb.push(p['seq'], p['capture_ts'], p['payload'])

    pt.start()
    ths = [threading.Thread(target=sender), threading.Thread(target=receiver)]
    for t in ths:
        t.start()
    ths[0].join()
    # 송신이 끝난 뒤: 에뮬레이터에 남은 패킷이 다 나가고, 버퍼가 빌 때까지 기다렸다가 바로 재생을 멈춘다.
    # (끝난 뒤 빈 버퍼를 채운 블록까지 '끊김'으로 세지 않기 위해)
    deadline = time.monotonic() + (jitter_ms + delay_ms) / 1000 + 1.0
    while time.monotonic() < deadline and emu.pending() > 0:
        time.sleep(0.005)
    time.sleep(0.05)
    while time.monotonic() < deadline and jb.stats()['depth'] > 0:
        time.sleep(0.005)
    pt.stop()
    st, tot = jb.stats(), qm.totals()
    row = qm.snapshot(st)
    stop.set()
    ths[1].join()
    pt.join(timeout=1)
    emu.close()
    cs.stop()
    echo_stop.set()
    rx.close()
    tx.close()
    if pa is not None:
        out.stop_stream()
        out.close()
        pa.terminate()
    return dict(buffer='ON ' if buffer_on else 'OFF', loss=tot['loss_pct'],
                jitter=tot['jitter_ms'], delay=row['delay_ms'],
                gaps=st['gaps'], concealed=st['concealed'],
                jit_gap=jitter_induced_blocks(st['concealed'], tot['expected'] - tot['received']),
                late=st['late_dropped'], reordered=st['reordered'],
                offset_us=round(cs.offset_ns / 1e3))


def main():
    args = sys.argv[1:]
    loss = float(args[0]) if len(args) > 0 else 10
    jit = float(args[1]) if len(args) > 1 else 100
    secs = float(args[2]) if len(args) > 2 else 8
    speaker = 'speaker' in args
    print(f'손실 {loss}% / 지터 {jit}ms / {secs}초  (한 PC 루프백, 시계 offset은 0 근처여야 함)')
    for on in (False, True):
        r = run(loss, jit, on, secs, speaker=speaker)
        print(f"  버퍼 {r['buffer']}  실측손실 {r['loss']:>5}%  지터 {r['jitter']:>6}ms"
              f"  지연 {r['delay']:>6}ms"
              f"  끊김 {r['gaps']:>3}  채움블록 {r['concealed']:>3}  지터끊김 {r['jit_gap']:>3}"
              f"  늦음 {r['late']:>3}  뒤바뀜 {r['reordered']:>3}  offset {r['offset_us']}us")


if __name__ == '__main__':
    main()
