"""pyte 驱动的终端视图控件。

设计目标
========
让 v2 会话的右侧面板拥有真实 VT100/ANSI 能力：
    - SGR 颜色（前景/背景/粗体/下划线/反白）
    - CSI 光标控制、清屏、清行
    - CR/LF/CRLF 行尾处理（配合 line_ending.RecvNormalizer）
    - 键盘直发模式（M3 再启用，此处预留 ``send_bytes`` 信号接口）

渲染策略：dirty 行增量更新
---------------------------
朴素做法：每次 feed 后重绘整屏 ——
    10 KB/s 数据流 = 每秒数百次全屏 DOM 重建，CPU 会被打满。

pyte 每次 ``Stream.feed`` 后会把本次被改动的行号塞进 ``screen.dirty``：
    - 我们只重绘这些行
    - 未变的行保持原 QTextBlock 不动
    - 脏集合处理完要 clear()，否则会越滚越大

渲染载体：QPlainTextEdit + 按行 HTML 块
---------------------------------------
1. QPlainTextEdit 比 QTextEdit 更适合只读大文本（无富文本编辑器开销）
2. 每行用 ``insertHtml`` 注入带颜色样式的 span
3. 光标暂不绘制（M3 再加：绘制一个 QRect 覆盖在光标位置的字符格上）

坐标系约定
----------
- pyte: (row, col) 从 0 开始，row 0 是最顶行
- QPlainTextEdit: QTextBlock 从 0 开始
- 本控件直接用"每行一个 block"的一一对应关系，简化映射

教学要点：为什么不用 "滚动缓冲 history"？
    pyte.HistoryScreen 会把滚出屏幕顶的行留作 history，但:
    - 串口调试场景下用户更关心"全部历史"，而非固定屏高
    - 因此我们用普通 Screen + 自己在 QPlainTextEdit 里累加"已滚出"的行
    - 具体做法：当 pyte 触发 index/scroll_up 时，把第 0 行先 append 到历史区
"""

from __future__ import annotations

import html
from dataclasses import dataclass

import pyte
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from PyQt6.QtGui import QFont, QTextCursor, QFontDatabase, QColor
from PyQt6.QtWidgets import QPlainTextEdit, QWidget

from .line_ending import RecvNormalizer, RecvNewline, SendNewline, build_send_suffix


# ------------------------------------------------------------------
# ANSI 标准 16 色 → CSS 颜色映射
# pyte 的 Char.fg / bg 返回字符串："black" / "red" / ... / "default" / "brightred" /
# 也可能是 6 位十六进制（256 色扩展时）。下面表覆盖标准 16 色；hex 走通用分支。
# ------------------------------------------------------------------
_COLOR_MAP = {
    "black": "#1C1C1E",
    "red": "#FF3B30",
    "green": "#34C759",
    "brown": "#B8860B",
    "blue": "#0A84FF",
    "magenta": "#AF52DE",
    "cyan": "#5AC8FA",
    "white": "#F2F2F7",
    "brightblack": "#636366",
    "brightred": "#FF453A",
    "brightgreen": "#30D158",
    "brightbrown": "#FFD60A",
    "brightblue": "#409CFF",
    "brightmagenta": "#BF5AF2",
    "brightcyan": "#64D2FF",
    "brightwhite": "#FFFFFF",
    # 部分 pyte 版本会用 yellow 替代 brown
    "yellow": "#FFCC00",
    "brightyellow": "#FFD60A",
}

_DEFAULT_FG = "#1C1C1E"
_DEFAULT_BG = "transparent"


def _resolve_color(name: str, fallback: str) -> str:
    """pyte 颜色名 → CSS 颜色。

    规则：
        - "default" / 空 → fallback
        - 标准 16 色名 → 查表
        - 6 位十六进制（pyte 256 色扩展）→ "#RRGGBB"
    """
    if not name or name == "default":
        return fallback
    if name in _COLOR_MAP:
        return _COLOR_MAP[name]
    # hex 颜色：pyte 直接给 "rrggbb"，不带 #
    if len(name) == 6:
        try:
            int(name, 16)
            return f"#{name}"
        except ValueError:
            pass
    return fallback


@dataclass
class TerminalStats:
    """渲染性能计数器（调试用，可通过信号暴露到状态栏）。"""
    feeds: int = 0
    rendered_lines: int = 0
    scrolled_lines: int = 0


