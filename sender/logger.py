import logging
import os
from datetime import datetime

def setup_logger(name="sender", log_file="results/sender.log"):
    os.makedirs(os.path.dirname(log_file), exist_ok=True)
    
    logger = logging.getLogger(name)
    logger.setLevel(logging.INFO)
    
    if logger.handlers:
        return logger

    formatter = logging.Formatter('[%(asctime)s] [%(levelname)s] %(message)s')

    file_handler = logging.FileHandler(log_file, encoding='utf-8')
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger

class SenderLogger:
    def __init__(self, log_path="results/sender_metrics.csv"):
        self.log_path = log_path
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        is_new = not os.path.exists(log_path)
        self._f = open(log_path, 'a', encoding='utf-8')
        if is_new:
            self._f.write("timestamp,media_type,seq,bytes,cond_id\n")

    def log_packet(self, media_type, seq, byte_size, cond_id=0):
        ts = datetime.now().isoformat()
        self._f.write(f"{ts},{media_type},{seq},{byte_size},{cond_id}\n")

    def close(self):
        self._f.close()
