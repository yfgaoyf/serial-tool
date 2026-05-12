"""M5.1 自动隐藏容器：把 SessionManagerPanel 包成 "细条 + 展开" 的 Dock。

设计：
- 非浮层方案：Dock 直接作为 QSplitter 的左格子，通过改变自身 sizeHint
  + 发信号让外层 Splitter 重新 setSizes 来实现"变细/变宽"。
- 两种模式：
    * pinned = True  → 始终展开，expanded_width（如 260px）
    * pinned = False → 自动隐藏：鼠标离开 -> collapsed_width（36px），
                        鼠标进入 36px 细条 -> 展开回 expanded_width
- 状态（pinned、expanded_width）由外层 V2MainShell 持久化到 window_state.json。

教学要点：
1. **为什么用 sizeHint 而不是改 minimumWidth？**
   QSplitter.setSizes 的参考基线就是 widget 的 sizeHint；我们让 sizeHint
   随状态切换，再主动调用 splitter.setSizes 才能稳定地把格子变细或展开。
2. **为什么用 eventFilter 监听 enter/leave？**
   QWidget 的 enterEvent/leaveEvent 只对当前控件生效；用户的鼠标可能停在
   子控件（树、按钮）上，我们要用 eventFilter 把整个子树的 Enter/Leave
   合并成"dock 是否被 hover"的判定。
3. **延迟收起**：离开 leave 立刻 collapse 会很烦（比如用户只是滑过），
   用 QTimer.singleShot(400ms) 延迟收回；期间若又 Enter，取消 timer。
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QEvent, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QStackedLayout,
    QSizePolicy,
)


class AutoHideSessionDock(QWidget):
    """包装 SessionManagerPanel，提供自动隐藏/固定两种模式。"""

    COLLAPSED_WIDTH = 36
    DEFAULT_EXPANDED_WIDTH = 260
    HIDE_DELAY_MS = 400

    sizeHintChanged = pyqtSignal()          # 需要外层 Splitter 重新 setSizes
    pinnedChanged = pyqtSignal(bool)        # 固定状态变化
    expandedWidthChanged = pyqtSignal(int)  # 用户拖动 splitter 改宽度后持久化

    def __init__(self, panel: QWidget, parent: QWidget | None = None):
        super().__init__(parent)
        self._panel = panel
        self._pinned = True                              # 默认固定（M5.1 引入前的行为）
        self._expanded_width = self.DEFAULT_EXPANDED_WIDTH
        self._is_expanded = True                        # 当前视觉状态
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(self.HIDE_DELAY_MS)
        self._hide_timer.timeout.connect(self._do_collapse)

        self._build_ui()
        self._install_hover_tracking()
        self._apply_visual_state()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        self.setObjectName("autoHideDock")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        # 📌 按钮：挂载到 panel 顶部 header 右端（如果 panel 暴露了 btn_delete 可以拼接）
        self._btn_pin = QToolButton(self)
        self._btn_pin.setCheckable(True)
        self._btn_pin.setChecked(True)
        self._btn_pin.setAutoRaise(True)
        self._btn_pin.setText("📌")
        self._btn_pin.setFixedSize(24, 24)
        self._btn_pin.setToolTip("固定侧栏；再次点击启用自动隐藏")
        self._btn_pin.toggled.connect(self._on_pin_toggled)
        # 把按钮注入到 panel 的 header 里
        self._try_inject_pin_button()

        # 折叠态的竖条
        rail = QWidget(self)
        rail.setObjectName("autoHideRail")
        rail.setFixedWidth(self.COLLAPSED_WIDTH)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(2, 6, 2, 6)
        rail_layout.setSpacing(8)

        self._btn_rail_open = QToolButton(rail)
        self._btn_rail_open.setText("▶")
        self._btn_rail_open.setAutoRaise(True)
        self._btn_rail_open.setToolTip("展开会话侧栏")
        self._btn_rail_open.clicked.connect(self._peek_expand)
        rail_layout.addWidget(self._btn_rail_open, 0, Qt.AlignmentFlag.AlignHCenter)

        rail_title = QLabel("会\n话", rail)
        rail_title.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        rail_title.setStyleSheet("color:#636366;font-weight:600;")
        rail_layout.addWidget(rail_title, 1, Qt.AlignmentFlag.AlignHCenter)

        self._rail = rail

        # 展开态的容器：就是原始 panel，无二层标题
        expanded = QWidget(self)
        expanded_layout = QVBoxLayout(expanded)
        expanded_layout.setContentsMargins(0, 0, 0, 0)
        expanded_layout.setSpacing(0)
        expanded_layout.addWidget(self._panel, 1)
        self._expanded_container = expanded

        # 用 QStackedLayout 切换 rail / expanded
        self._stack = QStackedLayout(self)
        self._stack.setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(expanded)  # index 0
        self._stack.addWidget(rail)      # index 1

        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def _try_inject_pin_button(self) -> None:
        """把 📌 按钮塞进 SessionManagerPanel 顶部 header 的 btn_new 旁边。

        SessionManagerPanel._build_ui 里有 btn_new / btn_delete 在一个 QHBoxLayout 里。
        我们不改 panel，直接找到其父 layout 把 📌 插到开头（删除键左侧）。
        """
        btn_new = getattr(self._panel, "btn_new", None)
        if btn_new is None:
            return
        parent_layout = btn_new.parentWidget().layout() if btn_new.parentWidget() else None
        # 更稳妥：从 btn_new 的所在布局项找
        try:
            layout = None
            # btn_new 直接放在 panel 的 header QHBoxLayout 里；
            # 我们通过 btn_new.parent() 追到 panel，再 findChildren 取 QHBoxLayout 显然复杂。
            # 最简单：遍历 panel 的 layouts 找到第一个包含 btn_new 的。
            def _find_layout_containing(widget):
                from PyQt6.QtWidgets import QLayout
                root = self._panel.layout()
                stack = [root]
                while stack:
                    lay = stack.pop()
                    if lay is None:
                        continue
                    for i in range(lay.count()):
                        item = lay.itemAt(i)
                        w = item.widget()
                        if w is widget:
                            return lay
                        child = item.layout()
                        if child is not None:
                            stack.append(child)
                return None
            layout = _find_layout_containing(btn_new)
            if layout is not None:
                # 插到 stretch 和 btn_new 之间：先找到 btn_new 的 index
                idx = 0
                for i in range(layout.count()):
                    if layout.itemAt(i).widget() is btn_new:
                        idx = i
                        break
                layout.insertWidget(idx, self._btn_pin)
        except Exception:
            pass

    # ---------------------------------------------------------------- hover 追踪
    def _install_hover_tracking(self) -> None:
        """递归给 dock 下所有控件装事件过滤器，统一判定 hover。"""
        self.installEventFilter(self)
        # 具体子控件的 Enter/Leave 也会向上冒泡到我们这里么？——否，
        # 所以需要对关键子控件单独安装过滤器
        for w in (self._rail, self._btn_rail_open, self._expanded_container, self._panel):
            w.installEventFilter(self)

    def eventFilter(self, obj, event):
        t = event.type()
        if t == QEvent.Type.Enter:
            self._on_hover_enter()
        elif t == QEvent.Type.Leave:
            # 只有真正从整个 dock 的矩形离开才算 leave
            if not self._cursor_is_inside():
                self._on_hover_leave()
        return super().eventFilter(obj, event)

    # ---------------------------------------------------------------- 状态切换
    def _on_pin_toggled(self, on: bool) -> None:
        self._pinned = on
        self._btn_pin.setText("📌" if on else "📍")
        self._btn_pin.setToolTip(
            "固定侧栏；再次点击启用自动隐藏" if on else "自动隐藏中；点击固定"
        )
        if on:
            self._hide_timer.stop()
            self._is_expanded = True
        else:
            # 切到自动隐藏：只要鼠标不在 dock 里就立刻收起
            if not self._cursor_is_inside():
                self._is_expanded = False
        self._apply_visual_state()
        self.pinnedChanged.emit(on)

    def _cursor_is_inside(self) -> bool:
        """鼠标是否在 dock 的矩形内。offscreen/minimal 平台下 QCursor.pos() 不可靠，
        这时按"不在里面"处理，让 set_pinned(False) 总能切到收起态（更符合用户预期）。
        """
        from PyQt6.QtGui import QCursor, QGuiApplication
        try:
            plat = QGuiApplication.platformName()
            if plat in ("offscreen", "minimal"):
                return False
            pos_in_self = self.mapFromGlobal(QCursor.pos())
            return self.rect().contains(pos_in_self)
        except Exception:
            return False

    def _on_hover_enter(self) -> None:
        if self._pinned:
            return
        self._hide_timer.stop()
        if not self._is_expanded:
            self._peek_expand()

    def _on_hover_leave(self) -> None:
        if self._pinned:
            return
        self._hide_timer.start()

    def _peek_expand(self) -> None:
        self._is_expanded = True
        self._apply_visual_state()

    def _do_collapse(self) -> None:
        if self._pinned:
            return
        # 再次确认鼠标确实不在 dock 内（防止抖动）
        from PyQt6.QtGui import QCursor
        pos_in_self = self.mapFromGlobal(QCursor.pos())
        if self.rect().contains(pos_in_self):
            return
        self._is_expanded = False
        self._apply_visual_state()

    def _apply_visual_state(self) -> None:
        if self._is_expanded:
            self._stack.setCurrentIndex(0)
            self.setMinimumWidth(self._expanded_width)
            self.setMaximumWidth(self._expanded_width)
        else:
            self._stack.setCurrentIndex(1)
            self.setMinimumWidth(self.COLLAPSED_WIDTH)
            self.setMaximumWidth(self.COLLAPSED_WIDTH)
        self.sizeHintChanged.emit()

    # ---------------------------------------------------------------- 对外 API
    @property
    def pinned(self) -> bool:
        return self._pinned

    def set_pinned(self, on: bool) -> None:
        if on == self._pinned:
            return
        # 通过 button 的 toggled 信号走 _on_pin_toggled
        self._btn_pin.setChecked(on)

    @property
    def expanded_width(self) -> int:
        return self._expanded_width

    def set_expanded_width(self, w: int) -> None:
        w = max(220, int(w))
        if w == self._expanded_width:
            return
        self._expanded_width = w
        if self._is_expanded:
            self.setMinimumWidth(w)
            self.setMaximumWidth(w)
            self.sizeHintChanged.emit()
        self.expandedWidthChanged.emit(w)

    @property
    def is_expanded(self) -> bool:
        return self._is_expanded

    def current_effective_width(self) -> int:
        return self._expanded_width if self._is_expanded else self.COLLAPSED_WIDTH
