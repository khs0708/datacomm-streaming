"""시험용 송신기. 마이크·웹캠 대신 440Hz 소리와 테스트 화면을 보낸다.

실행 (저장소 맨 위 폴더에서, 수신 프로그램을 먼저 켠다):
    python tools/fake_sender.py
    python tools/fake_sender.py --loss 10 --jitter 100 --seconds 30
    python tools/fake_sender.py --experiment quick --cond-seconds 60 --repeats 3
    python tools/fake_sender.py --peer 192.168.0.12
"""
import argparse
import math
import os
import socket
import struct
import sys
import threading
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
for sub in ('sender', 'tests'):
    sys.path.insert(0, os.path.join(HERE, '..', sub))

from protocol import (UDP_PORT, MEDIA_AUDIO, MEDIA_VIDEO, MAX_PAYLOAD,  # noqa: E402
                      AUDIO_RATE, AUDIO_BLOCK_SAMPLES, VIDEO_W, VIDEO_H, VIDEO_FPS, VIDEO_STRIPS)
from fake_bc import make_packet  # noqa: E402
from net_emulator import NetEmulator  # noqa: E402
from time_echo import start_echo_thread  # noqa: E402
from conditions import CONDITIONS, MATRIX_QUICK, MATRIX_FULL, ConditionRunner  # noqa: E402

STRIP_H = VIDEO_H // VIDEO_STRIPS


def tone_blocks(freq=440, amp=6000, seconds=1):
    blocks, t = [], 0
    for _ in range(int(seconds * 1000 / 20)):
        s = [int(amp * math.sin(2 * math.pi * freq * (t + i) / AUDIO_RATE))
             for i in range(AUDIO_BLOCK_SAMPLES)]
        t += AUDIO_BLOCK_SAMPLES
        blocks.append(struct.pack('<%dh' % AUDIO_BLOCK_SAMPLES, *s))
    return blocks


def test_frame(n):
    img = np.zeros((VIDEO_H, VIDEO_W, 3), np.uint8)
    img[:, :, 0] = np.linspace(40, 200, VIDEO_W, dtype=np.uint8)[None, :]
    img[:, :, 1] = np.linspace(60, 160, VIDEO_H, dtype=np.uint8)[:, None]
    x = (n * 8) % VIDEO_W
    cv2.rectangle(img, (x, 0), (x + 20, VIDEO_H - 1), (255, 255, 255), -1)
    cv2.putText(img, f'frame {n}', (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
    return img


def encode_strip(strip):
    for q in range(75, 14, -10):
        ok, buf = cv2.imencode('.jpg', strip, [cv2.IMWRITE_JPEG_QUALITY, q])
        if ok and len(buf) <= MAX_PAYLOAD:
            return buf.tobytes()
    return None


def parse_args():
    p = argparse.ArgumentParser(description='시험용 가짜 송신기')
    p.add_argument('--peer', default='127.0.0.1', help='수신 PC 주소')
    p.add_argument('--port', type=int, default=UDP_PORT)
    p.add_argument('--loss', type=float, default=0, help='손실률 %%')
    p.add_argument('--jitter', type=float, default=0, help='지터 ms')
    p.add_argument('--loss-mode', choices=['random', 'burst'], default='random')
    p.add_argument('--experiment', choices=['quick', 'full'], help='실험 조건 자동 변경')
    p.add_argument('--cond-seconds', type=float, default=60, help='조건 하나당 시간(초)')
    p.add_argument('--repeats', type=int, default=3)
    p.add_argument('--seconds', type=float, default=0, help='보낼 시간 (0이면 Ctrl+C까지)')
    p.add_argument('--no-video', action='store_true')
    return p.parse_args()


def main():
    args = parse_args()
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('', 0))
    dst = (args.peer, args.port)
    emu = NetEmulator(lambda b: sock.sendto(b, dst), loss_rate=args.loss / 100,
                      jitter_ms=args.jitter, loss_mode=args.loss_mode)
    echo_th, echo_stop = start_echo_thread(sock)
    stop = threading.Event()

    def audio_loop():
        blocks, seq, t0 = tone_blocks(), 0, time.monotonic()
        while not stop.is_set():
            emu.send(make_packet(MEDIA_AUDIO, seq, time.perf_counter_ns(),
                                 blocks[seq % len(blocks)], cond_id=emu.cond_id))
            seq += 1
            wait = t0 + seq * 0.02 - time.monotonic()
            if wait > 0:
                time.sleep(wait)

    def video_loop():
        seq, n, t0 = 0, 0, time.monotonic()
        while not stop.is_set():
            img, ts = test_frame(n), time.perf_counter_ns()
            for i in range(VIDEO_STRIPS):
                jpg = encode_strip(img[i * STRIP_H:(i + 1) * STRIP_H])
                if jpg is not None:
                    emu.send(make_packet(MEDIA_VIDEO, seq, ts, jpg, frame_no=n, frag_idx=i,
                                         frag_cnt=VIDEO_STRIPS, cond_id=emu.cond_id))
                seq += 1
            n += 1
            wait = t0 + n / VIDEO_FPS - time.monotonic()
            if wait > 0:
                time.sleep(wait)

    ths = [threading.Thread(target=audio_loop, daemon=True)]
    if not args.no_video:
        ths.append(threading.Thread(target=video_loop, daemon=True))
    for t in ths:
        t.start()

    runner = None
    if args.experiment:
        ids = MATRIX_QUICK if args.experiment == 'quick' else MATRIX_FULL
        total = len(ids) * args.cond_seconds * args.repeats
        print(f'[송신] 실험 {args.experiment}: 조건 {len(ids)}개 x {args.cond_seconds:g}초 x '
              f'{args.repeats}회 = 약 {total / 60:.0f}분')

        def on_change(cid, rep):
            v = CONDITIONS[cid]
            print(f"[송신] {rep}회차 조건 {cid:>2}: 손실 {v['loss_pct']}%, 지터 {v['jitter_ms']}ms")

        runner = ConditionRunner(emu, ids, seconds=args.cond_seconds, repeats=args.repeats,
                                 loss_mode=args.loss_mode, on_change=on_change)
        runner.start()
    else:
        print(f'[송신] {dst[0]}:{dst[1]} 로 전송, 손실 {args.loss:g}%, 지터 {args.jitter:g}ms')

    t0 = time.monotonic()
    try:
        while True:
            time.sleep(0.2)
            if runner is not None and runner.done.is_set():
                break
            if args.seconds and time.monotonic() - t0 >= args.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        if runner is not None:
            runner.stop()
        stop.set()
        for t in ths:
            t.join(timeout=1)
        emu.close()
        echo_stop.set()
        sock.close()
    s = emu.stats()
    print(f"[송신 종료] 음성 {s['audio_submitted']}개 중 {s['audio_dropped']}개 버림 "
          f"({s['audio_loss'] * 100:.1f}%), 영상 {s['video_submitted']}개 중 {s['video_dropped']}개 버림")


if __name__ == '__main__':
    main()
