# sender/sender_main.py
"""
UDP 실시간 화상·음성 스트리밍 송신 메인 프로그램 (A + B + D 통합)

실행 예시:
  1) 기본 실행 (음성 + 영상 송신):
     python sender/sender_main.py --peer 192.168.0.12
  2) 4~5일차 음성 단독 연동 테스트 (영상 제외):
     python sender/sender_main.py --peer 192.168.0.12 --no-video
  3) 실험 자동 실행 (quick 9개 조건 / full 25개 조건):
     python sender/sender_main.py --peer 192.168.0.12 --experiment quick --loss-mode random
"""

import argparse
import os
import sys
import threading
import time

# sender/ 폴더 및 프로젝트 루트를 import 경로에 추가 (어느 위치에서 실행하든 동작하도록 보장)
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(CURRENT_DIR)
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from protocol import (
    UDP_PORT,
    MEDIA_AUDIO,
    MEDIA_VIDEO,
    VIDEO_FPS,
    VIDEO_STRIPS,
)
from capture import (
    open_mic_stream,
    capture_audio_block,
    open_camera,
    capture_video_frame,
)
from encoder import encode_strip
from packetizer import make_packet, split_frame
from udp_sender import create_sender_socket
from net_emulator import NetEmulator
from time_echo import start_echo_thread
from logger import setup_logger

try:
    from conditions import ConditionRunner, MATRIX_QUICK, MATRIX_FULL
except ImportError:
    ConditionRunner = None
    MATRIX_QUICK = []
    MATRIX_FULL = []

logger = setup_logger("sender_main")


def audio_loop(stop: threading.Event, mic, send_fn, get_cond):
    """
    음성 송신 스레드 (A + B):
    - 20ms마다 마이크에서 320byte PCM 블록과 capture_ts(ns) 캡처 (A: capture_audio_block)
    - 30byte 헤더를 붙여 350byte 패킷 생성 (B: make_packet)
    - 미디어별 seq는 0부터 패킷마다 +1, 음성은 frame_no=0, frag_idx=0, frag_cnt=1
    """
    seq = 0
    logger.info("[AudioThread] 음성 송신 스레드 시작 (8kHz, 16bit, mono, 20ms=320byte)")

    while not stop.is_set():
        try:
            pcm, capture_ts = capture_audio_block(mic)
            cond_id = get_cond()

            pkt = make_packet(
                media_type=MEDIA_AUDIO,
                seq=seq,
                capture_ts=capture_ts,
                payload=pcm,
                frame_no=0,
                frag_idx=0,
                frag_cnt=1,
                cond_id=cond_id,
            )

            if pkt is not None:
                send_fn(pkt)
                seq = (seq + 1) & 0xFFFFFFFF

        except Exception as e:
            if not stop.is_set():
                logger.error(f"[AudioThread] 음성 캡처/전송 오류: {e}")
                time.sleep(0.01)

    logger.info(f"[AudioThread] 음성 송신 스레드 종료 (총 전송 패킷: {seq}개)")


def video_loop(stop: threading.Event, cam, send_fn, get_cond):
    """
    영상 송신 스레드 (A + B):
    - 15fps 주기(약 66.67ms)에 맞춰 240x320x3 프레임과 capture_ts(ns) 캡처 (A: capture_video_frame)
    - 프레임을 20행씩 12개 가로 띠로 분할 (B: split_frame)
    - 각 가로 띠를 1,170byte 이하 JPEG으로 압축 (A: encode_strip)
    - 압축 성공한 띠마다 30byte 헤더를 붙여 패킷 생성 및 전송 (B: make_packet)
    - 영상 seq는 띠 패킷마다 +1, frame_no는 프레임마다 +1, frag_idx=0~11, frag_cnt=12
    """
    seq = 0
    frame_no = 0
    frame_interval_ns = int(1_000_000_000 / VIDEO_FPS)  # 15fps -> 약 66,666,666 ns
    next_tick_ns = time.perf_counter_ns()

    logger.info(
        f"[VideoThread] 영상 송신 스레드 시작 (320x240, {VIDEO_FPS}fps, {VIDEO_STRIPS}띠 분할)"
    )

    while not stop.is_set():
        try:
            # 15fps 프레임 주기 유지
            now_ns = time.perf_counter_ns()
            if now_ns < next_tick_ns:
                sleep_sec = (next_tick_ns - now_ns) / 1e9
                if sleep_sec > 0.001:
                    time.sleep(sleep_sec)

            now_ns = time.perf_counter_ns()
            next_tick_ns = max(next_tick_ns + frame_interval_ns, now_ns)

            # 1. 웹캠 프레임 캡처 (A)
            frame, capture_ts = capture_video_frame(cam)
            cond_id = get_cond()

            # 2. 가로 띠 12개 분할 (B)
            strips = split_frame(frame, n=VIDEO_STRIPS)

            # 3. 각 띠별 JPEG 압축 (A) 및 패킷화/전송 (B)
            for frag_idx, strip in enumerate(strips):
                if stop.is_set():
                    break

                jpeg_bytes = encode_strip(strip)
                if jpeg_bytes is None:
                    # q=15에서도 1,170byte를 초과하면 해당 띠는 전송 생략
                    logger.warning(
                        f"[VideoThread] 띠 압축 크기 초과로 전송 생략 (frame={frame_no}, frag_idx={frag_idx})"
                    )
                    continue

                pkt = make_packet(
                    media_type=MEDIA_VIDEO,
                    seq=seq,
                    capture_ts=capture_ts,
                    payload=jpeg_bytes,
                    frame_no=frame_no,
                    frag_idx=frag_idx,
                    frag_cnt=VIDEO_STRIPS,
                    cond_id=cond_id,
                )

                if pkt is not None:
                    send_fn(pkt)
                    seq = (seq + 1) & 0xFFFFFFFF

            frame_no = (frame_no + 1) & 0xFFFFFFFF

        except Exception as e:
            if not stop.is_set():
                logger.error(f"[VideoThread] 영상 캡처/전송 오류: {e}")
                time.sleep(0.02)

    logger.info(
        f"[VideoThread] 영상 송신 스레드 종료 (총 전송 프레임: {frame_no}장, 패킷: {seq}개)"
    )


