import math
import struct
import threading
import time

import pyaudio

SAMPLE_RATE = 8000    # 계획서: 8kHz / 16bit / mono (A의 캡처 설정과 같아야 한다)
CHANNELS = 1
BLOCK_SAMPLES = 160   # 20ms
BLOCK_BYTES = 320


def open_speaker_stream():
    """스피커 출력 스트림을 연다. 8000Hz가 안 열리는 장치면 오류 메시지에 장치 목록이 나온다."""
    pa = pyaudio.PyAudio()
    try:
        stream = pa.open(format=pyaudio.paInt16, channels=CHANNELS, rate=SAMPLE_RATE,
                         output=True, frames_per_buffer=BLOCK_SAMPLES)
    except Exception:
        for i in range(pa.get_device_count()):
            d = pa.get_device_info_by_index(i)
            print(i, d.get('name'), 'out', d.get('maxOutputChannels'),
                  'rate', d.get('defaultSampleRate'))
        raise
    return pa, stream


class PlaybackThread(threading.Thread):
    """지터 버퍼에서 20ms 블록을 꺼내 스피커로 보낸다.

    sleep 타이머를 쓰지 않는다. stream.write()는 장치가 소리를 소비하는 속도에 맞춰 막히므로
    오디오 장치의 박자가 곧 재생 타이머가 된다(계획서 리스크 표의 대응 방안).
    on_block(capture_ts, kind) 콜백으로 지금 재생 중인 블록의 캡처 시각을 알려 준다(A/V 동기화용).
    """

    def __init__(self, jb, stream, on_block=None):
        super().__init__(daemon=True)
        self.jb = jb
        self.stream = stream
        self.on_block = on_block
        self.error = None
        self._halt = threading.Event()     # Thread 안에 _stop이 이미 있어서 다른 이름을 썼다

    def run(self):
        try:
            while not self._halt.is_set():
                pcm, ts, kind = self.jb.pop()
                self.stream.write(pcm)
                if self.on_block is not None:
                    self.on_block(ts, kind)
        except Exception as e:      # 장치 오류 등. 스레드가 조용히 죽지 않게 기록해 둔다
            self.error = e

    def stop(self):
        self._halt.set()


def make_tone_blocks(seconds=2, freq=440, amp=8000):
    """데모용 사인파를 20ms(320byte) 블록 리스트로 만든다."""
    blocks, t = [], 0
    for _ in range(int(seconds * 1000 / 20)):
        samples = [int(amp * math.sin(2 * math.pi * freq * (t + i) / SAMPLE_RATE))
                   for i in range(BLOCK_SAMPLES)]
        t += BLOCK_SAMPLES
        blocks.append(struct.pack('<%dh' % BLOCK_SAMPLES, *samples))
    return blocks


if __name__ == '__main__':
    # 단독 테스트: 스피커에서 2초짜리 '삐-' 소리가 끊김 없이 나오고 gaps가 0이면 정상
    from jitter_buffer import JitterBuffer
    pa, out = open_speaker_stream()
    jb = JitterBuffer(delay_ms=60)
    pt = PlaybackThread(jb, out)
    pt.start()
    blocks = make_tone_blocks()
    t0 = time.monotonic()
    for seq, blk in enumerate(blocks):
        jb.push(seq, seq * 20_000_000, blk)
        wait = t0 + (seq + 1) * 0.02 - time.monotonic()    # sleep 오차가 쌓이지 않게 절대 시각 기준
        if wait > 0:
            time.sleep(wait)
    deadline = time.monotonic() + 1.0
    while jb.stats()['played'] < len(blocks) and time.monotonic() < deadline:
        time.sleep(0.005)
    pt.stop()                      # 마지막 블록을 재생한 직후 멈춘다(끝난 뒤 빈 버퍼는 끊김으로 세지 않음)
    pt.join(timeout=1)
    out.stop_stream()
    out.close()
    pa.terminate()
    print(jb.stats())
