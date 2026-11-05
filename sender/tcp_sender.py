"""TCP 비교용 송신.

30byte 헤더 + 320byte를 그대로 sendall 한다 (경계는 수신 쪽이 350byte로 끊음).
UDP와 같은 조건(손실·지터)을 TCP 방식으로 흉내 낸다:
  - 패킷마다 D의 LossModel / sample_delay_ms 로 손실 여부와 지연을 정한다.
  - 손실로 정해진 패킷은 버리지 않고 RETRANS_DELAY_MS(200ms)를 더 늦게 보낸다 (재전송 흉내).
  - 앞 패킷보다 먼저 보내지 않는다: 보낼 시각 = max(직전 패킷 보낼 시각, 지금 + 지연)
    (TCP의 순서 보장 때문에 뒤 패킷까지 밀리는 head-of-line blocking)
"""
import os
import queue
import random
import socket
import sys
import threading
import time

# net_emulator.py가 'from protocol import ...' 형태라 sender/ 폴더를 import 경로에 둔다.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from net_emulator import LossModel, sample_delay_ms  # noqa: E402
from protocol import TCP_PORT  # noqa: E402

RETRANS_DELAY_MS = 200


class TcpSender:
    def __init__(self, host="127.0.0.1", port=TCP_PORT, loss_rate=0.0, delay_ms=0,
                 jitter_ms=0, loss_mode="random", burst_len=3.0,
                 retrans_delay_ms=RETRANS_DELAY_MS, cond_id=0, seed=None):
        self.sock = socket.create_connection((host, port), timeout=3.0)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Nagle 끔
        self.sock.settimeout(None)

        # self.rng 는 NetEmulator 와 똑같이 쓴다(손실 판정 -> 정상 패킷의 지연 순). 같은 seed 면 손실 패턴이 같다.
        self.rng = random.Random(seed)
        # 손실 패킷의 재전송 지연용 난수는 따로 둔다 (self.rng 의 사용 순서를 건드리지 않으려고)
        self._retx_rng = random.Random(None if seed is None else seed + 7919)
        self.loss = LossModel(loss_rate, loss_mode, burst_len, self.rng)
        self.cond_id = cond_id
        self.delay_ms = delay_ms
        self.jitter_ms = jitter_ms
        self.retrans_delay_ms = retrans_delay_ms

        self.submitted = 0
        self.retransmitted = 0      # 손실로 정해져 +200ms 늦춘 패킷 수
        self._last_due = 0.0        # 직전 패킷의 보낼 시각 (순서 보장용)
        self._lock = threading.Lock()
        self._q = queue.Queue()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def set_params(self, loss_rate=None, delay_ms=None, jitter_ms=None,
                   loss_mode=None, burst_len=None, cond_id=None):
        """실행 중 조건 변경 (NetEmulator.set_params와 같은 방식)."""
        with self._lock:
            if loss_rate is not None or loss_mode is not None or burst_len is not None:
                self.loss.set(self.loss.loss_rate if loss_rate is None else loss_rate,
                              self.loss.mode if loss_mode is None else loss_mode,
                              self.loss.burst_len if burst_len is None else burst_len)
            if delay_ms is not None:
                self.delay_ms = delay_ms
            if jitter_ms is not None:
                self.jitter_ms = jitter_ms
            if cond_id is not None:
                self.cond_id = cond_id

    def send(self, packet: bytes) -> bool:
        """바로 반환한다. 실제 전송은 백그라운드 스레드가 정해진 시각에 한다.
        NetEmulator.send 와 같은 규칙: 손실로 정해진 패킷이면 False (TCP는 버리지 않고 늦춰서 보낸다)."""
        with self._lock:
            self.submitted += 1
            lost = self.loss.drop()       # 1) 손실 여부 먼저 (NetEmulator.send와 같은 순서)
            if lost:
                # TCP는 버리지 않고 재전송 지연만 더한다
                delay = self.retrans_delay_ms + sample_delay_ms(
                    self.delay_ms, self.jitter_ms, self._retx_rng)
                self.retransmitted += 1
            else:                         # 2) 손실이 아닐 때만 기본 난수열에서 지연 추첨
                delay = sample_delay_ms(self.delay_ms, self.jitter_ms, self.rng)
            due = max(self._last_due, time.monotonic() + delay / 1000.0)
            self._last_due = due
            self._q.put((due, packet))
        return not lost

    def _run(self):
        while True:
            item = self._q.get()
            if item is None:
                return
            due, packet = item
            wait = due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                self.sock.sendall(packet)
            except OSError:
                return

    def stats(self):
        return {"tcp_submitted": self.submitted, "tcp_retransmitted": self.retransmitted}

    def close(self):
        """남은 패킷을 모두 보낸 뒤 연결을 닫는다."""
        self._q.put(None)
        self._worker.join(timeout=10)
        try:
            self.sock.close()
        except OSError:
            pass
