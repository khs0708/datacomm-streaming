import heapq
import random
import threading
import time

from protocol import MEDIA_AUDIO, MEDIA_VIDEO


class LossModel:
    """패킷 손실 모델.
    random : 패킷마다 독립적으로 loss_rate 확률로 버린다.
    burst  : 2상태(정상/손실) 모델. 평균 손실률은 loss_rate, 한 번 손실이 시작되면
             평균 burst_len 개가 연속으로 사라진다(와이파이의 연속 손실 재현).
    """

    def __init__(self, loss_rate=0.0, mode='random', burst_len=3.0, rng=None):
        self.rng = rng or random.Random()
        self.set(loss_rate, mode, burst_len)

    def set(self, loss_rate, mode='random', burst_len=3.0):
        self.loss_rate = min(max(float(loss_rate), 0.0), 0.9)
        self.mode = mode
        self.burst_len = max(1.0, float(burst_len))
        self._bad = False
        self.p_bg = 1.0 / self.burst_len                     # 손실 -> 정상
        L = self.loss_rate
        self.p_gb = min(1.0, L * self.p_bg / (1.0 - L)) if L > 0 else 0.0   # 정상 -> 손실

    def drop(self):
        if self.loss_rate <= 0:
            return False
        if self.mode == 'random':
            return self.rng.random() < self.loss_rate
        if self._bad:
            if self.rng.random() < self.p_bg:
                self._bad = False
        elif self.rng.random() < self.p_gb:
            self._bad = True
        return self._bad


def sample_delay_ms(delay_ms, jitter_ms, rng=random):
    """패킷 1개의 지연(ms) = 기본 지연 + 0~jitter_ms 사이 균등 분포 값."""
    return max(0.0, delay_ms + (rng.uniform(0.0, jitter_ms) if jitter_ms > 0 else 0.0))


class NetEmulator:
    """송신 소켓 앞에 끼우는 네트워크 에뮬레이터 (손실 + 지연 + 지터).

    send(packet)은 바로 반환한다. 드롭/지연은 패킷마다 따로 정하고, 실제 전송은
    백그라운드 스레드가 지연 시간이 지난 뒤 send_raw(packet)로 한다
    (송신 루프에서 sleep 하면 캡처 주기가 깨지므로). 지연이 제각각이라 도착 순서도 뒤바뀐다.
    시계 보정 패킷(MEDIA_TIME_*)은 이 클래스를 거치지 않고 소켓으로 바로 보낸다.
    실행 중에 set_params()로 값을 바꿀 수 있다(실험 러너가 호출).
    """

    def __init__(self, send_raw, loss_rate=0.0, delay_ms=0, jitter_ms=0,
                 loss_mode='random', burst_len=3.0, cond_id=0, seed=None):
        self.send_raw = send_raw
        self.rng = random.Random(seed)
        self.loss = LossModel(loss_rate, loss_mode, burst_len, self.rng)
        self.delay_ms = delay_ms
        self.jitter_ms = jitter_ms
        self.cond_id = cond_id
        self.submitted = {MEDIA_AUDIO: 0, MEDIA_VIDEO: 0}
        self.dropped = {MEDIA_AUDIO: 0, MEDIA_VIDEO: 0}
        self.sent = 0
        self._heap = []
        self._count = 0
        self._running = True
        self._cv = threading.Condition()
        self._worker = threading.Thread(target=self._run, daemon=True)
        self._worker.start()

    def set_params(self, loss_rate=None, delay_ms=None, jitter_ms=None,
                   loss_mode=None, burst_len=None, cond_id=None):
        with self._cv:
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
        """B의 송신 루프가 send_fn으로 쓰는 함수. 드롭되면 False."""
        media = packet[0]
        with self._cv:
            if media in self.submitted:
                self.submitted[media] += 1
            if self.loss.drop():
                if media in self.dropped:
                    self.dropped[media] += 1
                return False
            delay = sample_delay_ms(self.delay_ms, self.jitter_ms, self.rng)
            due = time.monotonic() + delay / 1000
            heapq.heappush(self._heap, (due, self._count, packet))
            self._count += 1
            self._cv.notify()
        return True

    def _run(self):
        while True:
            with self._cv:
                while True:
                    if not self._heap:
                        if not self._running:
                            return
                        self._cv.wait()
                        continue
                    remain = self._heap[0][0] - time.monotonic()
                    if remain <= 0:
                        packet = heapq.heappop(self._heap)[2]
                        break
                    self._cv.wait(timeout=remain)
            try:
                self.send_raw(packet)
            except OSError:
                pass
            self.sent += 1

    def pending(self):
        """지연 대기 중이라 아직 보내지 않은 패킷 수."""
        with self._cv:
            return len(self._heap)

    def stats(self):
        out = {}
        for name, m in (('audio', MEDIA_AUDIO), ('video', MEDIA_VIDEO)):
            sub, drp = self.submitted[m], self.dropped[m]
            out[name + '_submitted'] = sub
            out[name + '_dropped'] = drp
            out[name + '_loss'] = round(drp / sub, 4) if sub else 0.0
        return out

    def close(self):
        """남은 패킷을 모두 내보낸 뒤 스레드를 끝낸다."""
        with self._cv:
            self._running = False
            self._cv.notify_all()
        self._worker.join(timeout=3)
