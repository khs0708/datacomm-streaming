"""UDP vs TCP 음성 비교 측정 (C 파트).

같은 PC 안에서 같은 20ms 음성 스트림(50블록/초)을 UDP 경로와 TCP 경로로 번갈아 보내고,
수신 쪽은 똑같이 D의 JitterBuffer + QualityMonitor 로 잰다(계산 방식을 UDP/TCP가 공유).
  UDP: NetEmulator(손실 = 버림, 지터 = 도착 순서 뒤바뀜) -> UDP 소켓
  TCP: TcpSender(손실 = 버리지 않고 +200ms, 앞 패킷보다 먼저 보내지 않음) -> TCP 소켓
한 PC라 두 시계가 같으므로 단방향 지연 = 수신 시각 - send_ts (ClockSync 불필요).

실행 (저장소 맨 위 폴더에서):
    python tools/tcp_compare.py --quick                # 10초 x 1회, 동작 확인용
    python tools/tcp_compare.py                        # 60초 x 3회 (4조건 x UDP/TCP = 약 24분)
    python tools/tcp_compare.py --delay-ms 100 --conceal repeat
결과(실행할 때마다 덮어씀):
    results/udp_metrics.csv, results/tcp_metrics.csv   1초마다 한 줄 (QualityMonitor 형식)
    results/udp_vs_tcp_summary.csv                     실행(run)별 요약
    results/udp_vs_tcp_avg.csv                         조건 x 방식별 평균 (보고서 표용)
"""
import argparse
import csv
import os
import socket
import statistics
import struct
import sys
import threading
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for d in (os.path.join(ROOT, 'receiver'), os.path.join(ROOT, 'sender')):  # receiver_main.py 와 같은 방식
    sys.path.insert(0, d)
sys.modules.setdefault('pyaudio', types.ModuleType('pyaudio'))           # 스피커 없이 측정

from protocol import HEADER_FORMAT, MEDIA_AUDIO, UDP_PORT, TCP_PORT, make_flags
from udp_receiver import create_receiver_socket, receive_packet, parse_packet, DuplicateFilter
from tcp_receiver import create_tcp_server, receive_tcp_packet
from tcp_sender import TcpSender
from net_emulator import NetEmulator
from conditions import CONDITIONS
from jitter_buffer import JitterBuffer
from quality import QualityMonitor, MetricsLogger, jitter_induced_blocks
import player

# 손실 {0,10}% x 지터 {0,100}ms 에 해당하는 조건 번호 (conditions.py 기준 1, 3, 11, 13)
DEFAULT_CONDS = [c for c, v in CONDITIONS.items()
                 if v['loss_pct'] in (0, 10) and v['jitter_ms'] in (0, 100)]

SUMMARY_FIELDS = ['protocol', 'cond_id', 'loss_pct', 'jitter_ms', 'run', 'seconds', 'sent',
                  'received', 'loss_measured_pct', 'loss_events', 'delay_mean_ms', 'delay_p95_ms',
                  'delay_max_ms', 'playout_delay_ms', 'jitter_rfc3550_ms', 'gaps', 'concealed',
                  'jitter_induced', 'late_dropped', 'underruns', 'rebuffers']
AVG_FIELDS = SUMMARY_FIELDS[5:]  # seconds 이후 숫자 열


class FakeSpeaker:
    """스피커 대신 write()가 20ms씩 기다린다 (receiver_main.py 와 동일)."""

    def __init__(self):
        self._next = None

    def write(self, pcm):
        now = time.monotonic()
        self._next = now + 0.02 if self._next is None else max(self._next + 0.02, now)
        wait = self._next - now
        if wait > 0:
            time.sleep(wait)

    def stop_stream(self): pass
    def close(self): pass


def pct(values, p):
    if not values:
        return ''
    s = sorted(values)
    return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]


