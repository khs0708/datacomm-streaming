import collections
import struct
import threading
import time

from protocol import HEADER_FORMAT, HEADER_SIZE, MEDIA_TIME_REQ, MEDIA_TIME_REP, make_flags


class ClockSync:
    """두 노트북의 시계 차이(offset) 측정 — NTP와 같은 4-시각 방식.

    수신 PC가 1초마다 요청을 보낸다.
      t1 : 수신 PC가 요청을 보낸 시각      (수신 PC 시계)
      t2 : 송신 PC가 요청을 받은 시각      (송신 PC 시계)
      t3 : 송신 PC가 답장을 보낸 시각      (송신 PC 시계)
      t4 : 수신 PC가 답장을 받은 시각      (수신 PC 시계)
    offset = ((t2-t1) + (t3-t4)) / 2   → (송신 PC 시계 - 수신 PC 시계)
    최근 window개 중 왕복 시간(rtt)이 가장 짧은 값을 쓴다.
    단방향 지연 = 받은 시각 - (보낸 시각 - offset)
      (계획서의 '받은 시각 - (보낸 시각 + θ)'에서 θ는 부호가 반대인 '수신 - 송신'으로 정의한 값이다)
    시각은 모두 time.perf_counter_ns()로 잰다.
    """

    def __init__(self, sock, now_ns=time.perf_counter_ns, window=8):
        self.sock = sock
        self.now_ns = now_ns
        self.samples = collections.deque(maxlen=window)    # (rtt_ns, offset_ns)
        self.peer = None
        self.offset_ns = 0.0
        self.ready = False
        self._stop = threading.Event()

    def set_peer(self, addr):
        """송신 PC 주소. 첫 미디어 패킷의 출발지 주소를 넣는다."""
        self.peer = addr

    def send_probe(self):
        if self.peer is None:
            return False
        t1 = self.now_ns()
        hdr = struct.pack(HEADER_FORMAT, MEDIA_TIME_REQ, make_flags(0), 0, 0, t1, 0, 0, 1)
        self.sock.sendto(hdr + struct.pack('!Q', t1), self.peer)
        return True

    def handle_reply(self, data, t4=None):
        """MEDIA_TIME_REP 패킷을 처리한다. 성공하면 현재 offset(ns), 아니면 None."""
        t4 = self.now_ns() if t4 is None else t4
        if len(data) < HEADER_SIZE + 24 or data[0] != MEDIA_TIME_REP:
            return None
        t1, t2, t3 = struct.unpack('!QQQ', data[HEADER_SIZE:HEADER_SIZE + 24])
        rtt = (t4 - t1) - (t3 - t2)
        if rtt < 0:
            return None
        self.samples.append((rtt, ((t2 - t1) + (t3 - t4)) / 2))
        self.offset_ns = min(self.samples)[1]
        self.ready = True
        return self.offset_ns

    def one_way_ms(self, send_ts_ns, recv_ts_ns):
        """단방향 지연(ms). 아직 offset을 못 구했으면 None."""
        if not self.ready:
            return None
        return (recv_ts_ns - (send_ts_ns - self.offset_ns)) / 1e6

    def start(self, period=1.0):
        def run():
            while not self._stop.wait(period):
                try:
                    self.send_probe()
                except OSError:
                    pass
        th = threading.Thread(target=run, daemon=True)
        th.start()
        return th

    def stop(self):
        self._stop.set()
