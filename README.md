# UDP 기반 실시간 화상·음성 스트리밍 품질 분석

동의대학교 컴퓨터공학과 데이터통신 팀 프로젝트 (2026년 2학기, 10조)

| 담당 | 이름 | 맡은 부분 |
|---|---|---|
| A | 이헌 | 웹캠·마이크 입력, 띠 JPEG 압축 |
| B | 이은빈 | 띠 분할, 헤더, UDP 전송, 로그·대시보드 |
| C | 조현원 | UDP 수신, 헤더 해석, 영상 재조립, TCP 비교 |
| D | 김현서 | 지터 버퍼, 손실 보정, 에뮬레이터, 지표, 실험 |

백업 시연영상: [docs/demo.README.md](docs/demo.README.md)

## 폴더

- sender/ 송신 프로그램 (캡처, 압축, 패킷화, 네트워크 에뮬레이터)
- receiver/ 수신 프로그램 (재조립, 지터 버퍼, 재생, 대시보드)
- tools/ 시험용 송신기, UDP/TCP 비교, 시뮬레이션, 루프백 데모
- tests/ 테스트
- results/ 실험 결과 CSV와 그래프
- docs/ 계획서, 회의록, 보고서, 발표자료
- ai/ AI 활용 기록

## 설치

Python 3.11 이상 (실험은 Windows 11, Python 3.13.3에서 진행)

    pip install -r requirements.txt

## 실행

모든 명령은 저장소 맨 위 폴더에서 실행한다. **수신을 먼저 켜고 송신을 나중에 켠다.**

### 1. 기본 실행 (웹캠·마이크)

    python receiver/dashboard.py
    python sender/sender_main.py

두 명령을 서로 다른 PowerShell 창에서 실행한다. 대시보드에 영상과 손실률·지연·지터·FPS·끊김 횟수, 그래프 3개가 1초마다 갱신된다. 대시보드의 Buffer 버튼으로 실행 중에 지터 버퍼를 켜고 끌 수 있다.

PC 두 대로 할 때는 송신 쪽에 수신 PC 주소를 준다.

    python sender/sender_main.py --peer 192.168.0.12

### 2. 손실·지터를 건 실행 (시험용 송신기)

sender_main.py에는 손실·지터 옵션이 없어서, 손실과 지터를 직접 정할 때는 시험용 송신기를 쓴다. 합성 화면과 440Hz 소리를 보낸다.

    python receiver/dashboard.py
    python tools/fake_sender.py --loss 10 --jitter 100

### 3. UDP와 TCP 비교

    python tools/tcp_compare.py --quick --conds 11 --out-dir demo_out

손실 10%, 지터 0 조건에서 UDP와 TCP를 10초씩 돌려 지연·끊김·늦어서 버린 블록 수를 출력한다. `--out-dir`을 빼면 results 폴더의 측정 결과를 덮어쓰므로 시연할 때는 꼭 붙인다.

### 4. 수신 옵션

| 옵션 | 내용 |
|---|---|
| `--buffer on/off` | 지터 버퍼 켜기/끄기 (기본 on) |
| `--delay-ms 60` | 지터 버퍼 목표 지연 (기본 60ms) |
| `--conceal silence/repeat` | 손실 블록을 무음으로 채울지 직전 블록을 반복할지 |
| `--no-speaker` | 스피커 대신 가짜 출력 사용 |
| `--seconds N` | N초 뒤 자동 종료 |

`receiver/dashboard.py` 대신 `receiver/receiver_main.py`를 쓰면 대시보드 없이 터미널에 1초마다 지표를 출력한다.

## 시연 순서

1. 정상 상태: `dashboard.py` + `sender_main.py` → 손실 0%, 지연 1ms 이하, 15fps 확인
2. 네트워크 악화: 둘 다 끄고 `dashboard.py` + `fake_sender.py --loss 10 --jitter 100` → 손실률 약 10%, 지터 약 35ms, 끊김 증가 확인
3. 지터 버퍼 OFF/ON: 2번 상태에서 Buffer 버튼을 눌러 소리와 지표 변화 비교
4. UDP vs TCP: 둘 다 끄고 `tcp_compare.py --quick --conds 11 --out-dir demo_out` → TCP 지연 증가와 늦어서 버린 블록 확인
5. 결과: `results/udp_vs_tcp_bars.png`, `results/buffer_compare_graph.png`

장면을 바꿀 때는 송신(Ctrl+C)과 대시보드를 모두 끄고 다시 켠다. 수신을 켜 둔 채 송신만 다시 켜면 패킷 번호가 처음부터 시작돼서 소리가 이상하게 나올 수 있다.

## 오류 대응

| 증상 | 원인과 해결 |
|---|---|
| 대시보드 창이 안 뜸 | PyQt6·pyqtgraph 미설치. `pip install PyQt6 pyqtgraph` |
| sender_main.py가 웹캠 오류로 종료 | 다른 프로그램이 카메라 사용 중. 닫고 다시 실행하거나 `fake_sender.py`로 대신 실행 |
| 영상 칸에 카메라 꺼짐 아이콘 | 카메라 가림막, 노트북 카메라 끄기 키, 윈도우 설정(개인 정보 및 보안 → 카메라) 확인 |
| 포트 사용 중 오류 | 이전 실행이 남아 있음. 열린 대시보드·송신 창을 모두 닫고 다시 실행 |
| 숫자가 안 움직임 | 수신을 먼저 켰는지 확인. 송신 쪽 `--peer` 주소가 수신 PC 주소인지 확인 |
| 소리가 안 남 | 윈도우 출력 장치 확인. 블루투스 이어폰은 연결이 끊기면 수신이 종료될 수 있어 유선이나 스피커 사용 |
| 마이크 하울링 | 같은 PC에서 마이크 소리가 스피커로 다시 들어감. 유선 이어폰 사용 |
| 잘못된 옵션 입력 | `--buffer`, `--conceal`처럼 값이 정해진 옵션에 다른 값을 넣으면 실행 전에 오류를 출력하고 종료함. `-h`로 옵션 확인 |

## 실험 재현

| 결과 | 명령 |
|---|---|
| 지터 버퍼 9조건 (60초 × 3회) | 수신 `python receiver/receiver_main.py --buffer on --delay-ms 60 --no-speaker --out results/rx_buffer_on.csv` 실행 후 송신 `python sender/sender_main.py --experiment quick`. 버퍼 120ms는 `--delay-ms 120`, 버퍼 OFF는 `--buffer off` |
| 버퍼 비교 그래프 | `python plot.py` |
| UDP/TCP 4조건 (60초 × 3회) | `python -u tools/tcp_compare.py --seconds 60 --repeats 3 --seed 1` |
| UDP/TCP 그래프 | `python tools/plot_udp_tcp.py` |
| 장치 없이 미리 보기 | `python tools/sim_experiment.py`, `python tools/loopback_demo.py` |

결과 파일 설명과 회차별 값은 최종보고서 부록 A에 정리했다.

## 테스트

    python tests/test_d.py
    python -m tests.test_c