def run_once(proto, cond, run_no, seconds, args, logger):
    v = CONDITIONS[cond]
    loss, jit = v['loss_pct'] / 100.0, v['jitter_ms']
    seed = None if args.seed is None else args.seed * 1000 + cond * 10 + run_no

    jb = JitterBuffer(delay_ms=args.delay_ms, conceal=args.conceal)
    qm, dedupe = QualityMonitor(), DuplicateFilter()
    delays, playout, rows = [], [], []
    stop_rx = threading.Event()

    def handle(data):
        now = time.perf_counter_ns()
        pkt = parse_packet(data)
        if pkt is None or pkt['media_type'] != MEDIA_AUDIO or not dedupe.is_new(pkt):
            return
        d_ms = (now - pkt['send_ts']) / 1e6          # 단방향 지연 (같은 PC라 offset 0)
        delays.append(d_ms)
        qm.record_audio(pkt['seq'], pkt['send_ts'], now, d_ms)
        jb.push(pkt['seq'], pkt['capture_ts'], pkt['payload'])

    # ---- 수신/송신 경로 준비 ----
    if proto == 'udp':
        sock = create_receiver_socket(args.port)

        def rx_loop():
            while not stop_rx.is_set():
                got = receive_packet(sock)
                if got:
                    handle(got[0])

        tx_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        emu = NetEmulator(lambda b: tx_sock.sendto(b, ('127.0.0.1', args.port)),
                          loss_rate=loss, jitter_ms=jit, cond_id=cond, seed=seed)
        send = emu.send
    else:
        srv = create_tcp_server(args.tcp_port)
        srv.settimeout(5)

        def rx_loop():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                return
            while True:
                data = receive_tcp_packet(conn)
                if data is None:
                    break
                handle(data)
            conn.close()

        tcp = TcpSender('127.0.0.1', args.tcp_port, loss_rate=loss, jitter_ms=jit, seed=seed)
        send = tcp.send

    rx = threading.Thread(target=rx_loop, daemon=True)
    rx.start()

    def on_block(ts, kind):                          # 캡처 -> 재생 지연 (지터 버퍼 포함)
        if kind == 'data' and ts is not None:
            playout.append((time.perf_counter_ns() - ts) / 1e6)

    pt = player.PlaybackThread(jb, FakeSpeaker(), on_block=on_block)
    pt.start()

    # ---- 20ms 간격으로 seconds초 동안 송신 (절대 시각 기준) ----
    blocks = player.make_tone_blocks(seconds=2)
    flags = make_flags(cond)
    t0 = time.monotonic()
    next_snap, seq = t0 + 1.0, 0
    while seq * 0.02 < seconds:
        wait = t0 + seq * 0.02 - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        ns = time.perf_counter_ns()
        send(struct.pack(HEADER_FORMAT, MEDIA_AUDIO, flags, seq, ns, ns, 0, 0, 1)
             + blocks[seq % len(blocks)])
        seq += 1
        if time.monotonic() >= next_snap:
            next_snap += 1.0
            row = qm.snapshot(jb.stats(), cond_id=cond, seg=run_no)
            rows.append(row)
            logger.write(row)

    # 끊김 등 재생 지표는 송신이 끝난 시점에 고정한다 (그 뒤 버퍼가 비는 것은 끊김이 아님)
    final = jb.stats()

    # ---- 남은 패킷 전부 내보내고 정리 ----
    if proto == 'udp':
        loss_events = emu.stats()['audio_dropped']
        emu.close()
        time.sleep(0.3)
        stop_rx.set()
        rx.join(timeout=2)
        sock.close()
        tx_sock.close()
    else:
        loss_events = tcp.stats()['tcp_retransmitted']
        tcp.close()                                  # 대기 중인 패킷을 모두 보낸 뒤 닫음
        rx.join(timeout=5)
        srv.close()
    pt.stop()
    pt.join(timeout=1)

    tot = qm.totals()
    jit_rows = [r['jitter_ms'] for r in rows] or [tot['jitter_ms']]
    lost_blocks = max(0, tot['expected'] - tot['received'])
    return {
        'protocol': proto.upper(), 'cond_id': cond, 'loss_pct': v['loss_pct'],
        'jitter_ms': v['jitter_ms'], 'run': run_no, 'seconds': seconds, 'sent': seq,
        'received': tot['received'], 'loss_measured_pct': tot['loss_pct'],
        'loss_events': loss_events,
        'delay_mean_ms': round(statistics.mean(delays), 1) if delays else '',
        'delay_p95_ms': round(pct(delays, 95), 1) if delays else '',
        'delay_max_ms': round(max(delays), 1) if delays else '',
        'playout_delay_ms': round(statistics.mean(playout), 1) if playout else '',
        'jitter_rfc3550_ms': round(statistics.mean(jit_rows), 2),
        'gaps': final['gaps'], 'concealed': final['concealed'],
        'jitter_induced': jitter_induced_blocks(final['concealed'], lost_blocks),
        'late_dropped': final['late_dropped'], 'underruns': final['underruns'],
        'rebuffers': final['rebuffers'],
    }


