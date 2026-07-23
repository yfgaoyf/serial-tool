"""主壳窗口：用 QTabWidget 管理多个 SerialToolWindow 会话。

教学要点：
    - 每个标签页 = 一个完整的 SerialToolWindow（embedded=True 模式）
    - 主壳负责"+"按钮、Ctrl+T/W/Tab 快捷键、关闭确认
    - 关闭最后一个标签 = 关闭整个应用
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QPoint
from PyQt6.QtGui import QAction, QKeySequence, QIcon
from PyQt6.QtWidgets import (
    QMainWindow, QTabWidget, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QLabel, QMessageBox, QInputDialog,
)

from .window import SerialToolWindow
from .flash_panel import FlashToolPanel
from .constants import APP_NAME, APP_VERSION
from .i18n import t


class MainShell(QMainWindow):
    """承载多个串口会话标签页的外壳窗口。"""

    def __init__(self, app_icon: QIcon | None = None):
        super().__init__()
        self._app_icon = app_icon
        self._drag_pos: QPoint | None = None

        self.setWindowTitle(t("shell.title", app=APP_NAME, ver=APP_VERSION))
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.resize(1000, 760)
        if app_icon is not None and not app_icon.isNull():
            self.setWindowIcon(app_icon)

        self._build_ui()
        self._register_shortcuts()
        # 启动时自动新建一个标签
        self.new_tab()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

        self._root_layout = QVBoxLayout(central)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)

        self._root_layout.addWidget(self._build_title_bar())

        # 菜单栏占位：每次切换 Tab 时，从该 Tab 的 SerialToolWindow 取一份新的菜单栏挂在这里
        self._menu_holder = QWidget()
        self._menu_holder.setObjectName("menuHolder")
        self._menu_layout = QVBoxLayout(self._menu_holder)
        self._menu_layout.setContentsMargins(0, 0, 0, 0)
        self._menu_layout.setSpacing(0)
        self._current_menu_bar: QWidget | None = None
        self._root_layout.addWidget(self._menu_holder)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("sessionTabs")
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self._on_tab_close_requested)
        self.tabs.tabBarDoubleClicked.connect(self._on_tab_double_clicked)
        self.tabs.currentChanged.connect(self._on_tab_changed)

        # 右上角"+"按钮：新建串口会话标签
        # 注："固件烧录"入口已迁移至每个串口 Tab 的"工具"菜单（Ctrl+Shift+F），
        #     不再在这里放 🔥 按钮，保持 corner 区域清爽
        corner = QWidget()
        cl = QHBoxLayout(corner)
        cl.setContentsMargins(2, 6, 8, 2)
        cl.setSpacing(4)
        self.btn_new_tab = QPushButton("＋")
        self.btn_new_tab.setObjectName("tabPlus")
        self.btn_new_tab.setFixedSize(26, 26)
        self.btn_new_tab.setToolTip(t("tip.new_tab"))
        self.btn_new_tab.clicked.connect(self.new_tab)
        cl.addWidget(self.btn_new_tab)
        self.tabs.setCornerWidget(corner, Qt.Corner.TopRightCorner)

        self._root_layout.addWidget(self.tabs, 1)

    def _build_title_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("titleBar")
        bar.setFixedHeight(36)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(0)

        # 应用图标 + 标题靠左，Windows 风格
        title = QLabel(t("shell.title_label", app=APP_NAME, ver=APP_VERSION))
        title.setObjectName("winTitleLabel")
        layout.addWidget(title)
        layout.addStretch(1)

        # —— Windows 风格控制按钮：最小化 ─ / 最大化 ▢ / 关闭 ✕ —— 靠右
        self.btn_min = QPushButton("\u2014")  # ─
        self.btn_min.setObjectName("winBtnMin")
        self.btn_max = QPushButton("\u25A1")  # ▢
        self.btn_max.setObjectName("winBtnMax")
        self.btn_close = QPushButton("\u2715")  # ✕
        self.btn_close.setObjectName("winBtnClose")
        for b in (self.btn_min, self.btn_max, self.btn_close):
            b.setFixedSize(46, 36)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max.clicked.connect(self._toggle_max_restore)
        self.btn_close.clicked.connect(self.close)
        layout.addWidget(self.btn_min)
        layout.addWidget(self.btn_max)
        layout.addWidget(self.btn_close)

        bar.mousePressEvent = self._title_mouse_press
        bar.mouseMoveEvent = self._title_mouse_move
        bar.mouseReleaseEvent = self._title_mouse_release
        bar.mouseDoubleClickEvent = lambda e: self._toggle_max_restore()
        return bar

    def _toggle_max_restore(self) -> None:
        """最大化 / 还原 切换。

        难点说明：
            - 自定义无边框窗口下，Qt 不会自动渲染 OS 默认按钮，必须手工切换状态
            - 用 Unicode 字符代替图标：▢ (U+25A1) 表示"待最大化"，🪟/还原符 ❐ (U+2750) 表示"已最大化"
        """
        if self.isMaximized():
            self.showNormal()
            self.btn_max.setText("\u25A1")
        else:
            self.showMaximized()
            self.btn_max.setText("\u2750")  # 还原图标

    def _title_mouse_press(self, event):
        """按下标题栏：记录鼠标相对窗口左上角的偏移量，供 move 时计算用。"""
        if event.button() == Qt.MouseButton.LeftButton:
            # globalPosition() 是屏幕坐标，frameGeometry().topLeft() 是窗口在屏幕上的位置
            # 二者相减 = 鼠标在窗口内的相对偏移；后续 move 时只要保持这个偏移即可
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def _title_mouse_move(self, event):
        """拖动标题栏时，让窗口跟随鼠标移动。"""
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            # 新位置 = 当前鼠标屏幕坐标 - 按下时记录的相对偏移，保持鼠标贴在标题栏同一像素上
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def _title_mouse_release(self, event):
        self._drag_pos = None

    # ---------------------------------------------------------------- 快捷键
    def _register_shortcuts(self) -> None:
        act_new = QAction(self); act_new.setShortcut("Ctrl+T")
        act_new.triggered.connect(self.new_tab)
        self.addAction(act_new)

        act_close = QAction(self); act_close.setShortcut("Ctrl+W")
        act_close.triggered.connect(self._close_current_tab)
        self.addAction(act_close)

        act_next = QAction(self); act_next.setShortcut("Ctrl+Tab")
        act_next.triggered.connect(self._next_tab)
        self.addAction(act_next)

        act_prev = QAction(self); act_prev.setShortcut("Ctrl+Shift+Tab")
        act_prev.triggered.connect(self._prev_tab)
        self.addAction(act_prev)

        act_rename = QAction(self); act_rename.setShortcut("F2")
        act_rename.triggered.connect(self._rename_current_tab)
        self.addAction(act_rename)

    # ---------------------------------------------------------------- 标签操作
    def new_tab(self) -> SerialToolWindow:
        """新建一个串口会话标签。新标签会继承当前标签的串口参数（端口号留空）。

        参数继承策略：
            - 端口号留空（避免两个标签同时打开同一物理端口）
            - 高级参数（数据位 / 校验 / 停止位 / 流控）和波特率沿用当前标签
            - 若无当前标签（首次启动），则使用 SerialToolWindow 默认值
        """
        session = SerialToolWindow(embedded=True)
        if self._app_icon is not None and not self._app_icon.isNull():
            session.setWindowIcon(self._app_icon)

        # 继承当前标签的串口参数（仅高级参数与波特率，端口号留空）
        cur = self._current_session()
        if cur is not None:
            try:
                # 注意：这些 _adv_xxx_idx 属性在 SerialToolWindow 内部维护，使用 try 防御
                # 万一字段名变更（重构）或 cur 已被销毁（RuntimeError）时不会影响新建流程
                session._adv_data_idx = cur._adv_data_idx
                session._adv_parity_idx = cur._adv_parity_idx
                session._adv_stop_idx = cur._adv_stop_idx
                session._adv_flow_idx = cur._adv_flow_idx
                # 沿用波特率（_reload_baud_combo 会把指定值置为当前选项，并保留自定义项）
                cur_baud = cur._current_baud()
                session._reload_baud_combo(cur_baud)
            except (AttributeError, RuntimeError):
                pass

        idx = self.tabs.addTab(session, self._next_tab_title())
        self._install_close_button(idx)
        self.tabs.setCurrentIndex(idx)
        return session

    def new_flash_tab(self) -> FlashToolPanel:
        """新建一个固件烧录标签页。

        设计要点：
            - 同类 Tab 最多一个即可（避免两个烧录面板同时调用 dldtool.exe 冲突）
            - 如果已存在，直接切换过去而不是再创建
            - 把 _release_port_for_flash 作为回调传入，烧录开始前自动
              断开所有占用该 COM 口的串口 Tab
        """
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, FlashToolPanel):
                self.tabs.setCurrentIndex(i)
                return w

        panel = FlashToolPanel(release_port_cb=self._release_port_for_flash)
        idx = self.tabs.addTab(panel, "🔥 " + t("flash.tab.title"))
        self._install_close_button(idx)
        self.tabs.setCurrentIndex(idx)
        return panel

    def _release_port_for_flash(self, com_port: str) -> None:
        """烧录前回调：断开所有占用 com_port 的串口 Tab。

        dldtool.exe 要独占 COM 口，若此时串口工具还连着同一端口，
        烧录会直接失败（PermissionError / Access Denied）。
        这里遍历全部 SerialToolWindow 类型的 Tab，把 ``ser.port`` 等于
        目标口的全部主动 disconnect。
        """
        if not com_port:
            return
        target = com_port.strip().upper()
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if not isinstance(w, SerialToolWindow):
                continue
            ser = getattr(w, "ser", None)
            if ser is None or not getattr(ser, "is_open", False):
                continue
            try:
                cur_port = str(ser.port).upper()
            except Exception:
                continue
            if cur_port == target:
                try:
                    w._toggle_connection()
                except Exception:
                    pass

    def _install_close_button(self, index: int) -> None:
        """给指定 Tab 在右侧装一个自定义"✕"关闭按钮。

        难点说明：
            - 直接靠 setTabsClosable(True) + QSS 在某些 Qt 风格下 × 渲染不稳定
            - 因此用 QTabBar.setTabButton 替换默认按钮，样式 100% 可控
            - 关键：标签可拖动 (setMovable=True)，传入的 index 会过期
              所以闭包里捕获的是 widget 引用，每次点击时调 indexOf 实时查 index
        """
        from PyQt6.QtWidgets import QTabBar
        btn = QPushButton("\u2715")
        btn.setObjectName("tabCloseBtn")
        btn.setFixedSize(18, 18)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setToolTip(t("tip.close_tab"))
        tab_widget = self.tabs.widget(index)

        def _do_close():
            # 拖动后 index 会变，必须用 indexOf 回查
            real_idx = self.tabs.indexOf(tab_widget)
            if real_idx >= 0:
                self._on_tab_close_requested(real_idx)

        btn.clicked.connect(_do_close)
        self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, btn)

    def _next_tab_title(self) -> str:
        n = self.tabs.count() + 1
        return t("shell.session_n", n=n)

    def _current_session(self) -> SerialToolWindow | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, SerialToolWindow) else None

    def _on_tab_changed(self, index: int) -> None:
        """切换 Tab：把当前 Tab 的菜单栏挂到 Shell 标题栏下方。

        难点说明：
            - 每个 SerialToolWindow 内部都有一份独立的 QMenuBar（含「文件/配置/视图/工具/帮助」）
            - 但同一时刻 Shell 顶部只能挂一个；切换标签时必须"摘下"旧的、"挂上"新的
            - setParent(None) 会把 widget 从原布局中拆下，但不销毁；下一次 addWidget 即可复用
            - 不能 deleteLater()，否则切回原标签时菜单就没了
            - 若切到非 SerialToolWindow 类型（如 FlashToolPanel），不能让菜单栏"消失"，
              否则用户会觉得烧录 Tab 把菜单栏"覆盖"了；此时退化为使用任一
              SerialToolWindow 的菜单栏撑住顶部布局，保证菜单常驻
        """
        if index < 0:
            return
        w = self.tabs.widget(index)
        # 决定"应当挂载"的菜单栏来源：
        #   - 若当前 Tab 是 SerialToolWindow，用它自己的
        #   - 若是 FlashToolPanel 等非串口 Tab，回退到第一个 SerialToolWindow 的菜单栏
        target_session: SerialToolWindow | None = None
        if isinstance(w, SerialToolWindow):
            target_session = w
        else:
            for i in range(self.tabs.count()):
                cand = self.tabs.widget(i)
                if isinstance(cand, SerialToolWindow):
                    target_session = cand
                    break
        target_menu = getattr(target_session, "_menu_bar", None) if target_session else None
        # 如果目标菜单栏与当前挂载的是同一个，无需重复挂载
        if target_menu is self._current_menu_bar and target_menu is not None:
            return
        # 先摘下旧菜单
        if self._current_menu_bar is not None:
            self._menu_layout.removeWidget(self._current_menu_bar)
            self._current_menu_bar.setParent(None)
            self._current_menu_bar = None
        # 挂上新菜单（若有）
        if target_menu is not None:
            target_menu.setParent(self._menu_holder)
            target_menu.setVisible(True)
            self._menu_layout.addWidget(target_menu)
            self._current_menu_bar = target_menu

    def _on_tab_close_requested(self, index: int) -> None:
        if self.tabs.count() <= 1:
            QMessageBox.information(
                self, t("shell.keep_one_title"), t("shell.keep_one_body")
            )
            return
        w = self.tabs.widget(index)
        if isinstance(w, SerialToolWindow) and w.ser is not None and w.ser.is_open:
            ret = QMessageBox.question(
                self, t("shell.confirm_close_title"),
                t("shell.confirm_close_body", name=self.tabs.tabText(index)),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
            try:
                w._toggle_connection()  # 主动断开
            except Exception:
                pass
        elif isinstance(w, FlashToolPanel) and getattr(w, "_worker", None) is not None:
            ret = QMessageBox.question(
                self, "关闭烧录标签",
                "当前正在烧录，确定要终止并关闭吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                return
            try:
                w._on_stop()
                if w._worker is not None:
                    w._worker.wait(3000)
            except Exception:
                pass
        self.tabs.removeTab(index)
        if isinstance(w, (SerialToolWindow, FlashToolPanel)):
            w.deleteLater()

    def _close_current_tab(self) -> None:
        idx = self.tabs.currentIndex()
        if idx >= 0:
            self._on_tab_close_requested(idx)

    def _next_tab(self) -> None:
        n = self.tabs.count()
        if n <= 1:
            return
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % n)

    def _prev_tab(self) -> None:
        n = self.tabs.count()
        if n <= 1:
            return
        self.tabs.setCurrentIndex((self.tabs.currentIndex() - 1) % n)

    def _on_tab_double_clicked(self, index: int) -> None:
        """双击标签 = 改名。"""
        if index < 0:
            return
        self._rename_tab(index)

    def _rename_current_tab(self) -> None:
        idx = self.tabs.currentIndex()
        if idx >= 0:
            self._rename_tab(idx)

    def _rename_tab(self, index: int) -> None:
        cur_text = self.tabs.tabText(index)
        text, ok = QInputDialog.getText(
            self, t("shell.rename_title"), t("shell.rename_label"), text=cur_text
        )
        if ok and text.strip():
            self.tabs.setTabText(index, text.strip())

    # ---------------------------------------------------------------- 关闭确认
    def closeEvent(self, event) -> None:
        # 检查是否有标签还在连接
        any_open = False
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, SerialToolWindow) and w.ser is not None and w.ser.is_open:
                any_open = True
                break
        if any_open:
            ret = QMessageBox.question(
                self, t("shell.confirm_quit_title"),
                t("shell.confirm_quit_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ret != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # 主动断开所有会话
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, SerialToolWindow) and w.ser is not None and w.ser.is_open:
                try:
                    w._toggle_connection()
                except Exception:
                    pass
        super().closeEvent(event)
