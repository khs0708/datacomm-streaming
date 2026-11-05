import sys
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QGridLayout, QGroupBox
)
from PyQt6.QtCore import Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QImage, QPixmap


class DashboardWindow(QMainWindow):
    signal_metrics = pyqtSignal(dict)
    signal_frame = pyqtSignal(object)
    signal_ready = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.jb = None
        self.is_buffer_enabled = True

        self.setWindowTitle("UDP Streaming Quality Dashboard")
        self.resize(1000, 700)

        self.signal_metrics.connect(self.update_metrics)
        self.signal_frame.connect(self.update_frame)
        self.signal_ready.connect(self.set_jitter_buffer)

        self.init_ui()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)

        self.video_label = QLabel("Waiting for Video Stream...")
        self.video_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_label.setStyleSheet("background-color: black; color: white;")
        self.video_label.setMinimumSize(640, 480)
        main_layout.addWidget(self.video_label, stretch=2)

        right_layout = QVBoxLayout()
        main_layout.addLayout(right_layout, stretch=1)

        metrics_group = QGroupBox("Quality Metrics")
        metrics_layout = QGridLayout()

        metrics_layout.addWidget(QLabel("Loss Rate:"), 0, 0)
        self.lbl_loss = QLabel("0.0 %")
        metrics_layout.addWidget(self.lbl_loss, 0, 1)

        metrics_layout.addWidget(QLabel("Delay:"), 1, 0)
        self.lbl_delay = QLabel("0 ms")
        metrics_layout.addWidget(self.lbl_delay, 1, 1)

        metrics_layout.addWidget(QLabel("Jitter:"), 2, 0)
        self.lbl_jitter = QLabel("0 ms")
        metrics_layout.addWidget(self.lbl_jitter, 2, 1)

        metrics_layout.addWidget(QLabel("FPS:"), 3, 0)
        self.lbl_fps = QLabel("0")
        metrics_layout.addWidget(self.lbl_fps, 3, 1)

        metrics_layout.addWidget(QLabel("Stutter Count:"), 4, 0)
        self.lbl_stutter = QLabel("0")
        metrics_layout.addWidget(self.lbl_stutter, 4, 1)

        metrics_group.setLayout(metrics_layout)
        right_layout.addWidget(metrics_group)

        self.btn_buffer = QPushButton("Buffer: ON")
        self.btn_buffer.setEnabled(False)
        self.btn_buffer.clicked.connect(self.toggle_buffer)
        right_layout.addWidget(self.btn_buffer)

        right_layout.addStretch()

    @pyqtSlot(object)
    def set_jitter_buffer(self, jb):
        self.jb = jb
        self.btn_buffer.setEnabled(True)

    def toggle_buffer(self):
        if self.jb is None:
            return
        self.is_buffer_enabled = not self.is_buffer_enabled
        self.jb.set_enabled(self.is_buffer_enabled)
        if self.is_buffer_enabled:
            self.btn_buffer.setText("Buffer: ON")
        else:
            self.btn_buffer.setText("Buffer: OFF")

    @pyqtSlot(dict)
    def update_metrics(self, metrics):
        self.lbl_loss.setText(f"{metrics.get('loss_rate', 0.0):.2f} %")
        self.lbl_delay.setText(f"{metrics.get('delay', 0):.1f} ms")
        self.lbl_jitter.setText(f"{metrics.get('jitter', 0):.1f} ms")
        self.lbl_fps.setText(f"{metrics.get('fps', 0):.1f}")
        self.lbl_stutter.setText(f"{metrics.get('stutter_count', 0)}")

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