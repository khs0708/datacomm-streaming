"""C 파트: UDP 수신 / 헤더 해석 / 중복 제거 / 영상 띠 재조립."""
import socket
import struct
import sys
import time
from collections import deque

import cv2
import numpy as np

try:
    from .protocol import *  # noqa: F401,F403
except ImportError:  # 스크립트로 직접 실행하는 경우
    from protocol import *  # noqa: F401,F403


# ---------------------------------------------------------------- 소켓
def create_receiver_socket(port=UDP_PORT):
    """UDP 수신 소켓 생성·bind, 큰 수신 버퍼, 타임아웃 0.05초"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(('0.0.0.0', port))
    sock.settimeout(0.05)
    if sys.platform == 'win32':  # 닫힌 포트로 보낸 뒤 ConnectionResetError 방지
        try:
            sock.ioctl(getattr(socket, 'SIO_UDP_CONNRESET', -0x67FFFFF4), False)
        except Exception:
            pass
    return sock


def receive_packet(sock):
    """패킷 1개 수신. 타임아웃이면 None. (data, addr) 반환"""
    try:
        return sock.recvfrom(2048)
    except (socket.timeout, BlockingIOError, ConnectionResetError):
        return None


# ---------------------------------------------------------------- 파싱
def parse_packet(data: bytes):
    """30byte 헤더를 해석해 dict로 반환. 잘못된 패킷이면 None"""
    if len(data) < HEADER_SIZE:
        return None
    (media_type, flags, seq, capture_ts, send_ts,
     frame_no, frag_idx, frag_cnt) = struct.unpack(HEADER_FORMAT, data[:HEADER_SIZE])
    payload = data[HEADER_SIZE:]

    if media_type not in (MEDIA_AUDIO, MEDIA_VIDEO, MEDIA_TIME_REQ, MEDIA_TIME_REP):
        return None
    if flags_version(flags) != VERSION:
        return None
    if media_type == MEDIA_AUDIO and len(payload) != AUDIO_BLOCK_BYTES:
        return None
    if media_type == MEDIA_VIDEO:
        if not (1 <= len(payload) <= MAX_PAYLOAD):
            return None
        if frag_cnt == 0 or frag_idx >= frag_cnt:
            return None

    return {'media_type': media_type, 'flags': flags, 'seq': seq,
            'capture_ts': capture_ts, 'send_ts': send_ts, 'frame_no': frame_no,
            'frag_idx': frag_idx, 'frag_cnt': frag_cnt, 'payload': payload}


# ---------------------------------------------------------------- 중복 제거
class DuplicateFilter:
    """이미 받은 (media_type, seq)를 기억해 중복 패킷을 걸러낸다"""

    def __init__(self, window=1024):
        self._order = deque(maxlen=window)
        self._seen = set()

    def is_new(self, pkt):
        if pkt['media_type'] in (MEDIA_TIME_REQ, MEDIA_TIME_REP):
            return True  # 시계 보정 패킷은 seq가 항상 0 -> 필터 제외
        key = (pkt['media_type'], pkt['seq'])
        if key in self._seen:
            return False
        if len(self._order) == self._order.maxlen:
            self._seen.discard(self._order[0])  # append 시 밀려나는 가장 오래된 키
        self._order.append(key)
        self._seen.add(key)
        return True


# ---------------------------------------------------------------- 영상 조립
class VideoAssembler:
    """같은 frame_no의 띠를 모아 프레임으로 재조립. 빠진 띠는 직전 프레임의 같은 띠로 채움"""

    GRAY = 128

    def __init__(self, timeout_ms=100, strips=12):
        self.timeout = timeout_ms / 1000.0
        self.strips = strips
        self.strip_shape = (VIDEO_H // strips, VIDEO_W, 3)  # (20, 320, 3)
        self.pending = {}          # frame_no -> {"first", "capture_ts", "strips"}
        self.last = {}             # idx -> 마지막으로 성공한 띠
        self.last_emitted = -1     # 마지막으로 내보낸 frame_no
        self.frames_complete = 0   # 띠가 전부 모여 완성된 프레임
        self.frames_filled = 0     # 빠진 띠를 채워서 내보낸 프레임
        self.frames_dropped = 0    # 이미 내보낸 것보다 오래돼서 버린 프레임

    def push(self, pkt):
        """[(capture_ts, ndarray 240×320×3)] — 이번 띠로 완성된 프레임 목록"""
        if pkt['frag_cnt'] != self.strips:
            return []
        strip = cv2.imdecode(np.frombuffer(pkt['payload'], np.uint8), cv2.IMREAD_COLOR)
        if strip is None or strip.shape != self.strip_shape:
            return []

        fno = pkt['frame_no']
        entry = self.pending.get(fno)
        if entry is None:
            entry = self.pending[fno] = {"first": time.monotonic(),
                                         "capture_ts": pkt['capture_ts'], "strips": {}}
        entry["strips"][pkt['frag_idx']] = strip

        if len(entry["strips"]) == self.strips:
            out = self._emit(fno)
            return [out] if out else []
        return []

    def flush_expired(self):
        """100ms가 지난 미완성 프레임을 채워서 [(capture_ts, ndarray)]로 반환"""
        now = time.monotonic()
        expired = sorted(f for f, e in self.pending.items() if now - e["first"] >= self.timeout)
        out = []
        for fno in expired:
            res = self._emit(fno)
            if res:
                out.append(res)
        return out

    def _emit(self, fno):
        entry = self.pending.pop(fno)
        if not entry["strips"]:
            return None
        if fno <= self.last_emitted:  # 이미 내보낸 프레임보다 오래됨 -> 버림
            self.frames_dropped += 1
            return None

        ordered, filled = [], False
        for idx in range(self.strips):
            s = entry["strips"].get(idx)
            if s is not None:
                self.last[idx] = s
            else:
                filled = True
                s = self.last.get(idx)
                if s is None:  # 직전 띠도 없으면 회색
                    s = np.full(self.strip_shape, self.GRAY, np.uint8)
            ordered.append(s)

        self.last_emitted = fno
        if filled:
            self.frames_filled += 1
        else:
            self.frames_complete += 1
        return entry["capture_ts"], np.vstack(ordered)


# ---------------------------------------------------------------- 단독 실행 데모
def main():
    sock = create_receiver_socket()
    dedupe, vasm = DuplicateFilter(), VideoAssembler()
    print(f"[Receiver] 수신 시작 (Port: {UDP_PORT})")
    try:
        while True:
            got = receive_packet(sock)
            if got:
                pkt = parse_packet(got[0])
                if pkt and dedupe.is_new(pkt):
                    if pkt['media_type'] == MEDIA_AUDIO:
                        print(f"[Audio] seq={pkt['seq']} size={len(pkt['payload'])}b")
                    elif pkt['media_type'] == MEDIA_VIDEO:
                        for ts, frame in vasm.push(pkt):
                            print(f"[Video 완결] ts={ts} shape={frame.shape}")
            for ts, frame in vasm.flush_expired():
                print(f"[Video 보정] ts={ts} shape={frame.shape}")
    except KeyboardInterrupt:
        print(f"\n[Receiver] 종료 complete={vasm.frames_complete} "
              f"filled={vasm.frames_filled} dropped={vasm.frames_dropped}")


if __name__ == "__main__":
    main()
