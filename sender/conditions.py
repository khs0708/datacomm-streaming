import csv
import os
import threading
import time

LOSSES = [0, 5, 10, 20, 30]          # 손실률(%)
JITTERS = [0, 50, 100, 200, 300]     # 지터(ms)

# 조건 번호 = 1 + 손실 인덱스*5 + 지터 인덱스 (1~25). 패킷 flags에 실려 수신부 CSV에 기록된다.
CONDITIONS = {1 + li * len(JITTERS) + ji: {'loss_pct': l, 'jitter_ms': j}
              for li, l in enumerate(LOSSES) for ji, j in enumerate(JITTERS)}
MATRIX_FULL = list(CONDITIONS)                       # 25개 전부 (계획서 기준)
MATRIX_QUICK = [c for c, v in CONDITIONS.items()     # 시간이 모자랄 때 쓰는 9개
                if v['loss_pct'] in (0, 10, 30) and v['jitter_ms'] in (0, 100, 300)]


def write_conditions_csv(path):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['cond_id', 'loss_pct', 'jitter_ms'])
        for c, v in CONDITIONS.items():
            w.writerow([c, v['loss_pct'], v['jitter_ms']])


class ConditionRunner(threading.Thread):
    """실험 조건을 seconds초마다 바꿔 가며 에뮬레이터에 적용한다 (repeats 번 반복).

    조건 번호가 패킷 flags에 실려 가므로 수신부는 따로 신호를 받지 않아도
    CSV에 조건별로 구분해서 기록할 수 있다. 끝나면 done 이벤트가 세팅된다.
    """

    def __init__(self, emu, cond_ids, seconds=60, repeats=3, loss_mode='random', on_change=None):
        super().__init__(daemon=True)
        self.emu, self.cond_ids = emu, list(cond_ids)
        self.seconds, self.repeats, self.loss_mode = seconds, repeats, loss_mode
        self.on_change = on_change
        self.done = threading.Event()
        self._halt = threading.Event()

    def run(self):
        for rep in range(1, self.repeats + 1):
            for cid in self.cond_ids:
                v = CONDITIONS[cid]
                self.emu.set_params(loss_rate=v['loss_pct'] / 100, jitter_ms=v['jitter_ms'],
                                    loss_mode=self.loss_mode, cond_id=cid)
                if self.on_change:
                    self.on_change(cid, rep)
                if self._halt.wait(self.seconds):
                    self.done.set()
                    return
        self.emu.set_params(loss_rate=0, jitter_ms=0, cond_id=0)
        self.done.set()

    def stop(self):
        self._halt.set()
