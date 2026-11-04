"""소켓 없이 parse_packet -> DuplicateFilter -> VideoAssembler를 assert로 검증."""
import struct, time
import cv2, numpy as np
from receiver.protocol import *
from receiver.udp_receiver import parse_packet, DuplicateFilter, VideoAssembler


def mk(media, seq, fno=0, idx=0, cnt=1, payload=b"", flags=None):
    f = make_flags() if flags is None else flags
    return struct.pack(HEADER_FORMAT, media, f, seq, 1000 + fno, 0, fno, idx, cnt) + payload


def jpg(i):
    img = np.full((20, 320, 3), (i * 20, 255 - i * 15, 100), np.uint8)
    return cv2.imencode(".jpg", img)[1].tobytes()


# parse_packet
assert parse_packet(mk(1, 0, payload=bytes(320)))["seq"] == 0
assert parse_packet(b"x" * 10) is None
assert parse_packet(mk(9, 0, payload=bytes(320))) is None
assert parse_packet(mk(1, 0, payload=bytes(320), flags=0x01)) is None      # 버전 0
assert parse_packet(mk(1, 0, payload=b"PCM1")) is None
assert parse_packet(mk(2, 0, cnt=12, payload=b"")) is None
assert parse_packet(mk(2, 0, cnt=12, payload=bytes(1171))) is None
assert parse_packet(mk(2, 0, cnt=12, payload=bytes(1170))) is not None
assert parse_packet(mk(4, 0)) is not None                                    # 시계 응답은 통과

# DuplicateFilter
d = DuplicateFilter(window=3)
p = lambda m, s: {"media_type": m, "seq": s}
assert d.is_new(p(1, 5)) and not d.is_new(p(1, 5)) and d.is_new(p(2, 5))
assert d.is_new(p(4, 0)) and d.is_new(p(4, 0))                               # 3/4는 항상 통과
for s in (10, 11, 12): d.is_new(p(1, s))
assert d.is_new(p(1, 5))                                                      # 오래돼서 잊힘
d = DuplicateFilter(); [d.is_new(p(1, s)) for s in range(1030)]
assert len(d._seen) == 1024

# VideoAssembler: 섞인 12띠
v = VideoAssembler(timeout_ms=100)
order = [7, 0, 11, 3, 5, 1, 9, 2, 10, 4, 8, 6]
res = []
for i in order:
    res += v.push(parse_packet(mk(2, i, 1, i, 12, jpg(i))))
assert len(res) == 1 and res[0][1].shape == (240, 320, 3) and v.frames_complete == 1

# 3띠 누락 -> 직전 띠로 채움
for i in range(12):
    if i not in (2, 5, 9):
        v.push(parse_packet(mk(2, 100 + i, 2, i, 12, jpg(i))))
assert v.flush_expired() == []
time.sleep(0.11)
out = v.flush_expired()
assert len(out) == 1 and v.frames_filled == 1

# 늦은 띠 -> 버림
v.push(parse_packet(mk(2, 999, 1, 3, 12, jpg(3))))
time.sleep(0.11); assert v.flush_expired() == [] and v.frames_dropped == 1

# 직전 띠 없으면 회색
v2 = VideoAssembler(); v2.push(parse_packet(mk(2, 0, 1, 0, 12, jpg(0))))
time.sleep(0.11); f = v2.flush_expired()[0][1]
assert (f[20:40] == 128).all() and v2.frames_filled == 1

# 디코딩 속도
t = time.perf_counter(); pk = parse_packet(mk(2, 0, 3, 0, 12, jpg(0)))
for _ in range(200): VideoAssembler().push(pk)
print(f"띠 1개 디코딩+처리 평균 {(time.perf_counter()-t)/200*1000:.2f} ms")
print("ALL PASS")
