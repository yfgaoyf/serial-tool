"""通用工具函数：资源路径、样式加载、卡片工厂、应用图标。
教学要点：
    - 这些函数与业务无关，单独抽出可被任意 UI 模块复用
    - 不依赖 window 模块，避免循环导入（utils 依赖方向：单向被引用）
"""
from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (
    QApplication, QFrame, QGraphicsDropShadowEffect,
)


def resource_path(relative: str) -> Path:
    """兼容开发环境与 PyInstaller 单文件打包后的资源路径。
    PyInstaller 打包后会把 --add-data 中的资源解压到 sys._MEIPASS 目录。
    """
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / relative


def load_stylesheet(app: QApplication) -> None:
    qss_path = resource_path("styles/apple.qss")
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))


def make_card() -> QFrame:
    """创建带阴影的卡片容器（苹果风格的关键视觉元素）。"""
    card = QFrame()
    card.setObjectName("card")
    card.setFrameShape(QFrame.Shape.NoFrame)
    shadow = QGraphicsDropShadowEffect()
    shadow.setBlurRadius(18)
    shadow.setOffset(0, 2)
    shadow.setColor(QColor(0, 0, 0, 22))
    card.setGraphicsEffect(shadow)
    return card


def apply_app_icon(app: QApplication) -> QIcon:
    """加载 assets/serial.ico 作为应用全局图标，并设置 Windows 任务栏归属。
    教学要点：
        - Windows 任务栏依据 AppUserModelID 给图标分组；不设的话 Python
          解释器跑出来的所有窗口都会顶着 python.exe 的图标
        - QApplication.setWindowIcon 影响弹窗、对话框；MainWindow.setWindowIcon
          影响该窗口本身。两者都设上最稳
        - 资源路径用 resource_path，兼容 PyInstaller 单文件解压目录
    """
    ico_path = resource_path("assets/serial.ico")
    icon = QIcon(str(ico_path)) if ico_path.exists() else QIcon()
    if not icon.isNull():
        app.setWindowIcon(icon)
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "com.trae.serialtool"
            )
        except (OSError, AttributeError):
            pass
    return icon
