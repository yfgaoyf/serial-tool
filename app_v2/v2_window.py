"""v2 主窗口（骨架阶段）。

策略：最大化复用 v1.3.0
========================
SecureCRT 风格的核心视觉是"左侧会话树 + 右侧多标签终端"。
v1.3.0 的 MainShell 已经把"Windows 风格标题栏 + QTabWidget 多会话 + 菜单再宿主"
做得很成熟，v2 没必要重写。做法：

    继承 MainShell → V2MainShell
    在中央区域左侧塞一个 SessionManagerPanel（QSplitter 左右分栏）
    双击树节点 → 调父类 new_tab() → 再按 SessionConfig 写入当前 Tab 的 SerialToolWindow

M1 阶段不替换接收控件、不替换菜单，让用户先体验"左侧会话树 + 经典右侧"
的过渡形态。M2 再把右侧 SerialToolWindow 替换为 TerminalView。

教学要点：继承 vs 组合
----------------------
选继承是因为 MainShell 暴露的内部状态（_root_layout、tabs、_menu_holder）
我们需要直接重组。如果用组合，得在 MainShell 里开出一堆 hook 点，反而破坏
其封装性。这里继承更简单，且 app/ 目录完全不用改动。
"""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon, QAction, QKeySequence
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QMessageBox,
    QDialog, QDialogButtonBox, QComboBox, QLabel, QCheckBox, QFrame,
    QRadioButton, QButtonGroup, QPlainTextEdit,
)

from app.main_shell import MainShell
from app.window import SerialToolWindow
from app.constants import APP_NAME, APP_VERSION

from .session_manager import SessionManagerPanel
from .session_model import SessionConfig, SessionStore


