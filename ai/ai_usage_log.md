# AI 활용 기록

데이터통신 10조 · UDP 기반 실시간 화상·음성 스트리밍 품질 분석

| 파트 | 이름 (학번) | 사용한 AI | 어디에 썼는지 | 어떻게 확인했는지 |
|---|---|---|---|---|
| A | 이헌 (20223335) | Gemini | capture.py, encoder.py, protocol.py, test_a_day1_3.py 오류 검토 및 수정, sender_main.py 오류 검토, 발표자료 디자인 및 수정 | 오류 검토 후 직접 실행해 측정하고, 미리 정해 둔 측정값과 대조한 뒤 업로드 |
| B | 이은빈 (20222336) | Gemini | PyQt6 대시보드의 실시간 지표 그래프 3종 구성과 버퍼 ON/OFF 버튼 연동(dashboard.py), UDP 송신 코드 보완(udp_sender.py), 실험 결과 그래프 스크립트(plot.py), 시연 환경(OBS·카메라·오디오) 문제 해결, 시연 영상 자막 정리 | dashboard.py를 직접 실행해 손실률·지연·FPS 수치와 그래프, 버퍼 ON/OFF 버튼 동작을 확인하고, plot.py 그래프를 실험 CSV 값과 대조 |
| C | 조현원 (20222968) | Claude, Gemini | tcp_sender.py, protocol.py, tcp_receiver.py, udp_receiver.py 오류 검토, test_c.py·test_sender.py 작성, UDP/TCP 비교와 프레임 측정값 정리 | 직접 실행해 동작을 확인하고, 정리한 값이 CSV 값과 같은지 대조 |
| D | 김현서 (20243028) | Claude, Gemini, ChatGPT | 소스 코드 오류 수정 및 가독성 개선, 최종 보고서 초안 작성 및 문장·표 정리, GitHub 커밋 이력 집계, README 실행 매뉴얼 정리, 시연 영상 녹화 대본 작성 | 수정한 코드는 직접 실행과 tests/test_d.py로 확인하고, 보고서 수치는 results 폴더 CSV와 git log 출력에 대조, 시연 대본의 명령어는 시연 영상 녹화로 동작 확인 |
