"""장치·네트워크 없이 지터 버퍼를 비교하는 오프라인 시뮬레이션 (가상 시간).

실행: python tools/sim_experiment.py
실제 JitterBuffer와 에뮬레이터의 손실/지연 모델을 그대로 써서, 음성 20ms 블록이 오는 상황을 재현한다.
버퍼 깊이(40/60/100ms), 보정 방식(무음/직전 반복), 버퍼 ON/OFF의 '끊김 횟수'를 비교해
계획서의 설계 대안 비교(1~3일차)와 파라미터 선택에 쓴다. 실제 실험 전에 결과를 예상해 보는 용도다.
"""
import heapq
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'sender'))
sys.path.insert(0, os.path.join(HERE, '..', 'receiver'))

from net_emulator import LossModel, sample_delay_ms  # noqa: E402
from jitter_buffer import JitterBuffer  # noqa: E402

BLOCK = 20   # ms


def simulate(loss_pct, jitter_ms, seconds=60, seed=1, loss_mode='random', **jb_kwargs):
    rng = random.Random(seed)
    loss = LossModel(loss_pct / 100, loss_mode, 3.0, rng)
    jb = JitterBuffer(**jb_kwargs)
    n = int(seconds * 1000 / BLOCK)
    pend = []
    lost = 0
    for seq in range(n):
        if loss.drop():
            lost += 1
            continue
        heapq.heappush(pend, (seq * BLOCK + sample_delay_ms(0, jitter_ms, rng), seq))
    for tick in range(n):
        t = tick * BLOCK
        while pend and pend[0][0] <= t:
            _, seq = heapq.heappop(pend)
            jb.push(seq, seq * BLOCK * 1_000_000, b'\x01' * jb.block_bytes)
        jb.pop()
    st = jb.stats()
    st['lost'] = lost
    st['jitter_induced'] = max(0, st['concealed'] - lost)
    return st


def main():
    print('끊김=전체 끊김 횟수, 지터끊김=손실이 아닌 원인으로 채운 블록(추정),')
    print('늦음=늦어서 버린 블록, 뒤바뀜=OFF에서 순서가 섞여 재생된 블록, 무음=무음으로 채운 블록')
    configs = [
        ('OFF', dict(enabled=False)),
        ('ON  40ms 무음', dict(delay_ms=40, conceal='silence')),
        ('ON  60ms 무음', dict(delay_ms=60, conceal='silence')),
        ('ON 100ms 무음', dict(delay_ms=100, conceal='silence')),
        ('ON 100ms 반복', dict(delay_ms=100, conceal='repeat')),
        ('ON 200ms 무음', dict(delay_ms=200, conceal='silence')),
    ]
    for loss, jit in [(0, 0), (0, 100), (10, 100), (20, 100), (10, 300)]:
        print(f'\n손실 {loss}% / 지터 {jit}ms  (60초)')
        for name, kw in configs:
            s = simulate(loss, jit, **kw)
            print(f'  {name:<14} 끊김 {s["gaps"]:>4}  지터끊김 {s["jitter_induced"]:>4}'
                  f'  늦음 {s["late_dropped"]:>4}  뒤바뀜 {s["reordered"]:>4}'
                  f'  무음 {s["concealed"] - s["repeated"]:>4}')


if __name__ == '__main__':
    main()
