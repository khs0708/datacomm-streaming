import collections
import threading

BLOCK_BYTES = 320     # 20ms, 8kHz, 16bit mono
BLOCK_MS = 20


class JitterBuffer:
    """음성 지터 버퍼. push()는 수신 스레드가, pop()은 재생 스레드가 20ms마다 1번 부른다.

    pop()이 시간의 기준이다(내부에서 시계를 읽지 않는다). 그래서 오프라인 시뮬레이션과 단위 테스트가 쉽다.

    enabled=True
      - delay_ms만큼(블록 수로 환산) 모일 때까지 기다렸다가 재생을 시작한다.
      - 시퀀스 번호 순서대로 꺼낸다. 자기 차례가 지난 뒤에 도착한 블록은 버린다(late_dropped).
      - 자리가 비면 conceal 방식('silence' 무음 / 'repeat' 직전 블록 1회 반복 후 무음)으로 채운다.
      - 버퍼가 기준(delay_ms + tol_blocks)보다 쌓이면 블록을 건너뛰어 따라잡는다(overflow_dropped).
      - 비어 있는 상태가 max_conceal_run 블록 이상 이어지면 다시 모을 때까지 재생을 멈춘다(rebuffers).
    enabled=False (비교 실험용)
      - 도착한 순서대로 바로 재생한다. 순서 정렬도 대기도 없다.
    """

    def __init__(self, delay_ms=60, enabled=True, conceal='silence', tol_blocks=3,
                 max_conceal_run=10, max_blocks=50, block_ms=BLOCK_MS, block_bytes=BLOCK_BYTES):
        self.enabled = enabled
        self.conceal = conceal
        self.block_ms = block_ms
        self.block_bytes = block_bytes
        self.tol_blocks = tol_blocks
        self.max_conceal_run = max_conceal_run
        self.max_blocks = max_blocks
        self._silence = b'\x00' * block_bytes
        self._lock = threading.Lock()
        self.set_delay_ms(delay_ms)
        self._buf = {}                      # seq -> (capture_ts, pcm)   (enabled)
        self._fifo = collections.deque()    # (seq, capture_ts, pcm)     (disabled)
        self._next = None
        self._playing = False
        self._last_pcm = None
        self._last_seq = None
        self._off_started = False           # (OFF) 첫 블록을 받은 뒤에만 빈 자리를 '끊김'으로 센다
        self._run = 0                       # 연속으로 채운 블록 수
        self.current_ts = None              # 지금 재생 중인 블록의 캡처 시각(ns, 송신 PC 시계)
        # 지표
        self.played = 0
        self.concealed = 0
        self.gaps = 0                       # 끊김 횟수: 채움 구간이 시작된 횟수
        self.underruns = 0                  # 버퍼가 완전히 빈 상태에서 시작된 끊김
        self.rebuffers = 0
        self.late_dropped = 0
        self.overflow_dropped = 0
        self.duplicates = 0
        self.repeated = 0                   # 채움 블록 중 '직전 소리 반복'으로 채운 수
        self.reordered = 0                  # (OFF 전용) 순서가 뒤바뀐 채 재생된 블록 수

    # 설정
    def set_delay_ms(self, delay_ms):
        """지연 값 변경. 늘리면 그 깊이까지 다시 모은 뒤 재생한다(A/V 동기화에서 호출)."""
        with self._lock:
            self.delay_ms = delay_ms
            self.target = max(1, round(delay_ms / self.block_ms))
            if getattr(self, '_playing', False) and self.enabled and len(self._buf) < self.target:
                self._playing = False
                self.rebuffers += 1

    def set_enabled(self, enabled):
        """실행 중 ON/OFF 전환(대시보드 버튼). 쌓여 있던 블록은 비우고 처음부터 다시 시작한다."""
        with self._lock:
            self.enabled = bool(enabled)
            self._buf.clear()
            self._fifo.clear()
            self._playing = False
            self._next = None
            self._last_seq = None
            self._off_started = False
            self._run = 0

    # 수신 스레드
    def push(self, seq, capture_ts, pcm):
        with self._lock:
            if not self.enabled:
                self._fifo.append((seq, capture_ts, pcm))
                while len(self._fifo) > self.max_blocks:
                    self._fifo.popleft()
                    self.overflow_dropped += 1
                return True
            if self._next is not None and self._playing and seq < self._next:
                self.late_dropped += 1
                return False
            if seq in self._buf:
                self.duplicates += 1
                return False
            self._buf[seq] = (capture_ts, pcm)
            if len(self._buf) > self.max_blocks:
                del self._buf[min(self._buf)]
                self.overflow_dropped += 1
            return True

    # 재생 스레드: 20ms마다 1번
    def pop(self):
        """(pcm 320byte, capture_ts 또는 None, kind)를 돌려준다.
        kind: 'data'(실제 데이터) / 'conceal'(손실·지연을 채운 블록) / 'wait'(아직 모으는 중)."""
        with self._lock:
            return self._pop_off() if not self.enabled else self._pop_on()

    def _data(self, ts, pcm):
        self._run = 0
        self._last_pcm = pcm
        self.played += 1
        self.current_ts = ts
        return pcm, ts, 'data'

    def _fill(self, empty):
        if self._run == 0:
            self.gaps += 1
            if empty:
                self.underruns += 1
        self.concealed += 1
        pcm = self._silence
        if self.conceal == 'repeat' and self._run == 0 and self._last_pcm is not None:
            pcm = self._last_pcm
            self.repeated += 1
        self._run += 1
        if self.current_ts is not None:
            self.current_ts += self.block_ms * 1_000_000
        return pcm, self.current_ts, 'conceal'

    def _pop_off(self):
        if self._fifo:
            seq, ts, pcm = self._fifo.popleft()
            if self._last_seq is not None and seq < self._last_seq:
                self.reordered += 1          # 순서가 뒤바뀐 채로 재생됨 (소리가 섞인다)
            self._last_seq = seq if self._last_seq is None else max(self._last_seq, seq)
            self._off_started = True
            return self._data(ts, pcm)
        if not self._off_started:
            return self._silence, None, 'wait'
        return self._fill(empty=True)

    def _pop_on(self):
        if not self._playing:
            if len(self._buf) < self.target:
                return self._silence, None, 'wait'
            self._next = min(self._buf)
            self._playing = True
            self._run = 0
        if len(self._buf) > self.target + self.tol_blocks:       # 쌓였으면 한 칸 따라잡기
            s = min(self._buf)
            if s > self._next:
                self._next = s
            else:
                del self._buf[s]
                self._next = s + 1
            self.overflow_dropped += 1
        item = self._buf.pop(self._next, None)
        self._next += 1
        if item is not None:
            return self._data(*item)
        empty = not self._buf
        if empty and self._run + 1 > self.max_conceal_run:      # 너무 오래 비었으면 다시 모은다
            self._playing = False
            self.rebuffers += 1
        return self._fill(empty)

    # 지표
    def stats(self):
        with self._lock:
            return {
                'buffer': 'on' if self.enabled else 'off', 'delay_ms': self.delay_ms,
                'conceal': self.conceal, 'played': self.played, 'concealed': self.concealed,
                'gaps': self.gaps, 'underruns': self.underruns, 'rebuffers': self.rebuffers,
                'late_dropped': self.late_dropped, 'overflow_dropped': self.overflow_dropped,
                'duplicates': self.duplicates, 'repeated': self.repeated,
                'reordered': self.reordered,
                'depth': len(self._buf) if self.enabled else len(self._fifo),
            }
