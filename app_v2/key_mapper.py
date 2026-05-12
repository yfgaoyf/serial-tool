"""Qt 按键事件 → VT100 / xterm 字节序列。

背景知识
========
当终端处于"键盘直发"模式时，每一次按键都要立刻被编码为串口字节发出。
不同按键遵循不同家族的编码约定：

    可见字符         → UTF-8 编码即可
    Enter            → 由会话的 SendNewline 决定（\r / \n / \r\n）
    Backspace        → 0x7F（DEL）最通用；也有设备期望 0x08
    Tab              → \t (0x09)
    Esc              → \x1b
    Ctrl + A..Z      → 0x01..0x1A（ASCII 控制字符原理）
    方向键 / Home 等 → CSI 序列：\x1b[A / \x1b[B / \x1b[C / \x1b[D ...
    F1..F4           → SS3 序列：\x1bOP / \x1bOQ / \x1bOR / \x1bOS
    F5..F12          → CSI~ 序列：\x1b[15~ ... \x1b[24~

为什么独立成模块？
    - 逻辑纯函数（输入事件 → 输出 bytes），无 Qt UI 依赖可单元测试
    - 未来支持 "DECCKM 应用光标模式" 只需改一张表
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent

from .line_ending import SendNewline, build_send_suffix


# 方向键 / 编辑键的 CSI 序列（ANSI / normal 光标模式）
_CSI_MAP = {
    Qt.Key.Key_Up:        b"\x1b[A",
    Qt.Key.Key_Down:      b"\x1b[B",
    Qt.Key.Key_Right:     b"\x1b[C",
    Qt.Key.Key_Left:      b"\x1b[D",
    Qt.Key.Key_Home:      b"\x1b[H",
    Qt.Key.Key_End:       b"\x1b[F",
    Qt.Key.Key_PageUp:    b"\x1b[5~",
    Qt.Key.Key_PageDown:  b"\x1b[6~",
    Qt.Key.Key_Insert:    b"\x1b[2~",
    Qt.Key.Key_Delete:    b"\x1b[3~",
}

# 功能键
_FN_MAP = {
    Qt.Key.Key_F1:  b"\x1bOP",
    Qt.Key.Key_F2:  b"\x1bOQ",
    Qt.Key.Key_F3:  b"\x1bOR",
    Qt.Key.Key_F4:  b"\x1bOS",
    Qt.Key.Key_F5:  b"\x1b[15~",
    Qt.Key.Key_F6:  b"\x1b[17~",
    Qt.Key.Key_F7:  b"\x1b[18~",
    Qt.Key.Key_F8:  b"\x1b[19~",
    Qt.Key.Key_F9:  b"\x1b[20~",
    Qt.Key.Key_F10: b"\x1b[21~",
    Qt.Key.Key_F11: b"\x1b[23~",
    Qt.Key.Key_F12: b"\x1b[24~",
}


def encode_key(
    event: QKeyEvent,
    send_newline: SendNewline = SendNewline.CRLF,
    encoding: str = "utf-8",
    backspace_sends_del: bool = True,
) -> Optional[bytes]:
    """把一次 keyPressEvent 翻译成待发送字节。

    返回 None 表示"这个按键终端不消费"（例如纯修饰键、无文本的 Shift 本身）。

    参数
    ----
    send_newline
        Enter 键映射目标，默认 CRLF；短链接终端常用 CR，Linux 登录常用 LF。
    encoding
        可见字符的编码方式，与会话 TerminalOptions.encoding 保持一致。
    backspace_sends_del
        True 时 Backspace 发 0x7F（兼容 bash/大多数 *nix shell）
        False 时发 0x08（部分老嵌入式固件）
    """
    key = event.key()
    mods = event.modifiers()

    # 纯修饰键自身按下时 Qt 也会触发 keyPressEvent，但无文本，应忽略
    if key in (
        Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt,
        Qt.Key.Key_Meta, Qt.Key.Key_AltGr, Qt.Key.Key_CapsLock,
        Qt.Key.Key_NumLock, Qt.Key.Key_ScrollLock,
    ):
        return None

    # --------- 特殊按键优先 ---------
    if key == Qt.Key.Key_Return or key == Qt.Key.Key_Enter:
        # Ctrl+Enter 单独走 \n，便于对接某些"Ctrl+回车 = 新行"的固件
        if mods & Qt.KeyboardModifier.ControlModifier:
            return b"\n"
        return build_send_suffix(send_newline) or b"\r"

    if key == Qt.Key.Key_Backspace:
        return b"\x7f" if backspace_sends_del else b"\x08"

    if key == Qt.Key.Key_Tab:
        return b"\t"

    if key == Qt.Key.Key_Escape:
        return b"\x1b"

    if key in _CSI_MAP:
        return _CSI_MAP[key]

    if key in _FN_MAP:
        return _FN_MAP[key]

    # --------- Ctrl 组合：Ctrl+A..Z / Ctrl+[ \ ] ^ _ ---------
    if mods & Qt.KeyboardModifier.ControlModifier and not (
        mods & Qt.KeyboardModifier.AltModifier
    ):
        if Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            return bytes([key - Qt.Key.Key_A + 1])
        # Ctrl+Space = NUL（常用于调试）
        if key == Qt.Key.Key_Space:
            return b"\x00"
        # Ctrl+[ = ESC, Ctrl+\ = FS, Ctrl+] = GS, Ctrl+^ = RS, Ctrl+_ = US
        ctrl_punct = {
            Qt.Key.Key_BracketLeft:  b"\x1b",
            Qt.Key.Key_Backslash:    b"\x1c",
            Qt.Key.Key_BracketRight: b"\x1d",
            Qt.Key.Key_AsciiCircum:  b"\x1e",
            Qt.Key.Key_Underscore:   b"\x1f",
        }
        if key in ctrl_punct:
            return ctrl_punct[key]

    # --------- Alt + 字符：前缀 ESC（xterm 行为）---------
    text = event.text()
    if mods & Qt.KeyboardModifier.AltModifier and text:
        try:
            payload = text.encode(encoding, errors="replace")
        except LookupError:
            payload = text.encode("utf-8", errors="replace")
        return b"\x1b" + payload

    # --------- 可见字符 ---------
    if text:
        try:
            return text.encode(encoding, errors="replace")
        except LookupError:
            return text.encode("utf-8", errors="replace")

    return None
