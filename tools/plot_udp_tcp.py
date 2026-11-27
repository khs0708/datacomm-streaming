"""UDP/TCP 비교 그래프 생성 (최종 보고서 그림 3, 그림 4).

입력 : results/udp_vs_tcp_avg.csv, results/udp_metrics.csv, results/tcp_metrics.csv
출력 : results/udp_vs_tcp_bars.png   (평균 지연 / 무음 비율 / 재생지연 막대그래프)
       results/udp_vs_tcp_timeseries.png (손실 10%: 누적 채움 블록, 초당 지연 변동)

실행 (저장소 최상위 폴더에서):  python tools/plot_udp_tcp.py
필요 패키지: matplotlib, numpy
"""
import csv
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager as fm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(ROOT, "results")
BLOCKS = 3000  # 60초 × 초당 50블록

# 한글 글꼴: 설치된 것 중 첫 번째 사용 (Windows: 맑은 고딕)
for name in ("Malgun Gothic", "AppleGothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans CJK JP"):
    if any(f.name == name for f in fm.fontManager.ttflist):
        plt.rcParams["font.family"] = name
        break
plt.rcParams["axes.unicode_minus"] = False

BLUE, ORANGE, INK = "#2f78b9", "#c55a11", "#191919"


def read(name):
    with open(os.path.join(RES, name), encoding="utf-8") as f:
        return list(csv.DictReader(f))


def style(ax):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e5e5e5", lw=0.6)
    ax.set_axisbelow(True)
    ax.tick_params(labelsize=8)


def bars():
    rows = read("udp_vs_tcp_avg.csv")
    conds = sorted({(int(r["cond_id"]), r["loss_pct"], r["jitter_ms"]) for r in rows})
    get = lambda p, c, k: next(float(r[k]) for r in rows if r["protocol"] == p and int(r["cond_id"]) == c)
    labels = [f"손실 {float(l):.0f}%\n지터 {float(j):.0f}ms" for _, l, j in conds]
    panels = [
        ("평균 단방향 지연 (ms)", lambda p, c: get(p, c, "delay_mean_ms")),
        ("무음으로 채운 비율 (%)", lambda p, c: get(p, c, "concealed") / BLOCKS * 100),
        ("재생지연: 캡처→재생 (ms)", lambda p, c: get(p, c, "playout_delay_ms")),
    ]
    fig, axes = plt.subplots(1, 3, figsize=(13, 3.9), dpi=200)
    x = np.arange(len(conds))
    for ax, (title, fn) in zip(axes, panels):
        for k, (proto, col) in enumerate((("UDP", BLUE), ("TCP", ORANGE))):
            ax.bar(x + (k - 0.5) * 0.38, [fn(proto, c) for c, _, _ in conds], 0.38, color=col, label=proto)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8)
        ax.set_title(title, fontsize=11, color=INK)
        style(ax)
    axes[0].legend(frameon=False, fontsize=9, loc="upper left")
    axes[2].axhline(150, color="#808080", ls="--", lw=1)
    axes[2].text(-0.4, 153, "목표 150ms (G.114)", fontsize=8, color="#808080")
    plt.tight_layout()
    out = os.path.join(RES, "udp_vs_tcp_bars.png")
    plt.savefig(out)
    plt.close(fig)
    return out


def series(rows, cond, key):
    """회차(seg) 3개의 1초 단위 값을 평균. (조건 cond)"""
    runs = {}
    for r in rows:
        if int(r["cond_id"]) == cond:
            runs.setdefault(int(r["seg"]), []).append(float(r[key]))
    n = min(len(v) for v in runs.values())
    return np.arange(1, n + 1), np.mean([v[:n] for v in runs.values()], axis=0)


def timeseries():
    udp, tcp = read("udp_metrics.csv"), read("tcp_metrics.csv")
    fig, axes = plt.subplots(1, 3, figsize=(12, 3.6), dpi=200)
    for ax, (c, t) in zip(axes[:2], [(11, "손실 10% / 지터 0ms"), (13, "손실 10% / 지터 100ms")]):
        for rows, col, lab in ((udp, "#257de0", "UDP"), (tcp, "#f47230", "TCP")):
            xs, ys = series(rows, c, "concealed")
            ax.plot(xs, ys, color=col, lw=2, label=lab)
        ax.set_title(f"{t}\n누적 채움 블록 (3회 평균)", fontsize=10, color=INK)
        ax.set_xlabel("경과 시간 (초)", fontsize=9)
        ax.set_ylabel("채움 블록 수 (×20ms)", fontsize=9)
        ax.legend(frameon=False, fontsize=9, loc="upper left")
    ax = axes[2]
    for rows, col, lab in ((udp, "#257de0", "UDP"), (tcp, "#f47230", "TCP")):
        xs, ys = series(rows, 11, "delay_ms")
        ax.plot(xs, ys, color=col, lw=1.6, label=lab)
    ax.set_title("손실 10% / 지터 0ms\n초당 평균 단방향 지연 (3회 평균)", fontsize=10, color=INK)
    ax.set_xlabel("경과 시간 (초)", fontsize=9)
    ax.set_ylabel("지연 (ms)", fontsize=9)
    ax.legend(frameon=False, fontsize=9, loc="center right", bbox_to_anchor=(1, 0.35))
    for a in axes:
        style(a)
    plt.tight_layout()
    out = os.path.join(RES, "udp_vs_tcp_timeseries.png")
    plt.savefig(out)
    plt.close(fig)
    return out


if __name__ == "__main__":
    for p in (bars(), timeseries()):
        print("저장:", os.path.relpath(p, ROOT))
