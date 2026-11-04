# sender/capture.py
import sys
import time
import cv2
import numpy as np
import pyaudio

from protocol import (
    AUDIO_RATE,
    AUDIO_BLOCK_SAMPLES,
    AUDIO_BLOCK_BYTES,
    VIDEO_W,
    VIDEO_H,
    VIDEO_FPS,
)


def open_mic_stream():
    """마이크 입력 스트림을 열어 (pa, stream) 반환"""
    pa = pyaudio.PyAudio()
    try:
        stream = pa.open(
            format=pyaudio.paInt16,
            channels=1,
            rate=AUDIO_RATE,
            input=True,
            frames_per_buffer=AUDIO_BLOCK_SAMPLES,
        )
        return pa, stream
    except Exception as e:
        print(f"[오류] 마이크 스트림을 열지 못했습니다 ({AUDIO_RATE}Hz, 16bit, mono): {e}")
        try:
            default_info = pa.get_default_input_device_info()
            print("[진단] 기본 입력 장치 정보 (get_default_input_device_info):")
            for k, v in default_info.items():
                print(f"  - {k}: {v}")
        except Exception as info_err:
            print(f"[진단 실패] 기본 입력 장치 정보를 가져올 수 없습니다: {info_err}")
        pa.terminate()
        raise


def capture_audio_block(stream):
    """20ms 음성 블록 (320byte)과 캡처 시각(ns)을 반환"""
    # 처리가 밀릴 때 예외로 프로그램이 죽지 않도록 exception_on_overflow=False 지정
    pcm_bytes = stream.read(AUDIO_BLOCK_SAMPLES, exception_on_overflow=False)
    # read()가 끝난 직후(반환 직전) 송신 PC 기준 캡처 시각(ns) 기록
    capture_ts = time.perf_counter_ns()

    assert len(pcm_bytes) == AUDIO_BLOCK_BYTES, (
        f"음성 블록 크기 오류: 기대값 {AUDIO_BLOCK_BYTES}byte, 실제 {len(pcm_bytes)}byte"
    )
    return pcm_bytes, capture_ts


def open_camera(camera_index=0):
    """웹캠을 열어 320x240, 15fps로 설정한 VideoCapture 반환"""
    # Windows 환경에서는 cv2.CAP_DSHOW를 사용해 카메라 초기화 지연 방지
    if sys.platform.startswith("win"):
        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(camera_index)
    else:
        cap = cv2.VideoCapture(camera_index)

    if not cap.isOpened():
        raise RuntimeError(
            f"[오류] 웹캠(index={camera_index})을 열 수 없습니다. "
            "다른 프로그램(화상회의 앱 등)이 웹캠을 사용 중인지 확인하세요."
        )

    # 320x240 해상도 및 15fps 설정
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, VIDEO_W)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, VIDEO_H)
    cap.set(cv2.CAP_PROP_FPS, VIDEO_FPS)

    # 실제 적용된 카메라 설정 확인 (카메라가 설정값을 그대로 안 받아줄 수 있음)
    actual_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    actual_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    actual_fps = cap.get(cv2.CAP_PROP_FPS)
    print(
        f"[카메라 설정 확인] 요청: {VIDEO_W}x{VIDEO_H} @ {VIDEO_FPS}fps -> "
        f"실제 장치 응답: {actual_w}x{actual_h} @ {actual_fps:.1f}fps"
    )

    return cap


def capture_video_frame(cap, max_retries=3):
    """영상 프레임 (240x320x3, uint8, BGR)과 캡처 시각(ns) 반환"""
    frame = None
    for attempt in range(max_retries):
        ret, frm = cap.read()
        if ret and frm is not None:
            frame = frm
            break
        time.sleep(0.005)

    if frame is None:
        raise RuntimeError("[오류] 웹캠에서 영상 프레임을 읽어오지 못했습니다 (cap.read 실패).")

    # 프레임 크기가 240x320(높이 240, 너비 320)이 아니면 cv2.resize로 맞춤
    if frame.shape[0] != VIDEO_H or frame.shape[1] != VIDEO_W:
        frame = cv2.resize(frame, (VIDEO_W, VIDEO_H), interpolation=cv2.INTER_LINEAR)

    # 타입 및 채널 검증 (240x320x3, uint8, BGR)
    if frame.dtype != np.uint8:
        frame = frame.astype(np.uint8)

    # 캡처 함수가 반환하기 직전에 시각(ns) 기록 (음성과 동일한 규칙)
    capture_ts = time.perf_counter_ns()

    assert frame.shape == (VIDEO_H, VIDEO_W, 3), (
        f"영상 프레임 크기 오류: 기대값 ({VIDEO_H}, {VIDEO_W}, 3), 실제 {frame.shape}"
    )
    return frame, capture_ts


def close_mic_stream(pa, stream):
    """마이크 스트림과 PyAudio 인스턴스를 안전하게 종료하는 보조 함수"""
    try:
        if stream is not None:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
    finally:
        if pa is not None:
            pa.terminate()


def close_camera(cap):
    """웹캠 VideoCapture 객체를 안전하게 해제하는 보조 함수"""
    if cap is not None and cap.isOpened():
        cap.release()
