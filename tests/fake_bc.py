"""D 혼자 시험하기 위한 가짜 B·C 함수 (테스트 전용).

B의 make_packet, C의 parse_packet이 아직 없을 때 D의 코드(루프백 데모, 테스트)를 돌리려고 만든 최소 버전이다.
실제 프로그램에서는 B의 packetizer.make_packet, C의 udp_receiver.parse_packet을 쓴다.
B·C는 자기 함수가 같은 입력에서 이것과 같은 결과(시각 필드 제외)를 내는지 비교하는 데만 쓴다.
"""
import struct
import time

from protocol import HEADER_FORMAT, HEADER_SIZE, make_flags

_KEYS = ('media_type', 'flags', 'seq', 'capture_ts', 'send_ts', 'frame_no', 'frag_idx', 'frag_cnt')


def make_packet(media_type, seq, capture_ts, payload, frame_no=0, frag_idx=0, frag_cnt=1, cond_id=0):
    hdr = struct.pack(HEADER_FORMAT, media_type, make_flags(cond_id), seq, capture_ts,
                      time.perf_counter_ns(), frame_no, frag_idx, frag_cnt)
    return hdr + payload


def parse_packet(data):
    if len(data) < HEADER_SIZE:
        return None
    pkt = dict(zip(_KEYS, struct.unpack(HEADER_FORMAT, data[:HEADER_SIZE])))
    pkt['payload'] = data[HEADER_SIZE:]
    return pkt