def average(results):
    groups = {}
    for r in results:
        groups.setdefault((r['cond_id'], r['protocol']), []).append(r)
    out = []
    for (cond, proto), rs in sorted(groups.items()):
        a = {'protocol': proto, 'cond_id': cond, 'loss_pct': rs[0]['loss_pct'],
             'jitter_ms': rs[0]['jitter_ms'], 'runs': len(rs)}
        for k in AVG_FIELDS:
            vals = [r[k] for r in rs if r[k] != '']
            a[k] = round(statistics.mean(vals), 1) if vals else ''
        out.append(a)
    return out


def print_table(avg):
    print('\n조건 x 방식별 평균 (run 평균)')
    print('| 손실 | 지터 | 방식 | 지연 평균(ms) | 지연 p95 | 지연 최대 | 재생지연(ms) | 지터(ms) | 끊김(횟수) | 채움 블록(x20ms) | 늦어서 버림 |')
    print('|---|---|---|---|---|---|---|---|---|---|---|')
    for a in avg:
        print(f"| {a['loss_pct']}% | {a['jitter_ms']}ms | {a['protocol']} | {a['delay_mean_ms']} | "
              f"{a['delay_p95_ms']} | {a['delay_max_ms']} | {a['playout_delay_ms']} | "
              f"{a['jitter_rfc3550_ms']} | {a['gaps']} | {a['concealed']} | {a['late_dropped']} |")


def write_csv(path, fields, rows):
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)


def main():
    p = argparse.ArgumentParser(description='UDP vs TCP 음성 비교 측정')
    p.add_argument('--seconds', type=float, default=60, help='조건당 측정 시간(초)')
    p.add_argument('--repeats', type=int, default=3, help='반복 횟수')
    p.add_argument('--quick', action='store_true', help='10초 x 1회 (동작 확인용)')
    p.add_argument('--conds', type=int, nargs='+', default=DEFAULT_CONDS, help='조건 번호')
    p.add_argument('--delay-ms', type=int, default=60, help='지터 버퍼 지연 (UDP/TCP 동일)')
    p.add_argument('--conceal', choices=['silence', 'repeat'], default='silence')
    p.add_argument('--seed', type=int, default=None, help='지정하면 실행마다 같은 난수 사용')
    p.add_argument('--port', type=int, default=UDP_PORT)
    p.add_argument('--tcp-port', type=int, default=TCP_PORT)
    p.add_argument('--out-dir', default=os.path.join(ROOT, 'results'))
    args = p.parse_args()
    if args.quick:
        args.seconds, args.repeats = 10, 1

    os.makedirs(args.out_dir, exist_ok=True)
    paths = {k: os.path.join(args.out_dir, f) for k, f in
             (('udp', 'udp_metrics.csv'), ('tcp', 'tcp_metrics.csv'),
              ('sum', 'udp_vs_tcp_summary.csv'), ('avg', 'udp_vs_tcp_avg.csv'))}
    for pth in paths.values():            # 한 번 실행 = 한 번의 실험이므로 덮어쓴다
        if os.path.exists(pth):
            os.remove(pth)
    loggers = {'udp': MetricsLogger(paths['udp']), 'tcp': MetricsLogger(paths['tcp'])}

    total = len(args.conds) * args.repeats * 2
    print(f'조건 {args.conds} x {args.repeats}회 x UDP/TCP, 조건당 {args.seconds:g}초 '
          f'(예상 약 {total * (args.seconds + 1) / 60:.0f}분), 버퍼 {args.delay_ms}ms/{args.conceal}')
    results, n = [], 0
    for rep in range(1, args.repeats + 1):
        for cond in args.conds:
            for proto in ('udp', 'tcp'):      # 같은 조건을 번갈아 측정 (환경 변화 영향 최소화)
                n += 1
                r = run_once(proto, cond, rep, args.seconds, args, loggers[proto])
                results.append(r)
                print(f"[{n}/{total}] {r['protocol']} 조건{cond:>2} (손실 {r['loss_pct']}%, 지터 {r['jitter_ms']}ms) "
                      f"run{rep}: 지연 {r['delay_mean_ms']}ms, 끊김 {r['gaps']}, 늦어서 버림 {r['late_dropped']}, "
                      f"손실/재전송 {r['loss_events']}")
    avg = average(results)
    write_csv(paths['sum'], SUMMARY_FIELDS, results)
    write_csv(paths['avg'], ['protocol', 'cond_id', 'loss_pct', 'jitter_ms', 'runs'] + AVG_FIELDS, avg)
    print_table(avg)
    print(f"\n저장: {paths['sum']}\n      {paths['avg']}\n      {paths['udp']}, {paths['tcp']}")


if __name__ == '__main__':
    main()
