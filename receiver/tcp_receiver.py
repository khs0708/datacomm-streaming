"""TCP 비교용 수신: 정확히 350byte(헤더 30 + 음성 320)씩 끊어 읽는다."""
import socket

try:
    from .protocol import HEADER_SIZE, AUDIO_BLOCK_BYTES, TCP_PORT
except ImportError:
    from protocol import HEADER_SIZE, AUDIO_BLOCK_BYTES, TCP_PORT

AUDIO_PACKET_SIZE = HEADER_SIZE + AUDIO_BLOCK_BYTES  # 350


def create_tcp_server(port=TCP_PORT):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("0.0.0.0", port))
    srv.listen(1)
    return srv


def receive_tcp_packet(conn):
    """350byte가 모일 때까지 반복 recv. 연결이 끊기면 None."""
    buf = bytearray()
    while len(buf) < AUDIO_PACKET_SIZE:
        chunk = conn.recv(AUDIO_PACKET_SIZE - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)
