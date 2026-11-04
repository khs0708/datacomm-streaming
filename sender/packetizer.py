import struct
import time
import numpy as np
from protocol import (
    HEADER_FORMAT, MAX_PAYLOAD, VIDEO_STRIPS,
    make_flags
)
from logger import setup_logger

logger = setup_logger("packetizer")

def make_packet(media_type, seq, capture_ts, payload, frame_no=0, frag_idx=0, frag_cnt=1, cond_id=0) -> bytes:
    """30byte 헤더 + payload로 패킷 1개 생성 (MAX_PAYLOAD 초과 시 None 반환 및 경고 로그)"""
    send_ts = time.perf_counter_ns()
    
    if len(payload) > MAX_PAYLOAD:
        logger.warning(
            f"[Packetizer] Payload size exceeded limit! ({len(payload)} bytes > {MAX_PAYLOAD} bytes) - "
            f"Frame: {frame_no}, Strip: {frag_idx}/{frag_cnt}"
        )
        return None
    
    flags = make_flags(cond_id)
    header = struct.pack(
        HEADER_FORMAT,
        media_type,
        flags,
        seq,
        capture_ts,
        send_ts,
        frame_no,
        frag_idx,
        frag_cnt
    )
    return header + payload

def split_frame(frame: np.ndarray, n=VIDEO_STRIPS):
    """프레임 (240x320x3)을 가로 띠 n개로 자른 리스트 반환"""
    assert frame.shape[0] % n == 0, "Height must be divisible by strip count"
    rows = frame.shape[0] // n
    strips = [frame[i * rows:(i + 1) * rows, :] for i in range(n)]
    return strips