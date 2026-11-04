"""가짜 패킷 송신 (127.0.0.1:5005). 수신기를 먼저 실행해 두세요."""
import random
import socket
import struct
import time

import cv2
import numpy as np

from receiver.protocol import *  # noqa

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
dst = ("127.0.0.1", UDP_PORT)


def make_packet(media, seq, cap_ts, frame_no, idx, cnt, payload, cond=0):
    return struct.pack(HEADER_FORMAT, media, make_flags(cond), seq, cap_ts, 0,
                       frame_no, idx, cnt) + payload


def jpeg_strip(i):
    img = np.full((VIDEO_H // VIDEO_STRIPS, VIDEO_W, 3), (i * 20, 255 - i * 15, 100), np.uint8)
    return cv2.imencode(".jpg", img)[1].tobytes()


def send_frame(frame_no, seq_base, skip=(), shuffle=True):
    order = [i for i in range(VIDEO_STRIPS) if i not in skip]
    if shuffle:
        random.shuffle(order)
    for i in order:
        sock.sendto(make_packet(2, seq_base + i, time.perf_counter_ns(), frame_no,
                                i, VIDEO_STRIPS, jpeg_strip(i)), dst)
        time.sleep(0.002)


# 음성 (중복 1회 포함) + 잘못된 패킷들
a = make_packet(1, 0, 0, 0, 0, 1, bytes(320))
sock.sendto(a, dst); sock.sendto(a, dst)
sock.sendto(make_packet(1, 1, 0, 0, 0, 1, b"PCM1"), dst)                 # 길이 오류
sock.sendto(make_packet(9, 2, 0, 0, 0, 1, bytes(320)), dst)               # media_type 오류
sock.sendto(a[:1] + bytes([0x01]) + a[2:], dst)                           # 버전 오류
time.sleep(0.3)

send_frame(1, 0)                  # 순서 섞인 12띠 -> complete
time.sleep(0.3)
send_frame(2, 100, skip={2, 5, 9})  # 띠 3개 누락 -> 100ms 후 filled
time.sleep(0.3)
sock.sendto(make_packet(2, 999, 0, 1, 3, 12, jpeg_strip(3)), dst)         # 이미 내보낸 프레임의 늦은 띠
print("전송 완료")
