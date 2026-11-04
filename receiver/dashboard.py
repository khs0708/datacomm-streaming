import sys
from PyQt6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QPushButton, QLabel
from PyQt6.QtCore import QThread, pyqtSignal

class ReceiverThread(QThread):
    metrics_signal = pyqtSignal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.running = True

    def run(self):
        while self.running:
            self.msleep(1000)

    def stop(self):
        self.running = False
        self.wait()

class DashboardWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("UDP Streaming Dashboard (B-Role)")
        self.resize(400, 300)

        self.buffer_enabled = True

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        self.buffer_btn = QPushButton("Jitter Buffer: ON", self)
        self.buffer_btn.clicked.connect(self.toggle_buffer)
        layout.addWidget(self.buffer_btn)

        self.status_label = QLabel("상태: 대기 중...", self)
        layout.addWidget(self.status_label)

    def toggle_buffer(self):
        self.buffer_enabled = not self.buffer_enabled
        status_str = "ON" if self.buffer_enabled else "OFF"
        self.buffer_btn.setText(f"Jitter Buffer: {status_str}")
        print(f"[Dashboard] Buffer state changed to: {status_str}")

    def update_metrics(self, row: dict):
        loss = row.get("loss_pct", 0.0)
        delay = row.get("delay_ms", 0.0)
        self.status_label.setText(f"Loss: {loss:.1f}% | Delay: {delay:.1f}ms")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = DashboardWindow()
    window.show()
    sys.exit(app.exec())
