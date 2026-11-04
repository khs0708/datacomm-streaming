import collections
import threading


class VideoSync:
    """음성을 기준 시계로 삼아 화면에 띄울 영상 프레임을 고른다.

    push(frame_ts_ns, frame): C가 조립·디코딩한 프레임을 넣는다.
    pick(audio_ts_ns): 지금 재생 중인 음성 블록의 캡처 시각 이전(look_ahead_ms 만큼은 이후도 허용)인
                       프레임 중 가장 최신 것을 고른다. 그보다 오래된 프레임은 버린다.
    skew_ms = 음성 캡처 시각 - 영상 캡처 시각. 양수면 영상이 소리보다 늦다.
    ITU-R BT.1359 허용 범위: 소리가 영상보다 45ms 넘게 앞서면(skew > +45) 안 되고,
    125ms 넘게 늦어도(skew < -125) 안 된다. 15fps는 프레임 간격이 약 67ms라서 look_ahead_ms를 0에서
    올려 보며 skew가 범위 안에 들어오는지 실험으로 정한다.
    """

    def __init__(self, look_ahead_ms=0, max_lag_ms=300, max_frames=30):
        self.look_ahead_ns = int(look_ahead_ms * 1e6)
        self.max_lag_ms = max_lag_ms
        self._frames = collections.deque(maxlen=max_frames)   # (ts, frame), ts 오름차순
        self._current = None
        self._lock = threading.Lock()
        self.shown = 0
        self.stale = 0          # 너무 뒤처져서 띄우지 않은 횟수
        self.discarded = 0      # 새 프레임에 밀려 버린 프레임 수

    def push(self, frame_ts_ns, frame):
        with self._lock:
            if self._frames and frame_ts_ns < self._frames[-1][0]:
                items = sorted(list(self._frames) + [(frame_ts_ns, frame)], key=lambda x: x[0])
                self._frames.clear()
                self._frames.extend(items)
            else:
                self._frames.append((frame_ts_ns, frame))

    def pick(self, audio_ts_ns):
        """(frame 또는 None, skew_ms 또는 None). frame이 None이면 화면을 그대로 둔다."""
        if audio_ts_ns is None:
            return None, None
        with self._lock:
            limit = audio_ts_ns + self.look_ahead_ns
            newest = None
            while self._frames and self._frames[0][0] <= limit:
                if newest is not None:
                    self.discarded += 1
                newest = self._frames.popleft()
            if newest is not None:
                self._current = newest
            if self._current is None:
                return None, None
            skew = (audio_ts_ns - self._current[0]) / 1e6
            if skew > self.max_lag_ms:
                self.stale += 1
                return None, skew
            if newest is not None:
                self.shown += 1
                return newest[1], skew
            return None, skew        # 새 프레임이 없으면 이전 화면 유지


def suggest_delay_ms(cur_delay_ms, avg_skew_ms, oneway_ms=0.0, limit_ms=45,
                     budget_ms=150, step_ms=20):
    """영상이 계속 늦을 때(avg_skew_ms > limit_ms) 음성 재생을 늦춰 맞출 지터 버퍼 지연 값을 제안한다.

    전체 지연이 budget_ms(150ms, ITU-T G.114)를 넘지 않도록 상한을 둔다.
    상한 = budget_ms - oneway_ms (oneway_ms는 네트워크 단방향 지연). 늘릴 때만 제안하고 줄이지는 않는다.
    """
    if avg_skew_ms is None or avg_skew_ms <= limit_ms:
        return cur_delay_ms
    extra = avg_skew_ms - limit_ms
    want = cur_delay_ms + step_ms * -(-extra // step_ms)     # step 단위로 올림
    cap = max(cur_delay_ms, budget_ms - oneway_ms)
    return int(min(want, cap))
