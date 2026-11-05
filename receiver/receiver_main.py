"""수신 프로그램. C의 udp_receiver와 D의 지터 버퍼·재생·지표를 합친 것.

실행 (저장소 맨 위 폴더에서):
    python receiver/receiver_main.py
    python receiver/receiver_main.py --buffer off
    python receiver/receiver_main.py --delay-ms 100 --conceal repeat
    python receiver/receiver_main.py --no-speaker --no-video
종료는 영상 창에서 q 또는 Ctrl+C. 결과는 results/rx_metrics.csv 에 1초마다 한 줄씩 쌓인다.

대시보드에서는 run()을 스레드로 실행해서 쓴다.
on_ready로 지터 버퍼(jb)를 받고, on_metrics로 1초마다 지표, on_frame으로 영상 프레임을 받는다.
on_frame을 넘기면 OpenCV 창은 띄우지 않고, stop.set()으로 종료한다.
"""
import argparse
import os
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

from protocol import MEDIA_AUDIO, MEDIA_VIDEO, MEDIA_TIME_REP, UDP_PORT, flags_cond
from udp_receiver import (create_receiver_socket, receive_packet, parse_packet,
                          DuplicateFilter, VideoAssembler)
from jitter_buffer import JitterBuffer
from clock_sync import ClockSync
from quality import QualityMonitor, MetricsLogger
from av_sync import VideoSync, suggest_delay_ms


class FakeSpeaker:
    """스피커 없이 돌릴 때 쓴다. write()가 20ms씩 기다린다."""

    def __init__(self):
        self._next = None

    def write(self, pcm):
        now = time.monotonic()
        self._next = now + 0.02 if self._next is None else max(self._next + 0.02, now)
        wait = self._next - now
        if wait > 0:
            time.sleep(wait)

    def stop_stream(self):
        pass

    def close(self):
        pass


def open_output(use_speaker):
    if use_speaker:
        import player
        pa, out = player.open_speaker_stream()
        return player, pa, out
    sys.modules.setdefault('pyaudio', types.ModuleType('pyaudio'))
    import player
    return player, None, FakeSpeaker()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description='수신 프로그램 (C + D)')
    p.add_argument('--buffer', choices=['on', 'off'], default='on', help='지터 버퍼 ON/OFF')
    p.add_argument('--delay-ms', type=int, default=60, help='지터 버퍼 목표 지연 (기본 60ms)')
    p.add_argument('--conceal', choices=['silence', 'repeat'], default='silence',
                   help='빈 자리 채우는 방식')
    p.add_argument('--look-ahead-ms', type=int, default=0, help='A/V 동기화 look_ahead (0/20/40)')
    p.add_argument('--auto-delay', action='store_true',
                   help='영상이 계속 늦으면 5초마다 버퍼 지연을 늘린다 (150ms 한도)')
    p.add_argument('--port', type=int, default=UDP_PORT)
    p.add_argument('--out', default=os.path.join(ROOT, 'results', 'rx_metrics.csv'))
    p.add_argument('--seconds', type=float, default=0, help='이 시간이 지나면 자동 종료 (0이면 계속)')
    p.add_argument('--no-speaker', action='store_true', help='스피커 대신 가짜 출력 사용')
    p.add_argument('--no-video', action='store_true', help='영상 창을 띄우지 않음')
    p.add_argument('--quiet', action='store_true', help='1초마다 출력하지 않음')
    return p.parse_args(argv)


def fmt(v, unit=''):
    return '-' if v == '' or v is None else f'{v}{unit}'


