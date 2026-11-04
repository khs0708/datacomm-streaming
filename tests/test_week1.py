import numpy as np
import struct
from protocol import HEADER_FORMAT, MEDIA_AUDIO
from packetizer import make_packet, split_frame

dummy_audio = b'X' * 320
pkt = make_packet(MEDIA_AUDIO, seq=1, capture_ts=1000, payload=dummy_audio)
print(f"패킷 길이: {len(pkt)} byte (기대값: 350)")
assert len(pkt) == 350

unpacked = struct.unpack(HEADER_FORMAT, pkt[:30])
print("언팩 결과 (media_type, flags, seq ...):", unpacked)

dummy_frame = np.zeros((240, 320, 3), dtype=np.uint8)
strips = split_frame(dummy_frame)
print(f"분할된 띠 개수: {len(strips)} (기대값: 12)")

restored_frame = np.vstack(strips)
assert np.array_equal(dummy_frame, restored_frame)
print("테스트 성공!")
