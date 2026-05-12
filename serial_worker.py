"""
串口读取线程
==============
设计目的：将阻塞的串口 read 操作放到独立 QThread，避免阻塞 UI。
教学要点：
    - QThread + pyqtSignal 是 PyQt 解耦 IO 与界面的最佳实践
    - 通过 running 标志位优雅退出循环
"""
from __future__ import annotations

import serial
from PyQt6.QtCore import QThread, pyqtSignal


class SerialReadWorker(QThread):
    data_received = pyqtSignal(bytes)
    error_occurred = pyqtSignal(str)

    def __init__(self, ser: serial.Serial, parent=None):
        super().__init__(parent)
        self._ser = ser
        self._running = True

    def run(self) -> None:
        while self._running:
            try:
                if self._ser and self._ser.is_open:
                    n = self._ser.in_waiting
                    if n > 0:
                        data = self._ser.read(n)
                        if data:
                            self.data_received.emit(data)
                    else:
                        self.msleep(20)
                else:
                    self.msleep(50)
            except serial.SerialException as e:
                self.error_occurred.emit(str(e))
                break
            except OSError as e:
                self.error_occurred.emit(f"系统错误: {e}")
                break

    def stop(self) -> None:
        self._running = False
        self.wait(1000)
