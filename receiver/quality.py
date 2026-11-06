import csv
import os
import threading
import time

FIELDS = ['t_s', 'cond_id', 'seg', 'buffer', 'jb_delay_ms', 'conceal', 'recv_audio', 'loss_pct',
          'delay_ms', 'jitter_ms', 'fps', 'skew_ms', 'gaps', 'concealed', 'late_dropped',
          'overflow_dropped', 'depth', 'reordered']


class QualityMonitor:
    """품질 지표 계산 (손실률, 단방향 지연, 지터, FPS, A/V 시간 차이).

    - 지터는 RFC 3550 방식: 연속으로 도착한 두 음성 패킷에 대해
      D = (도착 간격) - (송신 간격),  J += (|D| - J) / 16
      두 값의 차이를 쓰므로 두 노트북의 시계 차이는 상쇄된다.
    - 손실률은 RTCP 방식: (기대한 패킷 수 - 받은 패킷 수) / 기대한 패킷 수 (1초 구간 단위).
    snapshot()은 1초마다 한 번 부르면 되고(대시보드 갱신 주기), 그 구간의 값을 dict로 돌려준다.
    여러 스레드에서 record_*()를 불러도 안전하다.
    """

    def __init__(self, clock=time.monotonic):
        self._lock = threading.Lock()
        self._clock = clock
        self._t0 = clock()
        self._last = self._t0
        self.jitter_ns = 0.0
        self._prev = None                  # (recv_ns, send_ns)
        self._base = None
        self._max_seq = None
        self._rx_total = 0
        self._snap_max = None
        self._snap_rx = 0
        self._delays = []
        self._skews = []
        self._frames = 0
        self.cond_id = 0

    def record_audio(self, seq, send_ts_ns, recv_ts_ns, delay_ms=None):
        with self._lock:
            if self._base is None:
                self._base = seq
                self._snap_max = seq - 1
            elif seq < self._base:              # 첫 패킷보다 앞 번호가 늦게 온 경우
                if self._snap_max == self._base - 1:
                    self._snap_max = seq - 1
                self._base = seq
            self._max_seq = seq if self._max_seq is None else max(self._max_seq, seq)
            self._rx_total += 1
            self._snap_rx += 1
            if self._prev is not None:
                d = (recv_ts_ns - self._prev[0]) - (send_ts_ns - self._prev[1])
                self.jitter_ns += (abs(d) - self.jitter_ns) / 16
            self._prev = (recv_ts_ns, send_ts_ns)
            if delay_ms is not None:
                self._delays.append(delay_ms)

    def record_video_shown(self, skew_ms=None):
        with self._lock:
            self._frames += 1
            if skew_ms is not None:
                self._skews.append(skew_ms)

    def snapshot(self, jb_stats=None, cond_id=0, seg=0):
        """마지막 snapshot 이후 구간의 지표 한 줄(dict)."""
        with self._lock:
            now = self._clock()
            dt = max(1e-6, now - self._last)
            expected = (self._max_seq - self._snap_max) if self._max_seq is not None else 0
            lost = max(0, expected - self._snap_rx)
            row = {
                't_s': round(now - self._t0, 1), 'cond_id': cond_id, 'seg': seg,
                'recv_audio': self._snap_rx,
                'loss_pct': round(100 * lost / expected, 2) if expected > 0 else 0.0,
                'delay_ms': (round(sum(self._delays) / len(self._delays), 1)
                             if self._delays else ''),
                'jitter_ms': round(self.jitter_ns / 1e6, 2),
                'fps': round(self._frames / dt, 1),
                'skew_ms': (round(sum(self._skews) / len(self._skews), 1)
                            if self._skews else ''),
            }
            if self._max_seq is not None:
                self._snap_max = self._max_seq
            self._snap_rx = 0
            self._delays, self._skews, self._frames = [], [], 0
            self._last = now
        s = jb_stats or {}
        for k in ('buffer', 'conceal', 'gaps', 'concealed', 'late_dropped',
                  'overflow_dropped', 'depth', 'reordered'):
            row[k] = s.get(k, '')
        row['jb_delay_ms'] = s.get('delay_ms', '')     # 지터 버퍼 설정값 (delay_ms는 네트워크 지연)
        return row

    def totals(self):
        with self._lock:
            exp = (self._max_seq - self._base + 1) if self._base is not None else 0
            return {'expected': exp, 'received': self._rx_total,
                    'loss_pct': round(100 * (exp - self._rx_total) / exp, 2) if exp else 0.0,
                    'jitter_ms': round(self.jitter_ns / 1e6, 2)}


def jitter_induced_blocks(concealed, lost_blocks):
    """지터 때문에 생긴 채움 블록 수(추정) = 전체 채움 블록 - 실제 손실 블록.
    손실로 비는 자리는 버퍼를 켜든 끄든 막을 수 없으므로, 버퍼 효과는 이 값으로 비교한다."""
    return max(0, concealed - lost_blocks)


class MetricsLogger:
    """snapshot() 결과를 CSV 한 줄씩 추가한다. B의 plot.py가 이 파일을 읽는다."""

    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        self.path = path
        self._new = not os.path.exists(path)

    def write(self, row):
        with open(self.path, 'a', newline='', encoding='utf-8') as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if self._new:
                w.writeheader()
                self._new = False
            w.writerow({k: row.get(k, '') for k in FIELDS})
