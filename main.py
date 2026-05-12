"""Serial Tool 程序入口。

业务实现已拆分到两个包：
    - ``app/``    —— v1.3.0 经典模式（MainShell）
    - ``app_v2/`` —— 仿 SecureCRT 重构分支（V2MainShell，带会话管理器）

本文件保持极简，只负责：解析启动参数、拉起 QApplication、加载样式、
设置图标、创建主窗口并进入事件循环。

启动参数
========
    python main.py              # 经典模式（默认，保持向后兼容）
    python main.py --v2         # v2 会话管理模式
    python main.py --classic    # 显式指定经典模式

教学要点：为什么不用 argparse？
    - 启动开关只 2 个且相互排斥，轻量 sys.argv 扫描更直观
    - argparse 会吃掉 Qt 自己认识的参数（如 -platform windows:dpiawareness）
      如需兼容 Qt CLI，最好把未识别参数透传给 QApplication
"""
from __future__ import annotations

import sys

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication

from app.utils import load_stylesheet, apply_app_icon


def _pick_mode() -> str:
    """从 sys.argv 挑出 --v2 / --classic；返回 'v2' 或 'classic'（默认）。"""
    if "--v2" in sys.argv:
        sys.argv.remove("--v2")
        return "v2"
    if "--classic" in sys.argv:
        sys.argv.remove("--classic")
    return "classic"


def main() -> int:
    mode = _pick_mode()

    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_EnableHighDpiScaling, True)
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    load_stylesheet(app)
    app_icon = apply_app_icon(app)

    # 多语言：必须在创建任何窗口前 init，让窗口构造时直接拿到正确语言
    from app import i18n
    i18n.init()

    if mode == "v2":
        from app_v2.v2_window import V2MainShell
        win = V2MainShell(app_icon=app_icon)
    else:
        from app.main_shell import MainShell
        win = MainShell(app_icon=app_icon)

    if not app_icon.isNull():
        win.setWindowIcon(app_icon)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