class TerminalView(QPlainTextEdit):
    """pyte 驱动的终端视图。

    信号
    ----
    send_bytes(bytes)
        终端直发模式下，按键事件产生的待发送字节流。
        调用方（v2_window）连接到串口 write。M2 阶段暂不启用按键处理，
        只保留信号接口给 M3 使用。
    """

    send_bytes = pyqtSignal(bytes)

    def __init__(
        self,
        columns: int = 120,
        rows: int = 40,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("terminalView")
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.setMaximumBlockCount(0)  # 0 = 无限制；真正的"限行"由 _max_history 管

        self._apply_monospace_font()
        self._apply_default_palette()

        # 实例级调色板状态（M4）：被 set_palette 覆盖时 _wrap_span 会读这里
        self._palette_name = "default"
        self._palette_ansi_override: dict | None = None
        self._default_fg_override: str | None = None
        self._default_bg_override: str | None = None

        # pyte 核心：Screen 存显存 + 光标 + 属性；Stream 把字节流翻译成 Screen 动作
        self._screen = pyte.Screen(columns, rows)
        self._stream = pyte.Stream(self._screen)

        # 入站换行归一化器
        self._recv_norm = RecvNormalizer(RecvNewline.AUTO)

        # 出站换行设置（M3 键盘直发时消费）
        self._send_newline = SendNewline.CRLF

        # 键盘直发模式开关（M3）。True = 按键立刻走串口；False = 只读不发
        self._keyboard_passthrough = False
        self._key_encoding = "utf-8"
        self._backspace_sends_del = True

        # 历史上限：超过就丢最旧的块（避免内存爆炸）
        self._max_history = 5000

        # 渲染合批：短时间内多次 feed 只触发一次 _render
        self._dirty_timer = QTimer(self)
        self._dirty_timer.setInterval(30)  # 30ms 合批窗口（≈30fps）
        self._dirty_timer.setSingleShot(True)
        self._dirty_timer.timeout.connect(self._render_dirty)

        # 维护"滚出屏幕"的已固化历史行数；Screen 只保存当前屏，滚出的要自行 append
        self._scrolled_out: int = 0

        self.stats = TerminalStats()

    # ---------------------------------------------------------------- 外观
    def _apply_monospace_font(self) -> None:
        """挑一款 Windows 下好看的等宽字体。"""
        candidates = ["Cascadia Mono", "Consolas", "Courier New", "Monospace"]
        families = set(QFontDatabase.families())
        for name in candidates:
            if name in families:
                f = QFont(name, 10)
                f.setStyleHint(QFont.StyleHint.Monospace)
                self.setFont(f)
                return
        f = QFont()
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.setFont(f)

    def _apply_default_palette(self) -> None:
        self.setStyleSheet(
            "QPlainTextEdit#terminalView {"
            "  background: #FFFFFF;"
            "  color: #1C1C1E;"
            "  border: 1px solid #E5E5EA;"
            "  border-radius: 8px;"
            "  padding: 8px 10px;"
            "  selection-background-color: #B3D7FF;"
            "}"
        )

    def set_palette(self, name: str) -> None:
        """应用命名色彩方案（M4）。见 palettes.PALETTES。"""
        from .palettes import get_palette
        pal = get_palette(name)
        self._palette_name = name
        self._palette_ansi_override = pal.get("ansi")
        self._default_fg_override = pal.get("fg")
        bg = pal.get("bg") or "#FFFFFF"
        # 背景写进 stylesheet（QPlainTextEdit 不支持透明背景在选择色上正确渲染）
        self._default_bg_override = None  # SGR 默认背景保持 transparent 与屏一致
        self.setStyleSheet(
            f"QPlainTextEdit#terminalView {{"
            f"  background: {bg};"
            f"  color: {pal.get('fg', '#1C1C1E')};"
            f"  border: 1px solid {pal.get('border', '#E5E5EA')};"
            f"  border-radius: 8px;"
            f"  padding: 8px 10px;"
            f"  selection-background-color: {pal.get('selection', '#B3D7FF')};"
            f"}}"
        )
        # 触发全屏重绘（把已经渲染的行也按新色用重新 HTML 注入一次）
        for r in range(self._screen.lines):
            self._screen.dirty.add(r)
        self._schedule_render()

    # ---------------------------------------------------------------- 配置 API
    def set_recv_newline(self, mode: str | RecvNewline) -> None:
        self._recv_norm.set_mode(RecvNewline(mode) if isinstance(mode, str) else mode)

    def set_send_newline(self, mode: str | SendNewline) -> None:
        self._send_newline = SendNewline(mode) if isinstance(mode, str) else mode

    def set_keyboard_passthrough(self, enabled: bool) -> None:
        """开启后：按键立刻编码并通过 send_bytes 信号发出去。

        关闭时：仅消费复制/滚动，不往串口写一个字节，安全。
        """
        self._keyboard_passthrough = bool(enabled)
        # 直发时允许聚焦以接收按键；不直发时也允许聚焦以便 Ctrl+C 复制
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_key_encoding(self, encoding: str) -> None:
        self._key_encoding = encoding or "utf-8"

    def set_backspace_sends_del(self, enabled: bool) -> None:
        self._backspace_sends_del = bool(enabled)

    def set_screen_size(self, columns: int, rows: int) -> None:
        self._screen.resize(rows, columns)
        self._schedule_render()

    def clear_terminal(self) -> None:
        """清屏（等价于 \x1b[2J\x1b[H），同时清空历史。"""
        self.clear()
        self._screen.reset()
        self._scrolled_out = 0
        self._schedule_render()

    # ---------------------------------------------------------------- 核心喂数据
    def feed_bytes(self, data: bytes, encoding: str = "utf-8") -> None:
        """主喂入口：原始串口字节 → 归一化 → 解码 → pyte.feed。"""
        if not data:
            return
        normalized = self._recv_norm.feed(data)
        if not normalized:
            return
        try:
            text = normalized.decode(encoding, errors="replace")
        except LookupError:
            text = normalized.decode("utf-8", errors="replace")
        self.feed_text(text)

    def feed_text(self, text: str) -> None:
        """让调用方直接喂已解码的字符串（测试/粘贴用）。"""
        if not text:
            return
        # 喂之前先记录当前行数，喂之后通过对比光标移动判断是否滚过屏
        before_history = self._screen.history_length if hasattr(self._screen, "history_length") else 0
        self._stream.feed(text)
        self.stats.feeds += 1
        self._schedule_render()

    def flush_recv_buffer(self) -> None:
        """对应 v1.3.0 的 rx_flush_timer —— 强制吐出悬挂的 \r。"""
        leftover = self._recv_norm.flush()
        if leftover:
            self.feed_bytes(leftover)

    # ---------------------------------------------------------------- 渲染
    def _schedule_render(self) -> None:
        if not self._dirty_timer.isActive():
            self._dirty_timer.start()

    def _render_dirty(self) -> None:
        """pyte.screen.dirty 里的行号集合 → 增量重绘。

        策略：
            1. 第一次进入：把全屏渲染一次（dirty 里是 0..rows-1）
            2. 后续：只更新 dirty 行；不在 dirty 里的块不动
            3. QPlainTextEdit 的 block 与 screen 行数可能不等——
               因为滚屏时 Screen 丢掉第 0 行、我们 append 到文档末尾做"历史"
        """
        dirty = sorted(self._screen.dirty)
        if not dirty:
            return
        self._screen.dirty.clear()

        doc = self.document()
        existing_blocks = doc.blockCount()
        rows = self._screen.lines

        # 确保文档块数至少 == _scrolled_out + rows
        need_total = self._scrolled_out + rows
        while existing_blocks < need_total:
            cursor = QTextCursor(doc)
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertBlock()
            existing_blocks += 1

        # 自动滚动到底（用户若手动上滑则保持位置）
        at_bottom = self._is_at_bottom()

        # 关闭 Undo 历史 & 批量编辑优化
        cursor = self.textCursor()
        cursor.beginEditBlock()
        try:
            for row in dirty:
                if row < 0 or row >= rows:
                    continue
                block_index = self._scrolled_out + row
                if block_index >= doc.blockCount():
                    continue
                html_line = self._render_line(row)
                self._replace_block(block_index, html_line)
                self.stats.rendered_lines += 1
        finally:
            cursor.endEditBlock()

        # 历史截断
        self._truncate_history_if_needed()

        if at_bottom:
            self.moveCursor(QTextCursor.MoveOperation.End)
            self.ensureCursorVisible()

    def _render_line(self, row: int) -> str:
        """把 Screen 第 row 行渲染为带样式的 HTML。"""
        line = self._screen.buffer[row]
        cols = self._screen.columns

        parts: list[str] = []
        cur_style: tuple | None = None
        cur_text: list[str] = []

        for col in range(cols):
            ch = line[col]
            style = self._style_key(ch)
            if style != cur_style:
                if cur_text:
                    parts.append(self._wrap_span(cur_style, "".join(cur_text)))
                    cur_text = []
                cur_style = style
            cur_text.append(ch.data or " ")

        if cur_text:
            parts.append(self._wrap_span(cur_style, "".join(cur_text)))

        rendered = "".join(parts).rstrip()
        return rendered or "&nbsp;"

    @staticmethod
    def _style_key(ch) -> tuple:
        return (
            ch.fg or "default",
            ch.bg or "default",
            bool(ch.bold),
            bool(ch.italics),
            bool(ch.underscore),
            bool(ch.reverse),
        )

    def _wrap_span(self, style: tuple | None, text: str) -> str:
        if not style:
            return html.escape(text, quote=False)
        fg_name, bg_name, bold, italics, underscore, reverse = style
        default_fg = self._default_fg_override or _DEFAULT_FG
        default_bg = _DEFAULT_BG
        fg = self._resolve_color_with_palette(fg_name, default_fg)
        bg = self._resolve_color_with_palette(bg_name, default_bg)
        if reverse:
            fg, bg = bg if bg != _DEFAULT_BG else "#FFFFFF", fg
        css = [f"color:{fg}"]
        if bg and bg != "transparent":
            css.append(f"background:{bg}")
        if bold:
            css.append("font-weight:600")
        if italics:
            css.append("font-style:italic")
        if underscore:
            css.append("text-decoration:underline")
        safe = html.escape(text, quote=False).replace(" ", "&nbsp;")
        return f'<span style="{";".join(css)}">{safe}</span>'

    def _resolve_color_with_palette(self, name: str, fallback: str) -> str:
        """优先查调色板覆盖，未命中才走全局 _resolve_color。"""
        if self._palette_ansi_override and name in self._palette_ansi_override:
            return self._palette_ansi_override[name]
        return _resolve_color(name, fallback)

    def _replace_block(self, block_index: int, html_line: str) -> None:
        """把文档第 block_index 块的内容替换为 html_line。"""
        doc = self.document()
        block = doc.findBlockByNumber(block_index)
        if not block.isValid():
            return
        cursor = QTextCursor(block)
        cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        # BlockUnderCursor 在非首块会包含前置换行符；要排除之
        if block_index > 0:
            cursor.setPosition(block.position(), QTextCursor.MoveMode.MoveAnchor)
            cursor.setPosition(block.position() + block.length() - 1,
                               QTextCursor.MoveMode.KeepAnchor)
        cursor.removeSelectedText()
        cursor.insertHtml(html_line)

    def _truncate_history_if_needed(self) -> None:
        total = self.document().blockCount()
        if total <= self._max_history:
            return
        excess = total - self._max_history
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        for _ in range(excess):
            cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
            cursor.removeSelectedText()
            cursor.deleteChar()
        self._scrolled_out = max(0, self._scrolled_out - excess)

    def _is_at_bottom(self) -> bool:
        sb = self.verticalScrollBar()
        return sb.value() >= sb.maximum() - 2

    # ---------------------------------------------------------------- 键盘（M3）
    def keyPressEvent(self, event) -> None:
        """分两条路径：
            1) 直发模式关：保留 Ctrl+C 复制，其余交还父类（只读控件基本是 no-op）
            2) 直发模式开：通过 key_mapper 翻译为字节，经 send_bytes 信号发出
               注意：不在这里写回屏幕——回显由 EchoController 或设备自身决定
        """
        if not self._keyboard_passthrough:
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_C:
                self.copy()
                event.accept()
                return
            super().keyPressEvent(event)
            return

        from .key_mapper import encode_key
        payload = encode_key(
            event,
            send_newline=self._send_newline,
            encoding=self._key_encoding,
            backspace_sends_del=self._backspace_sends_del,
        )
        if payload:
            self.send_bytes.emit(payload)
            event.accept()
            return
        # 未识别的按键：允许父类处理（例如纯 Shift 不作为）
        super().keyPressEvent(event)
