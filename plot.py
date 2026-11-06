import os
import csv
import matplotlib.pyplot as plt

# 한글 폰트 및 마이너스 깨짐 설정
plt.rcParams['font.family'] = 'Malgun Gothic'
plt.rcParams['axes.unicode_minus'] = False

# CSV 파일 경로
csv_path = os.path.join('results', 'buffer_compare_avg.csv')

if not os.path.exists(csv_path):
    print(f"ERROR: {csv_path} 파일이 존재하지 않습니다. 경로를 확인해 주세요.")
    exit(1)

# pandas/numpy 없이 파이썬 기본 csv 모듈로 읽기
data = []
with open(csv_path, mode='r', encoding='utf-8') as f:
    reader = csv.DictReader(f)
    for row in reader:
        data.append(row)

# 1. unique 조건(cond_id) 9개 추출 및 정렬 (숫자 순서: 1, 3, 5, 11, ...)
conditions = sorted(set(row['cond_id'] for row in data), key=int)
width = 0.25                    # 막대 두께

# x축 이름: 조건 번호 대신 손실/지터
cond_labels = []
for cond in conditions:
    for row in data:
        if row['cond_id'] == cond:
            cond_labels.append(f"{row['loss_pct']}%\n{row['jitter_ms']}ms")
            break

# setting 구분 (on60, on120, off)
settings = ['on60', 'on120', 'off']
colors = {'on60': '#2b5c8f', 'on120': '#4682b4', 'off': '#e74c3c'}
names = {'on60': '버퍼 ON 60ms', 'on120': '버퍼 ON 120ms', 'off': '버퍼 OFF'}

# 서브플롯 4개 생성 (2x2 배치)
fig, axes = plt.subplots(2, 2, figsize=(16, 10))
fig.suptitle('지터 버퍼 설정별 품질 비교', fontsize=16, fontweight='bold')

# 시각화 지표 정의
metrics = [
    ('silence_pct', '1. 무음 비율 (%)', '무음 비율 (%)', axes[0, 0], None),
    ('reorder_pct', '2. 뒤바뀜 비율 (%)', '뒤바뀜 비율 (%)', axes[0, 1], None),
    ('playout_est_ms', '3. 재생 지연 (ms)', '재생 지연 (ms)', axes[1, 0], None),
    ('skew_ms', '4. 영상·음성 어긋남 (ms)', '어긋남 (ms)', axes[1, 1], 45.0)  # +45ms 기준선
]

for metric_key, title, ylabel, ax, hline_val in metrics:
    for i, stg in enumerate(settings):
        values = []
        for cond in conditions:
            val = 0.0
            for row in data:
                if row['cond_id'] == cond and row['setting'] == stg:
                    try:
                        val = float(row[metric_key])
                    except (ValueError, KeyError, TypeError):
                        val = 0.0
                    break
            values.append(val)
        
        # 막대 position 지정 (numpy arange 대신 pure python list range)
        x_positions = [j + (i - 1) * width for j in range(len(conditions))]
        ax.bar(x_positions, values, width, label=names[stg], color=colors.get(stg, None))
        
    ax.set_title(title, fontsize=12, fontweight='bold')
    ax.set_xlabel('조건 (손실 / 지터)', fontsize=10)
    ax.set_ylabel(ylabel, fontsize=10)
    ax.set_xticks(list(range(len(conditions))))
    ax.set_xticklabels(cond_labels)
    ax.grid(axis='y', linestyle='--', alpha=0.5)

    # 4번 그래프에 +45ms 기준선 추가
    if hline_val is not None:
        ax.axhline(y=hline_val, color='r', linestyle='--', linewidth=1.5, label='+45ms 허용 기준')
    ax.legend()

plt.tight_layout(rect=[0, 0, 1, 0.96], h_pad=3)

# 결과 저장 및 출력
output_dir = 'results'
if not os.path.exists(output_dir):
    os.makedirs(output_dir)

output_path = os.path.join(output_dir, 'buffer_compare_graph.png')
plt.savefig(output_path, dpi=300)
print(f"✅ 성공적으로 그래프를 저장했습니다: {output_path}")

plt.show()
