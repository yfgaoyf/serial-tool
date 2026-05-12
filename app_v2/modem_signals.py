"""DCD / DSR / CTS / RI 状态 LED 组件。

串口控制信号科普
================
除了收发数据线 (TX/RX)，RS-232 还有几根"带外信令"线：

    DCD (Data Carrier Detect)  载波检测。Modem 时代表示"对方接通了"；
                               嵌入式项目里常被复用作"设备就绪"。
    DSR (Data Set Ready)       数据终端就绪。
    CTS (Clear To Send)        "可以发送了"——硬件流控的核心信号。
    RI  (Ring Indicator)       振铃指示。Modem 时代"电话响了"。

在开发板调试时这些灯能帮助判断：
    - 连线对不对（RX/TX 交叉？地线？）
    - 硬件流控是否工作（对端拉 CTS 到低我方是否真的停发）
    - 目标设备是否真的在线（DSR）

实现策略
========
pyserial 的 serial.Serial 暴露同步只读属性：
    .cd    → DCD
    .dsr   → DSR
    .cts   → CTS
    .ri    → RI

这些读取是"瞬时"的——串口驱动调用 ioctl 获取当前电平。
用 QTimer 以 250ms 节奏轮询即可（人眼识别阈值大约 100ms，
500ms 会明显延迟；250ms 是可接受甜蜜点）。
"""

from __future__ import annotations

from typing import Optional, Callable

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QPainter, QColor, QBrush
from PyQt6.QtWidgets import QWidget, QHBoxLayout, QLabel, QSizePolicy


class _Led(QWidget):
    """单个圆形 LED 指示灯。

    采用自绘避免依赖图片资源。尺寸固定 10×10 px，
    "点亮"状态用明亮主色，"熄灭"用浅灰。
    """

    ACTIVE_COLOR = QColor("#34C759")
    INACTIVE_COLOR = QColor("#D1D1D6")

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._active = False
        self.setFixedSize(10, 10)

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(self.ACTIVE_COLOR if self._active else self.INACTIVE_COLOR))
        p.drawEllipse(0, 0, self.width() - 1, self.height() - 1)


class ModemSignalsPanel(QWidget):
    """DCD / DSR / CTS / RI 四个 LED 的水平排列组件。

    用法
    ----
    panel = ModemSignalsPanel()
    panel.bind_serial(lambda: session.ser)    # 传 getter 而非 Serial 实例，
                                              # 因为断开重连会换对象
    panel.start()                             # 启动 250ms 轮询
    panel.stop()                              # 会话关闭时调

    教学要点
    --------
    为什么用 getter 而不是直接传 serial 对象？
        v1.3.0 的 SerialToolWindow.ser 会被 _connect/_disconnect 重新赋值。
        如果 panel 捕获了旧对象引用，断开后再打开就读不到新状态。
        用 getter "按需取最新" 是最简洁的解耦方式。
    """

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("modemSignalsPanel")
        self._serial_getter: Optional[Callable[[], object]] = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(8)

        self._leds: dict[str, _Led] = {}
        for name in ("DCD", "DSR", "CTS", "RI"):
            lbl = QLabel(name)
            lbl.setStyleSheet("color:#8E8E93; font-size:11px;")
            led = _Led()
            self._leds[name] = led
            layout.addWidget(led)
            layout.addWidget(lbl)

        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Maximum)

        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._poll)

    # ---------------------------------------------------------------- 公共 API
    def bind_serial(self, getter: Callable[[], object]) -> None:
        self._serial_getter = getter

    def start(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        for led in self._leds.values():
            led.set_active(False)

    # ---------------------------------------------------------------- 内部
    def _poll(self) -> None:
        ser = self._serial_getter() if self._serial_getter else None
        if ser is None or not getattr(ser, "is_open", False):
            for led in self._leds.values():
                led.set_active(False)
            return
        # 读取信号属性失败不要让 UI 崩 —— 用 try 兜底
        try:
            self._leds["DCD"].set_active(bool(ser.cd))
            self._leds["DSR"].set_active(bool(ser.dsr))
            self._leds["CTS"].set_active(bool(ser.cts))
            self._leds["RI"].set_active(bool(ser.ri))
        except (OSError, AttributeError):
            pass