def main(
    peer_ip: str,
    experiment=None,
    loss_mode: str = "random",
    port: int = UDP_PORT,
    no_audio: bool = False,
    no_video: bool = False,
):
    """역할분담서 2번 절 sender_main.py 골격에 맞춘 메인 함수"""
    logger.info(
        f"[Sender 시작] peer={peer_ip}:{port}, experiment={experiment}, "
        f"loss_mode={loss_mode}, audio={not no_audio}, video={not no_video}"
    )

    sock = create_sender_socket()  # B
    emu = NetEmulator(lambda b: sock.sendto(b, (peer_ip, port)))  # D
    echo_th, echo_stop = start_echo_thread(sock)  # D (시계 응답)
    stop = threading.Event()

    pa, mic = (None, None)
    cam = None
    threads = []
    runner = None

    try:
        if not no_audio:
            pa, mic = open_mic_stream()  # A
        if not no_video:
            cam = open_camera()  # A

        get_cond = lambda: emu.cond_id  # D (현재 실험 조건 번호)

        if mic is not None:
            audio_th = threading.Thread(
                target=audio_loop,
                args=(stop, mic, emu.send, get_cond),
                daemon=True,
                name="AudioThread",
            )
            audio_th.start()
            threads.append(audio_th)

        if cam is not None:
            video_th = threading.Thread(
                target=video_loop,
                args=(stop, cam, emu.send, get_cond),
                daemon=True,
                name="VideoThread",
            )
            video_th.start()
            threads.append(video_th)

        if experiment:  # D
            if ConditionRunner is None:
                logger.error("conditions.py 모듈을 불러올 수 없어 실험 모드를 시작할 수 없습니다.")
            else:
                ids = MATRIX_QUICK if experiment == "quick" else MATRIX_FULL
                runner = ConditionRunner(
                    emu, ids, seconds=60, repeats=3, loss_mode=loss_mode
                )
                runner.start()
                logger.info(
                    f"[ConditionRunner] '{experiment}' 실험 시작 (조건 {len(ids)}개, 60초 x 3회, mode={loss_mode})"
                )

        logger.info("송신 중입니다. 종료하려면 Ctrl+C를 누르세요.")
        while not stop.is_set():
            if runner is not None and hasattr(runner, "is_alive") and not runner.is_alive():
                logger.info("[ConditionRunner] 모든 실험 조건 실행이 완료되어 프로그램을 종료합니다.")
                break
            time.sleep(0.2)

    except KeyboardInterrupt:
        logger.info("Ctrl+C 입력 감지 -> 송신 종료 중...")
    finally:
        # 종료 시 stop.set(); emu.close(); echo_stop.set()
        stop.set()
        for th in threads:
            th.join(timeout=1.5)

        if mic is not None:
            try:
                if mic.is_active():
                    mic.stop_stream()
                mic.close()
            except Exception:
                pass
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass
        if cam is not None:
            try:
                cam.release()
            except Exception:
                pass

        try:
            emu.close()
        except Exception:
            pass

        if echo_stop is not None:
            echo_stop.set()
        if echo_th is not None and hasattr(echo_th, "join"):
            echo_th.join(timeout=1.0)

        try:
            sock.close()
        except Exception:
            pass

        logger.info("[Sender 종료 완료]")


def parse_args():
    parser = argparse.ArgumentParser(
        description="UDP 기반 실시간 화상·음성 스트리밍 송신기 (sender_main.py)"
    )
    parser.add_argument(
        "--peer",
        type=str,
        default="127.0.0.1",
        help="수신 PC IP 주소 (예: 192.168.0.12, 기본값: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=UDP_PORT,
        help=f"수신 UDP 포트 번호 (기본값: {UDP_PORT})",
    )
    parser.add_argument(
        "--experiment",
        choices=["quick", "full"],
        default=None,
        help="실험 조건 자동 실행 (quick: 9개 필수 조건, full: 25개 전체 조건)",
    )
    parser.add_argument(
        "--loss-mode",
        choices=["random", "burst"],
        default="random",
        help="손실 모델 선택 (random 또는 burst, 기본값: random)",
    )
    parser.add_argument(
        "--no-audio",
        action="store_true",
        help="음성 송신 비활성화 (영상만 테스트할 때 사용)",
    )
    parser.add_argument(
        "--no-video",
        action="store_true",
        help="영상 송신 비활성화 (4~5일차 음성 연동 테스트할 때 사용)",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    main(
        peer_ip=args.peer,
        experiment=args.experiment,
        loss_mode=args.loss_mode,
        port=args.port,
        no_audio=args.no_audio,
        no_video=args.no_video,
    )
