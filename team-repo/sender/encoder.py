# sender/encoder.py
import cv2
import numpy as np

from protocol import MAX_PAYLOAD, VIDEO_W, VIDEO_H, VIDEO_STRIPS

STRIP_H = VIDEO_H // VIDEO_STRIPS  # 240 // 12 = 20행


def encode_strip(strip, limit=MAX_PAYLOAD):
    """가로 띠 1개(20x320x3)를 limit(1,170)byte 이하의 JPEG bytes로 압축"""
    if strip is None or not isinstance(strip, np.ndarray):
        raise ValueError("encode_strip 입력은 유효한 numpy.ndarray여야 합니다.")

    # 가로 띠 크기 확인 (20x320x3)
    assert strip.shape == (STRIP_H, VIDEO_W, 3), (
        f"가로 띠 크기 오류: 기대값 ({STRIP_H}, {VIDEO_W}, 3), 실제 {strip.shape}"
    )

    # 품질(q)을 75부터 15까지 5씩 내려가며 limit(1,170byte) 이하가 되는 첫 값을 사용
    for q in range(75, 14, -5):
        encode_params = [
            cv2.IMWRITE_JPEG_QUALITY, q,
            cv2.IMWRITE_JPEG_OPTIMIZE, 1,
        ]
        ok, encoded_buf = cv2.imencode(".jpg", strip, encode_params)
        if not ok:
            continue

        jpeg_bytes = encoded_buf.tobytes()
        if len(jpeg_bytes) <= limit:
            return jpeg_bytes

    # q=15에서도 limit 이하로 들어가지 않으면 None 반환 (호출부에서 전송 생략 처리)
    return None
