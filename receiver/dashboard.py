import sys
import threading
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QGridLayout, QGroupBox
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QImage, QPixmap
import pyqtgraph as pg


class DashboardWindow(QMainWindow):
    signal_metrics = pyqtSignal(dict)
    signal_frame = pyqtSignal(object)
    signal_ready = pyqtSignal(object)

    def __init__(self, stop_event=None):
        super().__init__()
        self.stop_event = stop_event
        self.jb = None
        self.is_buffer_enabled = True

        # 그래프 데이터 시계열 기록용 배열 (최대 60초 저장)
        self.time_history = []
        self.loss_history = []
        self.delay_history = []
        self.jitter_history = []
        self.fps_history = []
        self.skew_history = []
        self.time_counter = 0

        self.setWindowTitle("UDP Streaming Quality Dashboard")
        self.resize(1100, 800)

        self.signal_metrics.connect(self.update_metrics)
        self.signal_frame.connect(self.update_frame)
        self.signal_ready.connect(self.set_jitter_buffer)

        self.init_ui()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)

        # 1. 왼쪽: 영상 표시 레이블
        self.video_label = QLabel("Waiting for Video Stream...")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color: black; color: white;")
        self.video_label.setMinimumSize(540, 400)
        main_layout.addWidget(self.video_label, stretch=1)

        # 2. 오른쪽: 수치 레이블 + 분리된 pyqtgraph 그래프 3개
        right_layout = QVBoxLayout()
        main_layout.addLayout(right_layout, stretch=1)

        # 지표 그룹박스
        metrics_group = QGroupBox("Quality Metrics")
        metrics_layout = QGridLayout()

        metrics_layout.addWidget(QLabel("Loss Rate:"), 0, 0)
        self.lbl_loss = QLabel("0.0 %")
        metrics_layout.addWidget(self.lbl_loss, 0, 1)

        metrics_layout.addWidget(QLabel("Delay:"), 1, 0)
        self.lbl_delay = QLabel("- ms")
        metrics_layout.addWidget(self.lbl_delay, 1, 1)

        metrics_layout.addWidget(QLabel("Jitter:"), 2, 0)
        self.lbl_jitter = QLabel("0.0 ms")
        metrics_layout.addWidget(self.lbl_jitter, 2, 1)

        metrics_layout.addWidget(QLabel("FPS:"), 3, 0)
        self.lbl_fps = QLabel("0.0")
        metrics_layout.addWidget(self.lbl_fps, 3, 1)

        metrics_layout.addWidget(QLabel("Stutter Count (Gaps):"), 4, 0)
        self.lbl_stutter = QLabel("0")
        metrics_layout.addWidget(self.lbl_stutter, 4, 1)

        metrics_group.setLayout(metrics_layout)
        right_layout.addWidget(metrics_group)

        # Jitter Buffer 토글 버튼
        self.btn_buffer = QPushButton("Buffer: ON")
        self.btn_buffer.setEnabled(False)
        self.btn_buffer.clicked.connect(self.toggle_buffer)
        right_layout.addWidget(self.btn_buffer)

        # ---- 그래프 3개로 분리 ----
        # 1) 손실률 그래프 (Loss)
        self.graph_loss = pg.PlotWidget(title="Loss Rate (%)")
        self.graph_loss.setBackground('w')
        self.graph_loss.showGrid(x=True, y=True)
        self.curve_loss = self.graph_loss.plot(pen=pg.mkPen('r', width=2), name="Loss (%)")
        right_layout.addWidget(self.graph_loss)

        # 2) 지연 및 지터 그래프 (Delay & Jitter)
        self.graph_dj = pg.PlotWidget(title="Delay & Jitter (ms)")
        self.graph_dj.setBackground('w')
        self.graph_dj.addLegend()
        self.graph_dj.showGrid(x=True, y=True)
        self.curve_delay = self.graph_dj.plot(pen=pg.mkPen('g', width=2), name="Delay (ms)")
        self.curve_jitter = self.graph_dj.plot(pen=pg.mkPen('b', width=2), name="Jitter (ms)")
        right_layout.addWidget(self.graph_dj)

        # 3) FPS 및 Skew 그래프 (FPS & Skew)
        self.graph_fs = pg.PlotWidget(title="FPS & Skew (ms)")
        self.graph_fs.setBackground('w')
        self.graph_fs.addLegend()
        self.graph_fs.showGrid(x=True, y=True)
        self.curve_fps = self.graph_fs.plot(pen=pg.mkPen('m', width=2), name="FPS")
        self.curve_skew = self.graph_fs.plot(pen=pg.mkPen('c', width=2), connect="finite", name="Skew (ms)")
        right_layout.addWidget(self.graph_fs)

    @pyqtSlot(object)
    def set_jitter_buffer(self, jb):
        self.jb = jb
        self.btn_buffer.setEnabled(True)

    def toggle_buffer(self):
        if self.jb is None:
            return
        self.is_buffer_enabled = not self.is_buffer_enabled
        self.jb.set_enabled(self.is_buffer_enabled)
        self.btn_buffer.setText("Buffer: ON" if self.is_buffer_enabled else "Buffer: OFF")

    @pyqtSlot(dict)
    def update_metrics(self, metrics):
        loss_pct = metrics.get('loss_pct', 0.0)
        delay_raw = metrics.get('delay_ms', '')
        jitter_ms = metrics.get('jitter_ms', 0.0)
        fps_val = metrics.get('fps', 0.0)
        gaps_val = metrics.get('gaps', 0)
        skew_raw = metrics.get('skew_ms', '')

        # Loss Rate
        self.lbl_loss.setText(f"{loss_pct:.2f} %")

        # Delay
        if delay_raw == '' or delay_raw is None:
            self.lbl_delay.setText("- ms")
            delay_val_num = float('nan')  # 빈칸인 경우 NaN으로 그래프에서 표현 생략
        else:
            try:
                delay_val_num = float(delay_raw)
                self.lbl_delay.setText(f"{delay_val_num:.1f} ms")
            except (ValueError, TypeError):
                self.lbl_delay.setText("- ms")
                delay_val_num = float('nan')

        # Skew
        if skew_raw == '' or skew_raw is None:
            skew_val_num = float('nan')  # 빈칸인 경우 NaN으로 처리하여 건너뜀
        else:
            try:
                skew_val_num = float(skew_raw)
            except (ValueError, TypeError):
                skew_val_num = float('nan')

        self.lbl_jitter.setText(f"{jitter_ms:.1f} ms")
        self.lbl_fps.setText(f"{fps_val:.1f}")
        self.lbl_stutter.setText(f"{gaps_val}")

        # 시계열 데이터 관리
        self.time_counter += 1
        self.time_history.append(self.time_counter)
        self.loss_history.append(loss_pct)
        self.delay_history.append(delay_val_num)
        self.jitter_history.append(jitter_ms)
        self.fps_history.append(fps_val)
        self.skew_history.append(skew_val_num)

        if len(self.time_history) > 60:
            self.time_history.pop(0)
            self.loss_history.pop(0)
            self.delay_history.pop(0)
            self.jitter_history.pop(0)
            self.fps_history.pop(0)
            self.skew_history.pop(0)

        # pyqtgraph 업데이트
        self.curve_loss.setData(self.time_history, self.loss_history)
        self.curve_delay.setData(self.time_history, self.delay_history)
        self.curve_jitter.setData(self.time_history, self.jitter_history)
        self.curve_fps.setData(self.time_history, self.fps_history)
        self.curve_skew.setData(self.time_history, self.skew_history)

    @pyqtSlot(object)
    def update_frame(self, frame):
        if frame is None:
            return
        h, w, ch = frame.shape
        bytes_per_line = ch * w
        q_img = QImage(frame.data, w, h, bytes_per_line, QImage.Format.Format_BGR888)
        pixmap = QPixmap.fromImage(q_img)
        self.video_label.setPixmap(pixmap.scaled(
            self.video_label.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation
        ))

    def closeEvent(self, event):
        if self.stop_event is not None:
            self.stop_event.set()
        event.accept()


app = None
dashboard_window = None


def run():
    global app, dashboard_window
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    dashboard_window = DashboardWindow()
    dashboard_window.show()
    app.exec()


def on_ready(jb):
    if dashboard_window:
        dashboard_window.signal_ready.emit(jb)


def on_metrics(metrics):
    if dashboard_window:
        dashboard_window.signal_metrics.emit(metrics)


def on_frame(frame):
    if dashboard_window:
        dashboard_window.signal_frame.emit(frame)


# 단독 실행 처리
if __name__ == '__main__':
    import receiver_main

    stop = threading.Event()
    args = receiver_main.parse_args(sys.argv[1:])

    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)

    dashboard_window = DashboardWindow(stop_event=stop)
    dashboard_window.show()

    recv_thread = threading.Thread(
        target=receiver_main.run,
        args=(args,),
        kwargs={
            'on_ready': on_ready,
            'on_metrics': on_metrics,
            'on_frame': on_frame,
            'stop': stop
        },
        daemon=True
    )
    recv_thread.start()

    sys.exit(app.exec())