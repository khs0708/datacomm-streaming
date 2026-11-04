# sender/test_a_day1_3.py
"""
A 파트(이헌) 1~3일차 단독 검증 스크립트
1. open_mic_stream & capture_audio_block: 250번(5초) 연속 캡처, 매번 320byte 및 약 20ms 간격 확인
2. open_camera & capture_video_frame: 1장 캡처 후 원본 이미지 저장 (test_original_frame.jpg)
3. encode_strip: 프레임을 20행씩 12조각으로 잘라 각각 압축 후 모두 1,170byte 이하인지 확인
4. 디코딩 및 복원 확인: 12개 JPEG을 cv2.imdecode로 복원해 shape (20, 320, 3) 확인 후
   np.vstack으로 이어 붙여 저장 (test_reconstructed_frame.jpg)
5. 연속 프레임 캡처+압축 성능 측정: 프레임당 처리 시간이 66ms(15fps) 이하인지 확인
"""

import os
import time
import cv2
import numpy as np

from protocol import (
    AUDIO_BLOCK_BYTES,
    AUDIO_BLOCK_MS,
    MAX_PAYLOAD,
    VIDEO_W,
    VIDEO_H,
    VIDEO_STRIPS,
)
from capture import (
    open_mic_stream,
    capture_audio_block,
    close_mic_stream,
    open_camera,
    capture_video_frame,
    close_camera,
)
from encoder import encode_strip


def test_audio_capture(num_blocks=250):
    print("=" * 65)
    print(f"[테스트 1] 마이크 5초({num_blocks}블록) 연속 캡처 테스트 시작")
    print("=" * 65)

    pa, stream = open_mic_stream()
    timestamps = []
    sizes = []

    try:
        # 첫 블록은 버퍼 워밍업 직후부터 측정
        for i in range(num_blocks):
            pcm_bytes, ts = capture_audio_block(stream)
            sizes.append(len(pcm_bytes))
            timestamps.append(ts)

            # 처음 5개와 이후 50번째마다 진행 상황 출력
            if i == 0:
                print(f"  블록 #{i:03d} | 크기: {len(pcm_bytes)} byte | 첫 캡처 시각: {ts} ns")
            elif i < 5 or (i + 1) % 50 == 0:
                diff_ms = (timestamps[i] - timestamps[i - 1]) / 1e6
                print(
                    f"  블록 #{i:03d} | 크기: {len(pcm_bytes)} byte | "
                    f"직전 블록과의 시각 차이: {diff_ms:.2f} ms"
                )
    finally:
        close_mic_stream(pa, stream)

    # 검증 계산
    all_320 = all(s == AUDIO_BLOCK_BYTES for s in sizes)
    diffs_ms = [
        (timestamps[i] - timestamps[i - 1]) / 1e6 for i in range(1, len(timestamps))
    ]
    avg_diff_ms = sum(diffs_ms) / len(diffs_ms)
    min_diff_ms = min(diffs_ms)
    max_diff_ms = max(diffs_ms)

    print("-" * 65)
    print(f"  * 전체 캡처 블록 수     : {len(sizes)}개")
    print(f"  * 모든 블록 320byte 여부: {'통과 (PASS)' if all_320 else '실패 (FAIL)'}")
    print(
        f"  * 블록 간 시각 간격(ms) : 평균 {avg_diff_ms:.2f}ms "
        f"(최소 {min_diff_ms:.2f}ms, 최대 {max_diff_ms:.2f}ms) [목표: 약 {AUDIO_BLOCK_MS}ms]"
    )
    print("=" * 65 + "\n")


