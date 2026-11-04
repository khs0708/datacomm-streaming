import struct

# ── 패킷 규약 ── (B가 작성한 sender/protocol.py와 동일해야 함)
# 미디어종류, 플래그, 시퀀스, 캡처시각, 송신시각, 프레임번호, 조각번호, 전체조각수
HEADER_FORMAT = '!BBIQQIHH'
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)
assert HEADER_SIZE == 30, HEADER_SIZE

UDP_PORT = 5005
TCP_PORT = 5006                        # TCP 비교용 (UDP vs TCP 측정)
MAX_PACKET = 1200                      # IP 단편화 방지: 헤더 포함 최대 크기
MAX_PAYLOAD = MAX_PACKET - HEADER_SIZE  # 1170

# media_type (헤더 첫 1byte)
MEDIA_AUDIO = 1
MEDIA_VIDEO = 2
MEDIA_TIME_REQ = 3  # 시계 보정 요청 (수신 PC -> 송신 PC)
MEDIA_TIME_REP = 4  # 시계 보정 응답 (송신 PC -> 수신 PC)

# flags (1byte) = 상위 2bit 버전, 하위 6bit 실험 조건 번호(0~63)
VERSION = 1


def make_flags(cond_id=0):
    return (VERSION << 6) | (cond_id & 0x3F)


def flags_cond(flags):
    return flags & 0x3F


def flags_version(flags):
    return flags >> 6


# ── 음성 규약 (8kHz, 16bit, mono, 20ms) ──
AUDIO_RATE = 8000
AUDIO_BLOCK_MS = 20
AUDIO_BLOCK_SAMPLES = 160
AUDIO_BLOCK_BYTES = 320

# ── 영상 규약 ──
VIDEO_W = 320
VIDEO_H = 240
VIDEO_FPS = 15
VIDEO_STRIPS = 12  # 가로 띠 개수 (띠 1개 = 20행)
