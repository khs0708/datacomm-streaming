"""TCP 비교용 송신: 30byte 헤더 + 320byte를 그대로 sendall (경계는 수신 쪽이 350byte로 끊음)."""
import socket

try:
    from .protocol import TCP_PORT
except ImportError:  # 스크립트로 직접 실행하는 경우
    from protocol import TCP_PORT


class TcpSender:
    def __init__(self, host="127.0.0.1", port=TCP_PORT):
        self.sock = socket.create_connection((host, port), timeout=3.0)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Nagle 끔

    def send(self, packet: bytes):
        self.sock.sendall(packet)

    def close(self):
        self.sock.close()

# TODO(6~8일차): D의 net_emulator.LossModel / sample_delay_ms 연결
#  - 손실로 정해진 패킷은 버리지 않고 +200ms 지연, 앞 패킷보다 먼저 보내지 않음
#  - 보낼 시각 = max(직전 패킷 보낼 시각, 지금 + 지연)