def test_video_and_strip_encoding(num_perf_frames=45):
    print("=" * 65)
    print("[테스트 2~4] 웹캠 프레임 캡처, 12띠 JPEG 압축 및 복원 테스트 시작")
    print("=" * 65)

    cap = open_camera()
    try:
        # 카메라 노출 안정화를 위해 초기 몇 프레임 버리기
        for _ in range(5):
            capture_video_frame(cap)

        # 1장 캡처해서 저장
        frame, frame_ts = capture_video_frame(cap)
        orig_path = os.path.join(os.path.dirname(__file__), "test_original_frame.jpg")
        cv2.imwrite(orig_path, frame)
        print(f"  * 원본 프레임 캡처 완료: shape={frame.shape}, dtype={frame.dtype}, ts={frame_ts} ns")
        print(f"  * 원본 프레임 파일 저장: {orig_path}")
        print("-" * 65)

        # 20행씩 12조각으로 잘라 encode_strip 테스트 및 cv2.imdecode 복원 확인
        strip_h = VIDEO_H // VIDEO_STRIPS  # 20
        decoded_strips = []
        strip_lengths = []

        for i in range(VIDEO_STRIPS):
            strip = frame[i * strip_h : (i + 1) * strip_h]
            jpeg_bytes = encode_strip(strip, limit=MAX_PAYLOAD)

            if jpeg_bytes is None:
                raise RuntimeError(f"띠 #{i:02d} 압축 결과가 {MAX_PAYLOAD}byte를 초과하여 None이 반환되었습니다.")

            strip_len = len(jpeg_bytes)
            strip_lengths.append(strip_len)

            # 받는 쪽 확인 규칙: cv2.imdecode로 복원 후 shape가 (20, 320, 3)인지 확인
            decoded = cv2.imdecode(np.frombuffer(jpeg_bytes, np.uint8), cv2.IMREAD_COLOR)
            assert decoded is not None and decoded.shape == (strip_h, VIDEO_W, 3), (
                f"띠 #{i:02d} 복원 실패 또는 크기 불일치: {None if decoded is None else decoded.shape}"
            )
            decoded_strips.append(decoded)

            print(
                f"  띠 #{i:02d} (행 {i*strip_h:03d}~{(i+1)*strip_h-1:03d}) | "
                f"JPEG 크기: {strip_len:4d} / {MAX_PAYLOAD} byte 이하 (OK) | "
                f"복원 shape: {decoded.shape}"
            )

        # np.vstack으로 이어 붙여 복원 이미지 저장
        reconstructed_frame = np.vstack(decoded_strips)
        recon_path = os.path.join(os.path.dirname(__file__), "test_reconstructed_frame.jpg")
        cv2.imwrite(recon_path, reconstructed_frame)

        print("-" * 65)
        print(f"  * 12개 띠 최대 크기     : {max(strip_lengths)} byte (제한: {MAX_PAYLOAD} byte 이하)")
        print(f"  * 12개 띠 총합 크기     : {sum(strip_lengths)} byte ({sum(strip_lengths)/1024:.2f} KB)")
        print(f"  * 병합 복원 프레임 저장 : {recon_path} (shape={reconstructed_frame.shape})")
        print("=" * 65 + "\n")

        # [테스트 5] 15fps 유지를 위한 프레임당 인코딩 및 캡처+인코딩 시간 측정 (목표: 66ms 이하)
        print("=" * 65)
        print(f"[테스트 5] 연속 {num_perf_frames}프레임 캡처 + 12띠 JPEG 인코딩 소요 시간 측정")
        print("=" * 65)

        encode_only_times_ms = []
        total_cycle_times_ms = []

        for _ in range(num_perf_frames):
            t0 = time.perf_counter_ns()
            frm, _ = capture_video_frame(cap)
            t1 = time.perf_counter_ns()

            for i in range(VIDEO_STRIPS):
                s = frm[i * strip_h : (i + 1) * strip_h]
                res = encode_strip(s, limit=MAX_PAYLOAD)
                assert res is not None and len(res) <= MAX_PAYLOAD

            t2 = time.perf_counter_ns()
            encode_only_times_ms.append((t2 - t1) / 1e6)
            total_cycle_times_ms.append((t2 - t0) / 1e6)

        avg_enc_ms = sum(encode_only_times_ms) / len(encode_only_times_ms)
        max_enc_ms = max(encode_only_times_ms)
        avg_tot_ms = sum(total_cycle_times_ms) / len(total_cycle_times_ms)

        print(f"  * 12띠 JPEG 인코딩 시간 : 평균 {avg_enc_ms:.2f}ms (최대 {max_enc_ms:.2f}ms) [기준: 66ms 이하]")
        print(f"  * 캡처 + 인코딩 합산    : 평균 {avg_tot_ms:.2f}ms (약 {1000.0 / avg_tot_ms:.1f} fps 처리 가능)")
        print("=" * 65 + "\n")

    finally:
        close_camera(cap)


if __name__ == "__main__":
    test_audio_capture(num_blocks=250)
    test_video_and_strip_encoding(num_perf_frames=45)
    print("[완료] A 파트 1~3일차 모든 검증 테스트가 정상적으로 끝났습니다.")