class V2MainShell(MainShell):
    """v2 主壳：在 v1.3.0 MainShell 基础上嵌入左侧会话管理面板。

    与父类的关系：
        - 继承其标题栏、菜单再宿主、Tab + 号、Ctrl+T/W/Tab 快捷键、关闭确认
        - 重写 _build_ui：把 tabs 包在 QSplitter 右侧，左侧放 SessionManagerPanel
        - 新增：双击树节点 → new_tab + 按会话配置套用
    """

    def __init__(self, app_icon: QIcon | None = None):
        self._v2_session_store = SessionStore()
        self._v2_session_panel: SessionManagerPanel | None = None
        self._v2_session_dock = None
        self._v2_splitter = None
        super().__init__(app_icon=app_icon)
        self.setWindowTitle(f"{APP_NAME} · v{APP_VERSION} · v2 会话模式")
        self._install_terminal_preview_action()
        # M5：恢复上次退出时打开的 Tab 列表
        self._restore_workspace()
        # M5.1：恢复窗口状态（侧栏固定/宽度）
        self._restore_window_state()

    # ---------------------------------------------------------------- UI 重写
    def _build_ui(self) -> None:
        """重建 UI：
        标题栏（父类）
        ├─ 菜单占位（父类）
        └─ Splitter
             ├─ 左：会话管理面板
             └─ 右：Tab 区（父类原样）
        """
        # 先让父类搭好全部骨架（标题栏、menu_holder、tabs、corner +）
        super()._build_ui()

        # 从父类布局里把 self.tabs 摘下来（_root_layout 中原本 tabs 是占满下半区的）
        self._root_layout.removeWidget(self.tabs)

        # 构建会话面板（左）
        self._v2_session_panel = SessionManagerPanel(store=self._v2_session_store)
        self._v2_session_panel.setMinimumWidth(220)
        self._v2_session_panel.session_open_requested.connect(self._open_session_in_new_tab)

        # M5.1：会话面板外层包一个 AutoHide 容器（自带一条 36px 细条 + 切换逻辑）
        from .session_autohide import AutoHideSessionDock
        self._v2_session_dock = AutoHideSessionDock(self._v2_session_panel)

        # Splitter：左右分栏
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("v2Splitter")
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(3)
        splitter.addWidget(self._v2_session_dock)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([260, 900])
        self._v2_splitter = splitter
        # 让 AutoHideDock 展开/收起时告知 Splitter 去调整 size
        self._v2_session_dock.sizeHintChanged.connect(self._on_dock_size_hint_changed)

        self._root_layout.addWidget(splitter, 1)

    # ---------------------------------------------------------------- 会话打开
    def _open_session_in_new_tab(self, cfg: SessionConfig) -> None:
        """双击会话树条目 → 新建 Tab → 把会话参数套用到新 Tab。

        M1 阶段仅套用"串口高级参数 + 波特率 + 端口号"，因为这是最核心的价值：
        用户双击"STM32-F4"就能得到一个预选好 COM3 / 115200 / 8N1 的标签。

        终端选项（recv_newline / local_echo / input_mode）在 M2 引入终端控件后生效。
        """
        # M5：同一 session 若已打开，直接切到对应 Tab
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if getattr(w, "_v2_session_cfg", None) is not None \
                    and w._v2_session_cfg.id == cfg.id:
                self.tabs.setCurrentIndex(i)
                return

        session = self.new_tab()
        if session is None:
            return

        # M5：把 cfg 反挂到 session 上，供切换条/关闭收集使用
        session._v2_session_cfg = cfg

        try:
            self._apply_session_config(session, cfg)
        except (AttributeError, RuntimeError) as exc:
            QMessageBox.warning(
                self, "会话套用失败",
                f"会话「{cfg.name}」的配置未能完全套用到新标签：\n{exc}",
            )

        # M3：为这个 Tab 叠加终端视图 / 键盘直发 / DCD-DSR-CTS-RI LED
        try:
            self._install_terminal_overlay(session, cfg)
        except (AttributeError, RuntimeError) as exc:
            QMessageBox.warning(
                self, "终端视图挂载失败",
                f"会话「{cfg.name}」的终端视图未能启用：\n{exc}",
            )

        # 更新 Tab 标题为会话名
        idx = self.tabs.indexOf(session)
        if idx >= 0:
            self.tabs.setTabText(idx, cfg.name)

    @staticmethod
    def _apply_session_config(session: SerialToolWindow, cfg: SessionConfig) -> None:
        """把 SessionConfig 套用到 SerialToolWindow 实例。

        依赖 SerialToolWindow 的内部属性名约定（v1.3.0）：
            - _adv_data_idx / _adv_parity_idx / _adv_stop_idx / _adv_flow_idx
            - _reload_baud_combo(value)  —— 加载波特率并选中指定值
            - cbo_port.findText / setCurrentIndex —— 端口号下拉

        教学要点：为什么用 try / 静态方法？
            - try 包在调用处：让一处异常不会吞掉整批操作
            - 静态方法：会话套用逻辑与窗口实例无关，方便后续单测
        """
        from app.constants import DATA_BITS, PARITIES, STOP_BITS, FLOW_CONTROLS

        p = cfg.serial

        # 数据位
        if str(p.bytesize) in DATA_BITS:
            session._adv_data_idx = DATA_BITS.index(str(p.bytesize))
        # 校验位
        parity_codes = [code for _, code in PARITIES]
        if p.parity in parity_codes:
            session._adv_parity_idx = parity_codes.index(p.parity)
        # 停止位
        stop_values = [val for _, val in STOP_BITS]
        if p.stopbits in stop_values:
            session._adv_stop_idx = stop_values.index(p.stopbits)
        # 流控
        flow_map = {
            (False, False, False): 0,  # 无
            (True, False, False): 1,   # RTS/CTS
            (False, True, False): 2,   # XON/XOFF
            (False, False, True): 3,   # DSR/DTR
        }
        session._adv_flow_idx = flow_map.get((p.rtscts, p.xonxoff, p.dsrdtr), 0)

        # 波特率
        session._reload_baud_combo(str(p.baudrate))

        # 端口号（v1.3.0 中实际属性名是 cb_port）
        if p.port and hasattr(session, "cb_port"):
            i = session.cb_port.findText(p.port, Qt.MatchFlag.MatchStartsWith)
            if i < 0:
                # 不在当前枚举里，也加进去，以便用户一看就知道期望端口
                session.cb_port.addItem(p.port)
                i = session.cb_port.count() - 1
            session.cb_port.setCurrentIndex(i)

    # ---------------------------------------------------------------- 终端预览（M2 验收入口）
    def _install_terminal_preview_action(self) -> None:
        """注册 Ctrl+Shift+P 打开「终端预览」对话框，直观验证 pyte 渲染是否正常。"""
        act = QAction("终端预览（M2 验收）", self)
        act.setShortcut(QKeySequence("Ctrl+Shift+P"))
        act.triggered.connect(self._open_terminal_preview)
        self.addAction(act)

    def _open_terminal_preview(self) -> None:
        """打开一个内嵌 TerminalView 的对话框，并喂几段典型 ANSI 文本。"""
        # 延迟导入：避免 v1.3.0 模式下被强拉 pyte 依赖
        from .terminal_view import TerminalView
        from .line_ending import RecvNewline

        dlg = QDialog(self)
        dlg.setWindowTitle("M2 终端预览 · pyte 渲染验证")
        dlg.resize(900, 540)

        v = QVBoxLayout(dlg)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(8)

        # 顶部：换行模式切换
        bar = QHBoxLayout()
        bar.addWidget(QLabel("入站换行："))
        cbo = QComboBox()
        cbo.addItems(["auto", "cr", "lf", "crlf"])
        bar.addWidget(cbo)
        bar.addStretch(1)
        v.addLayout(bar)

        term = TerminalView()
        v.addWidget(term, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        v.addWidget(btns)

        cbo.currentTextChanged.connect(lambda t: term.set_recv_newline(RecvNewline(t)))

        # 喂一段典型 ANSI：16 色 / 粗体 / 下划线 / 清屏 / 光标回到首列
        sample = (
            "\x1b[1;36m=== Serial Tool v2 · 终端内核自检 ===\x1b[0m\r\n"
            "\x1b[31m[ERROR]\x1b[0m   init failed at 0x0040\r\n"
            "\x1b[33m[WARN ]\x1b[0m   sensor drift 0.3%\r\n"
            "\x1b[32m[OK   ]\x1b[0m   calibration done\r\n"
            "\x1b[34;1mBOLD BLUE\x1b[0m normal "
            "\x1b[4munderline\x1b[0m "
            "\x1b[7mreverse\x1b[0m\r\n"
            "foreground: "
            "\x1b[30mK\x1b[31mR\x1b[32mG\x1b[33mY\x1b[34mB\x1b[35mM\x1b[36mC\x1b[37mW\x1b[0m\r\n"
            "bright:     "
            "\x1b[90mK\x1b[91mR\x1b[92mG\x1b[93mY\x1b[94mB\x1b[95mM\x1b[96mC\x1b[97mW\x1b[0m\r\n"
            "\r\n"
            "--- test CR overwrite ---\r\n"
            "Loading......\rDone       \r\n"
            "\r\n"
            "按 Ctrl+Shift+P 可再次呼出本对话框。"
        )
        term.feed_bytes(sample.encode("utf-8"))

        dlg.exec()

    # ---------------------------------------------------------------- M3：终端视图并联
    def _install_terminal_overlay(self, session: SerialToolWindow, cfg: SessionConfig) -> None:
        """把 TerminalView 叠加到给定会话的接收区，并接线数据流 / LED。

        策略（关键取舍）
        ----------------
        不**替换** session.txt_recv，只在它的父 layout 中"并联"一个 TerminalView：
            - 保留 v1.3.0 的 HEX / 时间戳 / 过滤 / 查找等所有附加功能（它们都基于 txt_recv）
            - 顶部加一个切换条：用户一键在"经典视图"与"终端视图"间切换
            - 两个视图同时接收数据，切换只是显示/隐藏，无数据丢失
            - 键盘直发只在终端视图可见时生效（通过 set_keyboard_passthrough 控制）

        DCD/DSR/CTS/RI LED 追加到 session 的状态栏尾部。
        """
        from .terminal_view import TerminalView
        from .modem_signals import ModemSignalsPanel
        from .echo_controller import EchoController
        from .line_ending import RecvNewline, SendNewline
        from .session_logger import SessionLogger
        from .auto_reconnect import attach_auto_reconnect

        recv_widget: QPlainTextEdit = getattr(session, "txt_recv", None)
        if recv_widget is None:
            raise AttributeError("SerialToolWindow 缺少 txt_recv 属性，无法并联终端视图")

        parent_layout = recv_widget.parentWidget().layout()
        if parent_layout is None:
            raise RuntimeError("txt_recv 所在 widget 没有 layout，无法插入终端视图")

        recv_idx = parent_layout.indexOf(recv_widget)
        if recv_idx < 0:
            raise RuntimeError("txt_recv 未挂在父 layout 中，索引 -1")

        # 1) 构建终端视图（默认隐藏）
        term = TerminalView()
        term.setVisible(False)
        term.set_recv_newline(RecvNewline(cfg.terminal.recv_newline))
        term.set_send_newline(SendNewline(cfg.terminal.send_newline))
        term.set_key_encoding(cfg.terminal.encoding or "utf-8")
        # M4：应用会话色彩方案
        try:
            term.set_palette(cfg.terminal.palette or "default")
        except Exception:
            pass

        # M4：会话日志
        logger = SessionLogger(session_name=cfg.name or "session")
        try:
            logger.set_format(cfg.terminal.log_format or "off")
        except Exception:
            pass
        session._v2_logger = logger

        # M4：自动重连（默认不启用，由切换条勾选触发）
        reconnector = attach_auto_reconnect(session)

        # 2) 构建切换条
        switch_bar = self._build_view_switch_bar(session, term, cfg)

        # 3) 插入到 txt_recv 上方
        parent_layout.insertWidget(recv_idx, switch_bar)
        parent_layout.insertWidget(recv_idx + 1, term, 1)

        # 4) 并联数据流：reader 发来的 bytes 同时喂给 TerminalView + Logger
        #    v1.3.0 的 _on_data_received 仍被原信号触发，不受影响
        if hasattr(session, "reader") and session.reader is not None:
            session.reader.data_received.connect(term.feed_bytes)
            session.reader.data_received.connect(logger.write)
        # reader 在连接时才创建，所以包一层：监听 _connect 完成后的再绑定
        self._wire_reader_on_connect(session, term)

        # 5) 本地回显：EchoController 把外发字节回写给终端视图
        echo = EchoController(sink=term.feed_bytes, enabled=cfg.terminal.local_echo)
        session._v2_echo = echo  # 挂一下，供切换回显开关时访问

        # 6) 终端直发 → 写串口 + 本地回显 + 记录日志（发送方向也可记）
        def _on_term_send(data: bytes) -> None:
            ser = getattr(session, "ser", None)
            if ser is None or not getattr(ser, "is_open", False):
                return
            try:
                ser.write(data)
                session._tx_bytes = getattr(session, "_tx_bytes", 0) + len(data)
                if hasattr(session, "_update_counter"):
                    session._update_counter()
            except Exception:
                return
            echo.echo(data)

        term.send_bytes.connect(_on_term_send)

        # 7) DCD/DSR/CTS/RI LED：追加到状态栏
        leds = ModemSignalsPanel()
        leds.bind_serial(lambda s=session: getattr(s, "ser", None))
        sb = session.statusBar()
        if sb is not None:
            sb.addPermanentWidget(leds)
            leds.start()

        # M4：把重连状态文本流到状态栏
        if sb is not None:
            def _on_recon_status(msg: str) -> None:
                try:
                    sb.showMessage(msg, 4000)
                except Exception:
                    pass
            reconnector.status_changed.connect(_on_recon_status)

        # 把组件挂到 session 上，便于 GC 跟随 Tab 生命周期
        session._v2_terminal = term
        session._v2_switch_bar = switch_bar
        session._v2_leds = leds
        session._v2_reconnector = reconnector

    def _build_view_switch_bar(
        self,
        session: SerialToolWindow,
        term,  # TerminalView；延迟导入所以不写类型
        cfg: SessionConfig,
    ) -> QFrame:
        """顶部切换条：经典视图 / 终端视图 · 键盘直发 · 本地回显 · 换行模式。"""
        from .line_ending import RecvNewline

        bar = QFrame()
        bar.setObjectName("v2ViewSwitchBar")
        bar.setFrameShape(QFrame.Shape.NoFrame)
        bar.setStyleSheet(
            "#v2ViewSwitchBar{"
            "  background:#F2F2F7; border-radius:8px; padding:4px 8px;"
            "}"
            "QLabel{color:#3A3A3C; font-size:12px;}"
            "QRadioButton, QCheckBox{color:#3A3A3C; font-size:12px;}"
        )
        h = QHBoxLayout(bar)
        h.setContentsMargins(8, 4, 8, 4)
        h.setSpacing(10)

        # 视图切换单选
        rb_classic = QRadioButton("经典视图")
        rb_term = QRadioButton("终端视图")
        rb_classic.setChecked(True)
        grp = QButtonGroup(bar)
        grp.addButton(rb_classic, 0)
        grp.addButton(rb_term, 1)
        h.addWidget(rb_classic)
        h.addWidget(rb_term)

        sep1 = QLabel("|"); sep1.setStyleSheet("color:#D1D1D6;")
        h.addWidget(sep1)

        # 键盘直发（只在终端视图下有意义）
        cb_keys = QCheckBox("键盘直发")
        cb_keys.setChecked(cfg.terminal.input_mode == "terminal")
        h.addWidget(cb_keys)

        # 本地回显
        cb_echo = QCheckBox("本地回显")
        cb_echo.setChecked(cfg.terminal.local_echo)
        h.addWidget(cb_echo)

        sep2 = QLabel("|"); sep2.setStyleSheet("color:#D1D1D6;")
        h.addWidget(sep2)

        # 入站换行
        h.addWidget(QLabel("换行:"))
        cbo_nl = QComboBox()
        cbo_nl.addItems(["auto", "cr", "lf", "crlf"])
        idx = cbo_nl.findText(cfg.terminal.recv_newline)
        if idx >= 0:
            cbo_nl.setCurrentIndex(idx)
        cbo_nl.setFixedWidth(72)
        h.addWidget(cbo_nl)

        sep3 = QLabel("|"); sep3.setStyleSheet("color:#D1D1D6;")
        h.addWidget(sep3)

        # M4：色彩方案
        from .palettes import palette_names, palette_label
        h.addWidget(QLabel("方案:"))
        cbo_pal = QComboBox()
        for key in palette_names():
            cbo_pal.addItem(palette_label(key), userData=key)
        cur_key = cfg.terminal.palette or "default"
        for _i in range(cbo_pal.count()):
            if cbo_pal.itemData(_i) == cur_key:
                cbo_pal.setCurrentIndex(_i)
                break
        cbo_pal.setFixedWidth(120)
        h.addWidget(cbo_pal)

        # M4：日志
        h.addWidget(QLabel("日志:"))
        cbo_log = QComboBox()
        cbo_log.addItems(["off", "txt", "bin", "html", "all"])
        log_idx = cbo_log.findText(cfg.terminal.log_format or "off")
        if log_idx >= 0:
            cbo_log.setCurrentIndex(log_idx)
        cbo_log.setFixedWidth(72)
        h.addWidget(cbo_log)

        # M4：自动重连
        cb_auto = QCheckBox("自动重连")
        cb_auto.setChecked(False)
        h.addWidget(cb_auto)

        h.addStretch(1)

        # 信号连接
        recv_widget = session.txt_recv

        # M5：任意配置变更后，把 cfg 回写到会话库
        def _persist_cfg() -> None:
            panel = self._v2_session_panel
            if panel is not None:
                try:
                    panel.update_session(cfg)
                except Exception:
                    pass

        def _on_view_changed(is_terminal: bool) -> None:
            recv_widget.setVisible(not is_terminal)
            term.setVisible(is_terminal)
            # 只有终端视图可见且用户勾了直发时才真正透传
            term.set_keyboard_passthrough(is_terminal and cb_keys.isChecked())
            if is_terminal:
                term.setFocus()
            cfg.terminal.input_mode = "terminal" if is_terminal else "classic"
            _persist_cfg()

        rb_classic.toggled.connect(lambda on: on and _on_view_changed(False))
        rb_term.toggled.connect(lambda on: on and _on_view_changed(True))

        def _on_keys_toggled(on: bool) -> None:
            term.set_keyboard_passthrough(on and rb_term.isChecked())
            cfg.terminal.input_mode = "terminal" if on else "classic"
            _persist_cfg()

        cb_keys.toggled.connect(_on_keys_toggled)

        def _on_echo_toggled(on: bool) -> None:
            e = getattr(session, "_v2_echo", None)
            if e is not None:
                e.set_enabled(on)
            cfg.terminal.local_echo = on
            _persist_cfg()

        cb_echo.toggled.connect(_on_echo_toggled)

        def _on_nl_changed(t: str) -> None:
            term.set_recv_newline(RecvNewline(t))
            cfg.terminal.recv_newline = t
            _persist_cfg()

        cbo_nl.currentTextChanged.connect(_on_nl_changed)

        # M4 信号
        def _on_pal_changed(_i: int) -> None:
            key = cbo_pal.currentData() or "default"
            term.set_palette(key)
            cfg.terminal.palette = key
            _persist_cfg()

        cbo_pal.currentIndexChanged.connect(_on_pal_changed)

        def _on_log_changed(fmt: str) -> None:
            logger = getattr(session, "_v2_logger", None)
            if logger is not None:
                logger.set_format(fmt)
            cfg.terminal.log_format = fmt
            _persist_cfg()

        cbo_log.currentTextChanged.connect(_on_log_changed)

        def _on_auto_toggled(on: bool) -> None:
            rec = getattr(session, "_v2_reconnector", None)
            if rec is not None:
                rec.set_enabled(on)

        cb_auto.toggled.connect(_on_auto_toggled)

        return bar

    @staticmethod
    def _wire_reader_on_connect(session: SerialToolWindow, term) -> None:
        """监听 session._connect 完成时机，把新创建的 reader 再次接线到 term + logger。

        v1.3.0 的做法：每次 _connect 都 new 一个 SerialReadWorker 并 .start()；
        _disconnect 时 reader.stop() + 置 None。
        所以 term / logger / reconnector 必须"每次连接都重新 connect 信号"。

        方法：monkey-patch session._connect —— 轻量但有效。
        同时包装 _disconnect，标记"用户主动断开"，避免触发自动重连。
        """
        if getattr(session, "_v2_reader_wired", False):
            return
        original_connect = session._connect
        original_disconnect = session._disconnect

        def patched_connect(*args, **kwargs):
            result = original_connect(*args, **kwargs)
            try:
                reader = getattr(session, "reader", None)
                if reader is not None:
                    reader.data_received.connect(term.feed_bytes)
                    logger = getattr(session, "_v2_logger", None)
                    if logger is not None:
                        reader.data_received.connect(logger.write)
                    reconnector = getattr(session, "_v2_reconnector", None)
                    if reconnector is not None:
                        reconnector.rewire_on_reconnect()
            except Exception:
                pass
            return result

        def patched_disconnect(*args, **kwargs):
            reconnector = getattr(session, "_v2_reconnector", None)
            if reconnector is not None:
                reconnector.mark_user_disconnect()
            return original_disconnect(*args, **kwargs)

        session._connect = patched_connect
        session._disconnect = patched_disconnect
        session._v2_reader_wired = True

    # ---------------------------------------------------------------- M5：工作区持久化
    def _restore_workspace(self) -> None:
        """按上次退出时的 open_sessions.json 重开 Tab。

        策略：
        - MainShell.__init__ 已经新建了 1 个空 Tab；若能成功恢复至少一个历史 Tab，
          就把这个空 Tab 关掉（它没有 _v2_session_cfg）。
        - 恢复过程中某条 id 已在会话库里删除，则静默跳过。
        """
        ids = self._v2_session_store.load_open_ids()
        if not ids:
            return
        panel = self._v2_session_panel
        if panel is None:
            return
        id_map = {s.id: s for s in panel.sessions()}

        opened_any = False
        for sid in ids:
            cfg = id_map.get(sid)
            if cfg is None:
                continue
            try:
                self._open_session_in_new_tab(cfg)
                opened_any = True
            except Exception:
                continue

        if opened_any:
            # 移除 MainShell.__init__ 里自带的那个空 Tab（它没绑 cfg）
            for i in range(self.tabs.count() - 1, -1, -1):
                w = self.tabs.widget(i)
                if getattr(w, "_v2_session_cfg", None) is None \
                        and self.tabs.count() > 1:
                    self.tabs.removeTab(i)
                    try:
                        w.deleteLater()
                    except Exception:
                        pass

    def _collect_open_session_ids(self) -> list[str]:
        """按 Tab 从左到右顺序，收集所有有 cfg 的 Tab 的 session id。"""
        ids: list[str] = []
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            cfg = getattr(w, "_v2_session_cfg", None)
            if cfg is not None:
                ids.append(cfg.id)
        return ids

    def closeEvent(self, event) -> None:
        """关闭前先保存工作区，再走父类的断连确认。"""
        try:
            ids = self._collect_open_session_ids()
            self._v2_session_store.save_open_ids(ids)
        except Exception:
            pass
        try:
            self._save_window_state()
        except Exception:
            pass
        super().closeEvent(event)

    # ---------------------------------------------------------------- M5.1：自动隐藏
    def _on_dock_size_hint_changed(self) -> None:
        """Dock 展开/收起后重新分配 Splitter 左右尺寸。"""
        if self._v2_splitter is None or self._v2_session_dock is None:
            return
        sizes = self._v2_splitter.sizes()
        if len(sizes) != 2:
            return
        left_target = self._v2_session_dock.current_effective_width()
        total = sum(sizes)
        right_target = max(200, total - left_target)
        self._v2_splitter.setSizes([left_target, right_target])

    def _restore_window_state(self) -> None:
        if self._v2_session_dock is None or self._v2_splitter is None:
            return
        try:
            st = self._v2_session_store.load_window_state()
        except Exception:
            return
        if not st:
            return

        pinned = st.get("dock_pinned")
        if isinstance(pinned, bool):
            self._v2_session_dock.set_pinned(pinned)

        ew = st.get("dock_expanded_width")
        if isinstance(ew, int):
            self._v2_session_dock.set_expanded_width(ew)

        # 最后触发一次尺寸分配
        self._on_dock_size_hint_changed()

    def _save_window_state(self) -> None:
        if self._v2_session_dock is None:
            return
        state = {
            "dock_pinned": bool(self._v2_session_dock.pinned),
            "dock_expanded_width": int(self._v2_session_dock.expanded_width),
        }
        self._v2_session_store.save_window_state(state)
