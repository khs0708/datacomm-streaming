import socket
import struct
import threading
import time

from protocol import HEADER_FORMAT, HEADER_SIZE, MEDIA_TIME_REQ, MEDIA_TIME_REP, make_flags


def start_echo_thread(sock, now_ns=time.perf_counter_ns):
    """송신 PC에서 실행. 수신 PC가 보낸 시계 확인 요청(MEDIA_TIME_REQ)에 바로 답장한다.

    sock은 송신에 쓰는 UDP 소켓과 같은 것을 쓴다(수신 PC는 미디어 패킷의 출발지 주소로 요청을 보내므로).
    답장은 에뮬레이터를 거치지 않고 소켓으로 직접 보낸다.
    반환값: (thread, stop_event)
    """
    stop = threading.Event()
    sock.settimeout(0.2)

    def run():
        while not stop.is_set():
            try:
                data, addr = sock.recvfrom(2048)
            except (socket.timeout, ConnectionResetError):
                continue        # 윈도우: 상대 포트가 닫혀 있으면 ConnectionResetError가 난다
            except OSError:
                return          # 소켓이 닫힌 경우
            t2 = now_ns()
            if len(data) < HEADER_SIZE + 8 or data[0] != MEDIA_TIME_REQ:
                continue
            t1 = struct.unpack('!Q', data[HEADER_SIZE:HEADER_SIZE + 8])[0]
            t3 = now_ns()
            hdr = struct.pack(HEADER_FORMAT, MEDIA_TIME_REP, make_flags(0), 0, 0, t3, 0, 0, 1)
            try:
                sock.sendto(hdr + struct.pack('!QQQ', t1, t2, t3), addr)
            except OSError:
                continue

    th = threading.Thread(target=run, daemon=True)
    th.start()
    return th, stop