def run(args, on_ready=None, on_metrics=None, on_frame=None, stop=None):
    player, pa, out = open_output(not args.no_speaker)
    cv2 = None
    if not args.no_video and on_frame is None:
        import cv2

    sock = create_receiver_socket(args.port)
    jb = JitterBuffer(delay_ms=args.delay_ms, enabled=(args.buffer == 'on'),
                      conceal=args.conceal)
    qm, logger = QualityMonitor(), MetricsLogger(args.out)
    clock, vsync = ClockSync(sock), VideoSync(look_ahead_ms=args.look_ahead_ms)
    dedupe, vasm = DuplicateFilter(), VideoAssembler()

    audio_ts = [None]   # 재생 중인 블록의 캡처 시각

    def on_block(ts, kind):
        if ts is not None:
            audio_ts[0] = ts

    pt = player.PlaybackThread(jb, out, on_block=on_block)
    pt.start()
    clock.start()
    if on_ready is not None:
        on_ready(jb)

    cond, prev_cond, seg = None, None, 0
    recent = []         # --auto-delay 에서 쓰는 최근 5초 값
    t_start = last_snap = last_key = time.monotonic()
    print(f'[수신] 포트 {args.port}, 버퍼 {args.buffer.upper()} {args.delay_ms}ms, '
          f'보정 {args.conceal}, 기록 {args.out}')
    print('[수신] 송신 프로그램을 켜면 시작됩니다. 종료는 q 또는 Ctrl+C')

    try:
        while stop is None or not stop.is_set():
            got = receive_packet(sock)
            if got:
                data, addr = got
                now = time.perf_counter_ns()
                pkt = parse_packet(data)
                if pkt is not None:
                    if pkt['media_type'] == MEDIA_TIME_REP:
                        clock.handle_reply(data, now)
                    elif pkt['media_type'] in (MEDIA_AUDIO, MEDIA_VIDEO):
                        clock.set_peer(addr)
                        c = flags_cond(pkt['flags'])
                        # 조건이 바뀌면 구간 +1. 직전 조건의 늦은 패킷은 무시
                        if c != cond and c != prev_cond:
                            prev_cond, cond, seg = cond, c, seg + 1
                        if dedupe.is_new(pkt):
                            if pkt['media_type'] == MEDIA_AUDIO:
                                qm.record_audio(pkt['seq'], pkt['send_ts'], now,
                                                clock.one_way_ms(pkt['send_ts'], now))
                                jb.push(pkt['seq'], pkt['capture_ts'], pkt['payload'])
                            else:
                                for ts, frame in vasm.push(pkt):
                                    vsync.push(ts, frame)

            for ts, frame in vasm.flush_expired():
                vsync.push(ts, frame)

            frame, skew = vsync.pick(audio_ts[0])
            if frame is not None:
                qm.record_video_shown(skew)
                if on_frame is not None:
                    on_frame(frame)
                elif cv2 is not None:
                    cv2.imshow('receiver', cv2.resize(frame, (640, 480),
                                                      interpolation=cv2.INTER_NEAREST))

            t = time.monotonic()
            if cv2 is not None and t - last_key >= 0.015:
                last_key = t
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break

            if t - last_snap >= 1.0:
                last_snap = t
                row = qm.snapshot(jb.stats(), cond_id=cond or 0, seg=seg)
                logger.write(row)
                if on_metrics is not None:
                    on_metrics(row)
                if not args.quiet:
                    print(f"[조건 {row['cond_id']:>2} 구간 {row['seg']:>2}] "
                          f"손실 {row['loss_pct']:>5}%  지연 {fmt(row['delay_ms'], 'ms'):>8}  "
                          f"지터 {row['jitter_ms']:>6}ms  fps {row['fps']:>4}  "
                          f"skew {fmt(row['skew_ms'], 'ms'):>8}  끊김 {row['gaps']:>4}  "
                          f"버퍼 {row['depth']:>2}")
                if args.auto_delay and jb.enabled:
                    recent.append((row['skew_ms'], row['delay_ms']))
                    if len(recent) >= 5:
                        sk = [s for s, _ in recent if s != '']
                        dl = [d for _, d in recent if d != '']
                        new = suggest_delay_ms(jb.delay_ms,
                                               sum(sk) / len(sk) if sk else None,
                                               oneway_ms=sum(dl) / len(dl) if dl else 0.0)
                        if new != jb.delay_ms:
                            print(f'[A/V] 영상이 늦어서 버퍼 지연 {jb.delay_ms} -> {new}ms')
                            jb.set_delay_ms(new)
                        recent.clear()

            if pt.error is not None:
                print('[수신] 재생 스레드 오류:', pt.error)
                break
            if args.seconds and t - t_start >= args.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        pt.stop()
        pt.join(timeout=1)
        clock.stop()
        sock.close()
        out.stop_stream()
        out.close()
        if pa is not None:
            pa.terminate()
        if cv2 is not None:
            cv2.destroyAllWindows()

    tot, st = qm.totals(), jb.stats()
    print('\n[수신 종료]')
    print(f"  음성: 기대 {tot['expected']}개, 받음 {tot['received']}개, 손실 {tot['loss_pct']}%, "
          f"지터 {tot['jitter_ms']}ms")
    print(f"  지터 버퍼: 재생 {st['played']}, 채움 {st['concealed']}, 끊김 {st['gaps']}, "
          f"늦어서 버림 {st['late_dropped']}, 뒤바뀜 {st['reordered']}, 재버퍼링 {st['rebuffers']}")
    print(f"  영상: 완성 {vasm.frames_complete}, 채워서 표시 {vasm.frames_filled}, "
          f"늦어서 버림 {vasm.frames_dropped}, 화면 표시 {vsync.shown}")
    print(f"  시계 offset: {round(clock.offset_ns / 1e3)}µs (같은 PC면 0 근처)")


def main():
    run(parse_args())


if __name__ == '__main__':
    main()
