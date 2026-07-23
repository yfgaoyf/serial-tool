"""主窗口模块。

把 SerialToolWindow 类、全局窗口集合 _OPEN_WINDOWS 集中在这里，
main.py 只负责拉起 QApplication、注册图标和样式。

依赖方向：window.py -> utils.py / constants.py / serial_worker.py
"""
from __future__ import annotations

import sys
import os
import json
import time
from datetime import datetime
from pathlib import Path

import serial
import serial.tools.list_ports
from PyQt6.QtCore import Qt, QTimer, QPoint, QSettings
from PyQt6.QtGui import QFont, QTextCursor, QIcon, QAction, QColor, QTextCharFormat, QTextBlockFormat
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton,
    QComboBox, QLineEdit, QPlainTextEdit, QCheckBox, QSpinBox,
    QHBoxLayout, QVBoxLayout, QGridLayout, QFileDialog, QMessageBox,
    QSizePolicy, QGraphicsDropShadowEffect, QListWidget, QListWidgetItem,
    QDialog, QDialogButtonBox, QMenuBar, QMenu, QInputDialog, QFormLayout,
    QScrollArea, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QColorDialog,
)

from serial_worker import SerialReadWorker
from .constants import (
    DEFAULT_BAUD_RATES, DATA_BITS, PARITIES, STOP_BITS, FLOW_CONTROLS,
    TS_FORMATS, DEFAULT_QUICK_GROUP, RX_PAUSE_BUFFER_MAX,
    DEFAULT_RX_MAX_LINES, RX_MAX_LINES_KEY,
    LIVE_LOG_LAST_DIR_KEY,
    APP_NAME, APP_VERSION, APP_AUTHOR, APP_FEATURES, APP_CHANGELOG,
)
from .utils import make_card
from . import i18n
from .i18n import t


_OPEN_WINDOWS: "set[SerialToolWindow]" = set()


class SerialToolWindow(QMainWindow):
    def __init__(self, embedded: bool = False):
        """
        embedded=False：作为独立顶层窗口（自带自定义标题栏与无边框）。
        embedded=True ：作为标签页内嵌 widget（不画标题栏、保留普通边框）。
        """
        super().__init__()
        self._embedded = embedded
        self.ser: serial.Serial | None = None
        self.reader: SerialReadWorker | None = None
        self.send_timer = QTimer(self)
        self.send_timer.timeout.connect(self._timed_send)

        # 行缓冲超时刷新定时器：解决无换行符设备数据不显示的问题
        self.rx_flush_timer = QTimer(self)
        self.rx_flush_timer.setInterval(800)
        self.rx_flush_timer.timeout.connect(self._flush_rx_buffer)
        self.rx_flush_timer.start()

        self._rx_bytes = 0
        self._tx_bytes = 0
        self._rx_line_buffer = bytearray()
        self._drag_pos: QPoint | None = None

        self.settings = QSettings("SerialTool", "SerialTool")
        self.custom_bauds: list[str] = self._load_custom_bauds()
        self.quick_cmds: list[dict] = self._load_quick_cmds()

        # 高级参数：通过「配置 → 串口高级参数」弹窗修改
        self._adv_data_idx = 3      # "8"
        self._adv_parity_idx = 0    # N
        self._adv_stop_idx = 0      # 1
        self._adv_flow_idx = 0      # 无

        # 显示与发送选项：通过「配置 → 显示与发送选项」弹窗修改
        self._show_options = {
            "hex_recv": False,
            "timestamp": True,
            "autoscroll": True,
            "hex_send": False,
            "newline": True,
            "ts_format_idx": 2,
            "timer_enabled": False,
            "timer_interval": 1000,
        }

        # 发送区可见性：默认关闭，需要时再打开（持久化）
        self._show_send_panel = self.settings.value("show_send_panel", False, type=bool)

        # 当前选中的快捷命令分组（持久化）
        self._current_quick_group: str = self.settings.value(
            "current_quick_group", DEFAULT_QUICK_GROUP, type=str
        ) or DEFAULT_QUICK_GROUP

        # 接收暂停状态：True 时来自串口的数据缓冲到 _rx_paused_buffer，不写入 UI
        self._rx_paused: bool = False
        self._rx_paused_buffer: bytearray = bytearray()
        # 暂停期间累计字节数（用于状态条提示）
        self._rx_paused_bytes: int = 0

        # 实时日志：用户勾选「实时写入日志」后打开文件句柄
        #   设计决定：暂停接收时仍然写盘（用户反馈"数据不丢失"）
        #   写入策略：每包 flush，牺牲少量性能换掉电不丢
        self._live_log_fp = None  # type: ignore[assignment]
        self._live_log_path: Path | None = None
        self._live_log_bytes: int = 0

        # 日志过滤状态：开启后接收区下方实时显示符合条件的行
        self._filter_enabled: bool = False
        self._filter_pos: int = 0  # 主接收区已过滤到的字符偏移
        self._filter_pending: str = ""  # 上一段还没遇到换行的残留
        self._filter_tentative: str = ""  # 已写到过滤区但还未"换行确认"的最后一行

        # 日志标记：预设持久化，历史随会话
        self.marker_presets: list[dict] = self._load_marker_presets()
        self.marker_history: list[dict] = []  # [{name, color, ts, block_num}]

        self.setWindowTitle("Serial Tool")
        if not self._embedded:
            self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.resize(900, 720)

        self._build_ui()
        self._refresh_ports()

    # ---------------------------------------------------------------- 设置持久化
    def _load_custom_bauds(self) -> list[str]:
        raw = self.settings.value("custom_bauds", "", type=str)
        if not raw:
            return []
        return [s for s in raw.split(",") if s.strip().isdigit()]

    def _save_custom_bauds(self) -> None:
        self.settings.setValue("custom_bauds", ",".join(self.custom_bauds))

    # ---------------------------------------------------------------- 日志标记持久化
    def _load_marker_presets(self) -> list[dict]:
        """从 QSettings 读取标记预设（JSON 序列化）。
        教学要点：
            - 首次启动时提供一组常用预设（问题开始/结束、异常、重要）
            - 老数据缺字段时做默认值兜底，避免 KeyError
        """
        import json
        raw = self.settings.value("markers_presets", "", type=str)
        if not raw:
            return [
                {"name": "问题开始", "color": "#FFC107"},
                {"name": "问题结束", "color": "#4CAF50"},
                {"name": "异常",     "color": "#F44336"},
                {"name": "重要",     "color": "#2196F3"},
            ]
        try:
            data = json.loads(raw)
            out: list[dict] = []
            for it in data:
                name = (it.get("name") or "").strip()
                color = (it.get("color") or "#FFEB3B").strip()
                if name:
                    out.append({"name": name, "color": color})
            return out or [{"name": "问题开始", "color": "#FFC107"}]
        except (json.JSONDecodeError, TypeError, AttributeError):
            return [{"name": "问题开始", "color": "#FFC107"}]

    def _save_marker_presets(self) -> None:
        import json
        try:
            self.settings.setValue(
                "markers_presets", json.dumps(self.marker_presets, ensure_ascii=False)
            )
        except (TypeError, ValueError):
            pass

    # ---------------------------------------------------------------- 快捷命令持久化
    def _load_quick_cmds(self) -> list[dict]:
        """从 QSettings 读取快捷命令列表（JSON 序列化）。
        教学要点：
            - 老数据没有 group 字段，自动补默认分组名
            - 这种向后兼容写法是 settings 演进的常用套路
        """
        raw = self.settings.value("quick_commands", "", type=str)
        if not raw:
            return []
        try:
            data = json.loads(raw)
            if not isinstance(data, list):
                return []
            cleaned = []
            for it in data:
                if not isinstance(it, dict):
                    continue
                cleaned.append({
                    "name": str(it.get("name", "")).strip() or "未命名",
                    "cmd": str(it.get("cmd", "")),
                    "hex": bool(it.get("hex", False)),
                    "newline": bool(it.get("newline", True)),
                    "group": str(it.get("group", "")).strip() or DEFAULT_QUICK_GROUP,
                })
            return cleaned
        except (json.JSONDecodeError, TypeError):
            return []

    def _save_quick_cmds(self) -> None:
        """把快捷命令列表写回 QSettings（不可写入容错）"""
        try:
            self.settings.setValue("quick_commands", json.dumps(self.quick_cmds, ensure_ascii=False))
        except (TypeError, ValueError):
            pass

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        if not self._embedded:
            root.addWidget(self._build_title_bar())
            root.addWidget(self._build_menu_bar())
        else:
            # 嵌入模式：构建菜单栏但不挂入主布局，外壳会取走 self._menu_bar 挂到全局标题栏下方
            self._menu_bar = self._build_menu_bar()
            self._menu_bar.setParent(None)
        root.addWidget(self._build_connection_bar())

        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(16, 12, 16, 16)
        body_layout.setSpacing(14)

        body_layout.addWidget(self._build_right_panel(), 1)

        root.addWidget(body, 1)
        root.addWidget(self._build_quick_bar())
        root.addWidget(self._build_status_bar())

    def _build_menu_bar(self) -> QWidget:
        """顶部菜单栏：把高级配置收纳到子菜单，左侧只保留高频项"""
        bar = QMenuBar()
        bar.setObjectName("appMenuBar")

        # —— 文件菜单 ——
        m_file = bar.addMenu(t("menu.file"))
        act_new_win = QAction(t("menu.file.new_window"), self)
        act_new_win.setShortcut("Ctrl+N")
        if self._embedded:
            act_new_win.setText(t("menu.file.new_tab"))
            act_new_win.setShortcut("Ctrl+T")
            act_new_win.triggered.connect(self._request_new_tab)
        else:
            act_new_win.triggered.connect(self._open_new_window)
        m_file.addAction(act_new_win)
        m_file.addSeparator()
        act_close = QAction(t("menu.file.close_window"), self)
        act_close.setShortcut("Ctrl+W")
        if self._embedded:
            act_close.setText(t("menu.file.close_tab"))
            act_close.triggered.connect(self._request_close_tab)
        else:
            act_close.triggered.connect(self.close)
        m_file.addAction(act_close)

        # —— 配置菜单 ——
        m_cfg = bar.addMenu(t("menu.config"))
        act_serial = QAction(t("menu.config.serial_advanced"), self)
        act_serial.setShortcut("Ctrl+,")
        act_serial.triggered.connect(self._open_serial_advanced_dialog)
        m_cfg.addAction(act_serial)

        act_baud = QAction(t("menu.config.custom_baud"), self)
        act_baud.setShortcut("Ctrl+B")
        act_baud.triggered.connect(self._open_baud_manage_dialog)
        m_cfg.addAction(act_baud)

        act_quick = QAction(t("menu.config.quick_cmd"), self)
        act_quick.setShortcut("Ctrl+M")
        act_quick.triggered.connect(self._open_quick_cmd_manage_dialog)
        m_cfg.addAction(act_quick)

        m_cfg.addSeparator()

        act_display = QAction(t("menu.config.display_send"), self)
        act_display.setShortcut("Ctrl+D")
        act_display.triggered.connect(self._open_display_options_dialog)
        m_cfg.addAction(act_display)

        act_ts = QAction(t("menu.config.timestamp"), self)
        act_ts.setShortcut("Ctrl+Shift+T")
        act_ts.triggered.connect(self._open_timestamp_dialog)
        m_cfg.addAction(act_ts)

        act_rx_max = QAction(t("menu.config.rx_max"), self)
        act_rx_max.setShortcut("Ctrl+Shift+B")
        act_rx_max.triggered.connect(self._open_rx_max_lines_dialog)
        m_cfg.addAction(act_rx_max)

        m_cfg.addSeparator()

        # 实时日志开关：勾选后弹选择框让用户选文件，随后每包数据立刻 flush 到该文件
        self.act_live_log = QAction(t("menu.config.live_log"), self)
        self.act_live_log.setCheckable(True)
        self.act_live_log.setChecked(False)
        self.act_live_log.setShortcut("Ctrl+Shift+L")
        self.act_live_log.triggered.connect(self._toggle_live_log)
        m_cfg.addAction(self.act_live_log)

        # —— 视图菜单 ——
        m_view = bar.addMenu(t("menu.view"))
        self.act_toggle_send = QAction(t("menu.view.send_panel"), self)
        self.act_toggle_send.setCheckable(True)
        self.act_toggle_send.setChecked(self._show_send_panel)
        self.act_toggle_send.setShortcut("Ctrl+E")
        self.act_toggle_send.triggered.connect(self._toggle_send_panel)
        m_view.addAction(self.act_toggle_send)

        self.act_toggle_filter = QAction(t("menu.view.filter_panel"), self)
        self.act_toggle_filter.setCheckable(True)
        self.act_toggle_filter.setShortcut("Ctrl+L")
        self.act_toggle_filter.triggered.connect(
            lambda checked: self.btn_filter.setChecked(checked)
        )
        m_view.addAction(self.act_toggle_filter)

        # —— 工具菜单 ——
        m_tool = bar.addMenu(t("menu.tool"))
        act_conn = QAction(t("menu.tool.connect_toggle"), self)
        act_conn.setShortcut("Ctrl+K")
        act_conn.triggered.connect(self._toggle_connection)
        m_tool.addAction(act_conn)

        act_send_now = QAction(t("menu.tool.send_now"), self)
        act_send_now.setShortcut("Ctrl+Return")
        act_send_now.triggered.connect(self._send_now)
        m_tool.addAction(act_send_now)

        m_tool.addSeparator()

        act_clear = QAction(t("menu.tool.clear_recv"), self)
        act_clear.setShortcut("Ctrl+R")
        act_clear.triggered.connect(self._clear_recv)
        m_tool.addAction(act_clear)
        act_save = QAction(t("menu.tool.save_log"), self)
        act_save.setShortcut("Ctrl+S")
        act_save.triggered.connect(self._save_log)
        m_tool.addAction(act_save)
        act_refresh = QAction(t("menu.tool.refresh_ports"), self)
        act_refresh.setShortcut("F5")
        act_refresh.triggered.connect(self._refresh_ports)
        m_tool.addAction(act_refresh)

        # —— 固件烧录入口：通过 MainShell 打开/切换到烧录 Tab —— 
        # 说明：SerialToolWindow 可能独立运行（非嵌入 Shell 模式），
        #       此时 _open_flash_tab 会弹提示而不崩；所以菜单项永远可见。
        m_tool.addSeparator()
        m_flash = m_tool.addMenu(t("menu.tool.flash_group"))
        act_flash = QAction(t("menu.tool.flash"), self)
        act_flash.setShortcut("Ctrl+Shift+F")
        act_flash.triggered.connect(self._open_flash_tab)
        m_flash.addAction(act_flash)
        m_flash.addSeparator()
        # 4 个独立配置入口，和 FlashToolPanel.open_xxx_dialog 一一对应
        act_cfg_targets = QAction(t("menu.tool.flash_cfg_targets"), self)
        act_cfg_targets.triggered.connect(
            lambda: self._open_flash_config_dialog("open_targets_dialog"))
        m_flash.addAction(act_cfg_targets)

        act_cfg_addrs = QAction(t("menu.tool.flash_cfg_addresses"), self)
        act_cfg_addrs.triggered.connect(
            lambda: self._open_flash_config_dialog("open_addresses_dialog"))
        m_flash.addAction(act_cfg_addrs)

        act_cfg_options = QAction(t("menu.tool.flash_cfg_options"), self)
        act_cfg_options.triggered.connect(
            lambda: self._open_flash_config_dialog("open_options_dialog"))
        m_flash.addAction(act_cfg_options)

        act_cfg_factory = QAction(t("menu.tool.flash_cfg_factory"), self)
        act_cfg_factory.triggered.connect(
            lambda: self._open_flash_config_dialog("open_factory_dialog"))
        m_flash.addAction(act_cfg_factory)

        # —— 帮助菜单 ——
        m_help = bar.addMenu(t("menu.help"))
        act_shortcut = QAction(t("menu.help.shortcuts"), self)
        act_shortcut.setShortcut("F1")
        act_shortcut.triggered.connect(self._show_shortcut_dialog)
        m_help.addAction(act_shortcut)
        m_help.addSeparator()
        act_about = QAction(t("menu.help.about"), self)
        act_about.triggered.connect(self._show_about)
        m_help.addAction(act_about)

        # —— 语言菜单（独立顶级，按用户要求）——
        m_lang = bar.addMenu(t("menu.language"))
        self._lang_actions = {}
        cur_lang = i18n.get_language()
        for code, label_key in (("zh", "menu.lang.zh"), ("en", "menu.lang.en")):
            a = QAction(t(label_key), self)
            a.setCheckable(True)
            a.setChecked(code == cur_lang)
            # lambda 延迟绑定坑：用默认参数 c=code 把当时的值固化
            a.triggered.connect(lambda _checked, c=code: self._switch_language(c))
            m_lang.addAction(a)
            self._lang_actions[code] = a

        return bar

    def _build_title_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("titleBar")
        bar.setFixedHeight(36)

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 0, 0, 0)
        layout.setSpacing(0)

        title = QLabel(t("win.title_base"))
        title.setObjectName("winTitleLabel")
        self._title_label = title
        layout.addWidget(title)
        layout.addStretch(1)

        # —— Windows 风格控制按钮：最小化 / 最大化 / 关闭 ——
        btn_min = QPushButton("\u2014"); btn_min.setObjectName("winBtnMin")
        btn_max = QPushButton("\u25A1"); btn_max.setObjectName("winBtnMax")
        btn_close = QPushButton("\u2715"); btn_close.setObjectName("winBtnClose")
        for b in (btn_min, btn_max, btn_close):
            b.setFixedSize(46, 36)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_close.clicked.connect(self.close)
        btn_min.clicked.connect(self.showMinimized)
        btn_max.clicked.connect(
            lambda: self.showNormal() if self.isMaximized() else self.showMaximized()
        )
        layout.addWidget(btn_min)
        layout.addWidget(btn_max)
        layout.addWidget(btn_close)

        bar.mousePressEvent = self._title_mouse_press
        bar.mouseMoveEvent = self._title_mouse_move
        bar.mouseReleaseEvent = self._title_mouse_release
        return bar

    def _title_mouse_press(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def _title_mouse_move(self, event):
        if self._drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def _title_mouse_release(self, event):
        self._drag_pos = None

    # ---------------------------------------------------------------- 顶部连接工具条
    def _build_connection_bar(self) -> QWidget:
        """位于菜单栏下方、主体上方：串口下拉 + 波特率下拉 + 刷新 + 打开/关闭。
        教学要点：
            - QComboBox 比 QListWidget 更紧凑，适合放在工具条
            - 自定义波特率项末尾加 ★ 标识，与下拉项的 userData 绑定整数文本
        """
        bar = QWidget()
        bar.setObjectName("connBar")
        bar.setFixedHeight(48)
        h = QHBoxLayout(bar)
        h.setContentsMargins(16, 6, 16, 6)
        h.setSpacing(8)

        lbl_p = QLabel(t("label.port"))
        lbl_p.setObjectName("muted")
        h.addWidget(lbl_p)

        self.cb_port = QComboBox()
        self.cb_port.setMinimumWidth(220)
        self.cb_port.setFixedHeight(28)
        h.addWidget(self.cb_port)

        self.btn_refresh = QPushButton(t("btn.refresh"))
        self.btn_refresh.setFixedHeight(28)
        self.btn_refresh.setMinimumWidth(72)
        self.btn_refresh.clicked.connect(self._refresh_ports)
        h.addWidget(self.btn_refresh)

        h.addSpacing(8)
        lbl_b = QLabel(t("label.baud"))
        lbl_b.setObjectName("muted")
        h.addWidget(lbl_b)

        self.cmb_baud = QComboBox()
        self.cmb_baud.setMinimumWidth(130)
        self.cmb_baud.setFixedHeight(28)
        self._reload_baud_combo()
        h.addWidget(self.cmb_baud)

        self.btn_add_baud = QPushButton("＋")
        self.btn_add_baud.setObjectName("linkBtn")
        self.btn_add_baud.setFixedSize(28, 28)
        self.btn_add_baud.setToolTip(t("tip.add_custom_baud"))
        self.btn_add_baud.clicked.connect(self._add_custom_baud_inline)
        h.addWidget(self.btn_add_baud)

        h.addStretch(1)

        self.btn_connect = QPushButton(t("btn.open_serial"))
        self.btn_connect.setObjectName("primary")
        self.btn_connect.setFixedHeight(28)
        self.btn_connect.setMinimumWidth(120)
        self.btn_connect.clicked.connect(self._toggle_connection)
        h.addWidget(self.btn_connect)

        return bar

    # ---------------------------------------------------------------- 波特率下拉
    def _reload_baud_combo(self, select_value: str = "115200") -> None:
        """重新填充波特率 QComboBox。"""
        self.cmb_baud.blockSignals(True)
        self.cmb_baud.clear()
        seen = set()
        all_bauds = list(DEFAULT_BAUD_RATES) + [b for b in self.custom_bauds if b not in DEFAULT_BAUD_RATES]
        target_idx = -1
        for i, b in enumerate([x for x in all_bauds if not (x in seen or seen.add(x))]):
            text = f"{b} bps  ★" if b in self.custom_bauds else f"{b} bps"
            self.cmb_baud.addItem(text, userData=b)
            if b == str(select_value):
                target_idx = i
        if target_idx < 0 and self.cmb_baud.count() > 0:
            target_idx = 0
        if target_idx >= 0:
            self.cmb_baud.setCurrentIndex(target_idx)
        self.cmb_baud.blockSignals(False)

    def _add_custom_baud_inline(self) -> None:
        text, ok = QInputDialog.getText(
            self, t("dlg.add_baud.title"),
            t("dlg.add_baud.label"),
        )
        if not ok:
            return
        text = text.strip()
        if not text.isdigit() or int(text) <= 0:
            QMessageBox.warning(self, t("dlg.add_baud.invalid_title"), t("dlg.add_baud.invalid_body"))
            return
        if text in self.custom_bauds or text in DEFAULT_BAUD_RATES:
            QMessageBox.information(self, t("common.info"), t("dlg.add_baud.dup_body", n=text))
            self._reload_baud_combo(text)
            return
        self.custom_bauds.append(text)
        self._save_custom_bauds()
        self._reload_baud_combo(text)

    def _current_baud(self) -> str:
        b = self.cmb_baud.currentData()
        return b if b else "115200"

    # ---------------------------------------------------------------- 配置对话框
    def _open_serial_advanced_dialog(self) -> None:
        """串口高级参数：数据位 / 校验位 / 停止位 / 流控"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.serial_adv.title"))
        dlg.setMinimumWidth(320)
        form = QFormLayout(dlg)
        form.setSpacing(10)

        cb_data = QComboBox(); cb_data.addItems(DATA_BITS)
        cb_data.setCurrentIndex(self._adv_data_idx)
        form.addRow(t("dlg.serial_adv.data_bits"), cb_data)

        cb_parity = QComboBox()
        for label_key, _ in PARITIES:
            cb_parity.addItem(t(label_key))
        cb_parity.setCurrentIndex(self._adv_parity_idx)
        form.addRow(t("dlg.serial_adv.parity"), cb_parity)

        cb_stop = QComboBox()
        for label, _ in STOP_BITS:
            cb_stop.addItem(label)
        cb_stop.setCurrentIndex(self._adv_stop_idx)
        form.addRow(t("dlg.serial_adv.stop_bits"), cb_stop)

        cb_flow = QComboBox()
        for label_key, _ in FLOW_CONTROLS:
            cb_flow.addItem(t(label_key))
        cb_flow.setCurrentIndex(self._adv_flow_idx)
        form.addRow(t("dlg.serial_adv.flow"), cb_flow)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._adv_data_idx = cb_data.currentIndex()
            self._adv_parity_idx = cb_parity.currentIndex()
            self._adv_stop_idx = cb_stop.currentIndex()
            self._adv_flow_idx = cb_flow.currentIndex()

    def _open_baud_manage_dialog(self) -> None:
        """自定义波特率管理：增删自定义波特率"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.baud_mgr.title"))
        dlg.setMinimumSize(320, 360)
        v = QVBoxLayout(dlg)

        v.addWidget(QLabel(t("dlg.baud_mgr.intro")))
        lst = QListWidget()
        for b in self.custom_bauds:
            lst.addItem(b)
        v.addWidget(lst, 1)

        h = QHBoxLayout()
        btn_add = QPushButton(t("btn.add"))
        btn_del = QPushButton(t("btn.del_selected"))
        btn_clear = QPushButton(t("btn.del_all"))
        h.addWidget(btn_add); h.addWidget(btn_del); h.addWidget(btn_clear)
        v.addLayout(h)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        v.addWidget(btns)

        def do_add():
            text, ok = QInputDialog.getText(dlg, t("dlg.add_baud.title"), t("dlg.add_baud.label"))
            if not ok:
                return
            text = text.strip()
            if not text.isdigit() or int(text) <= 0:
                QMessageBox.warning(dlg, t("dlg.add_baud.invalid_title"), t("dlg.add_baud.invalid_body"))
                return
            if text in self.custom_bauds or text in DEFAULT_BAUD_RATES:
                QMessageBox.information(dlg, t("common.info"), t("dlg.add_baud.dup_body", n=text))
                return
            self.custom_bauds.append(text)
            lst.addItem(text)

        def do_del():
            for it in lst.selectedItems():
                v_text = it.text()
                if v_text in self.custom_bauds:
                    self.custom_bauds.remove(v_text)
                lst.takeItem(lst.row(it))

        def do_clear():
            if QMessageBox.question(dlg, t("common.confirm"), t("dlg.baud_mgr.confirm_clear")) == QMessageBox.StandardButton.Yes:
                self.custom_bauds.clear()
                lst.clear()

        btn_add.clicked.connect(do_add)
        btn_del.clicked.connect(do_del)
        btn_clear.clicked.connect(do_clear)

        dlg.exec()
        self._save_custom_bauds()
        self._reload_baud_combo(self._current_baud())

    def _open_display_options_dialog(self) -> None:
        """显示与发送选项"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.display.title"))
        dlg.setMinimumWidth(340)
        v = QVBoxLayout(dlg)
        v.setSpacing(8)

        chk_hex_recv = QCheckBox(t("dlg.display.hex_recv")); chk_hex_recv.setChecked(self._show_options["hex_recv"])
        chk_ts = QCheckBox(t("dlg.display.timestamp")); chk_ts.setChecked(self._show_options["timestamp"])
        chk_auto = QCheckBox(t("dlg.display.autoscroll")); chk_auto.setChecked(self._show_options["autoscroll"])
        chk_hex_send = QCheckBox(t("dlg.display.hex_send")); chk_hex_send.setChecked(self._show_options["hex_send"])
        chk_nl = QCheckBox(t("dlg.display.newline")); chk_nl.setChecked(self._show_options["newline"])
        for w in (chk_hex_recv, chk_ts, chk_auto, chk_hex_send, chk_nl):
            v.addWidget(w)

        v.addSpacing(6)
        h_timer = QHBoxLayout()
        chk_timer = QCheckBox(t("dlg.display.timer")); chk_timer.setChecked(self._show_options["timer_enabled"])
        sp = QSpinBox(); sp.setRange(10, 600000); sp.setSuffix(" ms")
        sp.setValue(self._show_options["timer_interval"])
        h_timer.addWidget(chk_timer); h_timer.addWidget(sp, 1)
        v.addLayout(h_timer)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        v.addWidget(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._show_options["hex_recv"] = chk_hex_recv.isChecked()
            self._show_options["timestamp"] = chk_ts.isChecked()
            self._show_options["autoscroll"] = chk_auto.isChecked()
            self._show_options["hex_send"] = chk_hex_send.isChecked()
            self._show_options["newline"] = chk_nl.isChecked()
            self._show_options["timer_interval"] = sp.value()
            self._toggle_timed_send(chk_timer.isChecked())

    def _open_timestamp_dialog(self) -> None:
        """时间戳格式选择"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.ts.title"))
        dlg.setMinimumWidth(360)
        v = QVBoxLayout(dlg)
        v.addWidget(QLabel(t("dlg.ts.intro")))
        lst = QListWidget()
        for label_key, fmt in TS_FORMATS:
            sample = self._sample_ts(fmt)
            item = QListWidgetItem(t("dlg.ts.row", label=t(label_key), sample=sample))
            lst.addItem(item)
        lst.setCurrentRow(self._show_options["ts_format_idx"])
        v.addWidget(lst, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        v.addWidget(btns)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._show_options["ts_format_idx"] = lst.currentRow()

    def _sample_ts(self, fmt: str) -> str:
        now = datetime.now()
        if fmt == "UNIX_MS":
            return str(int(now.timestamp() * 1000))
        s = now.strftime(fmt)
        if "%f" in fmt:
            s = s[:-3]
        return s

    # ---------------- 语言切换 ----------------
    def _switch_language(self, code: str) -> None:
        """切换 UI 语言。
        策略（已与用户约定）：写 QSettings + 弹"重启后生效"提示，不做热切换。
        这样可避免对每一个 setText/setWindowTitle 做 retranslateUi 改造，
        也保证所有动态生成的提示框都使用新语言。
        """
        if code not in i18n.SUPPORTED_LANGUAGES:
            return
        # 同步勾选状态（互斥）
        for c, act in self._lang_actions.items():
            act.setChecked(c == code)
        # 已经是当前语言：仅刷新勾选，不弹窗
        if code == i18n.get_language():
            return
        i18n.set_language(code)
        # 友好提示：用新语言显示重启提示
        name_map = {"zh": "中文", "en": "English"}
        QMessageBox.information(
            self,
            t("msg.lang.restart_title"),
            t("msg.lang.restart_body", name=name_map.get(code, code)),
        )

    # ---------------- 接收区缓存上限 ----------------
    def _load_rx_max_lines(self) -> int:
        """从 QSettings 读取接收区行数上限。
        教学要点：
            - QSettings.value 读回来是 str，必须显式转 int 并做容错
            - 0 表示无限制（Qt 的 setMaximumBlockCount 约定）
            - 非法 / 负数 / 非整数一律 fallback 到默认值
        """
        raw = self.settings.value(RX_MAX_LINES_KEY, DEFAULT_RX_MAX_LINES)
        try:
            n = int(raw)
            if n < 0:
                return DEFAULT_RX_MAX_LINES
            return n
        except (TypeError, ValueError):
            return DEFAULT_RX_MAX_LINES

    def _open_rx_max_lines_dialog(self) -> None:
        """弹窗让用户设定接收区可保留的最大行数。
        超过上限时 QPlainTextEdit 自动按 FIFO 丢最旧行；0 = 不限制。
        """
        cur = self._load_rx_max_lines()
        cur_text = str(cur) if cur > 0 else t("dlg.rx_max.unlimited")
        n, ok = QInputDialog.getInt(
            self,
            t("dlg.rx_max.title"),
            t("dlg.rx_max.label", cur=cur_text),
            value=cur,
            min=0,
            max=10_000_000,
            step=10_000,
        )
        if not ok:
            return
        self.settings.setValue(RX_MAX_LINES_KEY, n)
        self.txt_recv.setMaximumBlockCount(n)

    # ---------------- 实时日志 ----------------
    def _toggle_live_log(self, checked: bool) -> None:
        """菜单「实时写入日志」勾选回调。
        勾选：弹 QFileDialog 让用户选文件，随后打开文件句柄，每包数据 flush
        取消：关闭文件句柄

        设计要点：
            - 用户取消选择文件 → 菜单项自动回退到未勾选状态
            - 打开失败（权限/磁盘）→ 弹错误并回退勾选
            - 文件打开后把已在接收区累积的历史文本也写进去（保持连贯）
                否则用户中途打开会发现日志少了前半段，体验差
        """
        if checked:
            self._start_live_log()
        else:
            self._stop_live_log()

    def _start_live_log(self) -> None:
        """启动实时日志：弹选择框 → 打开文件 → 把已有接收区内容写入一份 snapshot。"""
        # 默认目录：上次用户选过的目录；否则 %APPDATA%/SerialTool/logs
        last_dir = self.settings.value(LIVE_LOG_LAST_DIR_KEY, "", type=str)
        if not last_dir:
            last_dir = str(Path(os.environ.get("APPDATA", str(Path.home()))) / "SerialTool" / "logs")
        Path(last_dir).mkdir(parents=True, exist_ok=True)

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        port = self.cb_port.currentText() or "unknown"
        safe_port = "".join(c for c in port if c.isalnum() or c in "._-")
        default_path = str(Path(last_dir) / f"live_{safe_port}_{ts}.txt")

        path, _ = QFileDialog.getSaveFileName(
            self, t("dlg.live_log.choose_title"), default_path,
            t("dlg.live_log.filter")
        )
        if not path:
            # 用户取消 → 菜单勾选状态回退
            self.act_live_log.setChecked(False)
            return

        try:
            # 追加模式 + UTF-8 + 行缓冲（即便我们自己每包 flush，这里也保一层）
            fp = open(path, "a", encoding="utf-8", buffering=1)
        except OSError as e:
            QMessageBox.critical(self, t("msg.live_log.open_failed"), str(e))
            self.act_live_log.setChecked(False)
            return

        self._live_log_fp = fp
        self._live_log_path = Path(path)
        self._live_log_bytes = 0
        self.settings.setValue(LIVE_LOG_LAST_DIR_KEY, str(Path(path).parent))

        # 文件头：记录开始时间 + 配置，便于离线分析时对齐
        header = t(
            "live_log.header",
            ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            port=port,
            baud=self.cmb_baud.currentText(),
        )
        try:
            fp.write(header)
            # Snapshot：把当前接收区已有内容一并写入，避免用户中途打开丢失历史
            snapshot = self.txt_recv.toPlainText()
            if snapshot:
                fp.write(snapshot)
                if not snapshot.endswith("\n"):
                    fp.write("\n")
            fp.flush()
        except OSError as e:
            QMessageBox.critical(self, t("msg.live_log.open_failed"), str(e))
            self._stop_live_log()
            return

        self._set_live_log_indicator(True, Path(path).name)

    def _stop_live_log(self) -> None:
        """关闭实时日志：写 footer、刷盘、关句柄、复位状态。"""
        fp = self._live_log_fp
        if fp is not None:
            try:
                footer = t(
                    "live_log.footer",
                    ts=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    n=self._live_log_bytes,
                )
                fp.write(footer)
                fp.flush()
                fp.close()
            except OSError:
                pass
        self._live_log_fp = None
        self._live_log_path = None
        self._live_log_bytes = 0
        if self.act_live_log.isChecked():
            # 外部（如关窗）调用时需要把菜单状态也同步回去
            self.act_live_log.setChecked(False)
        # 状态栏指示灯：切回灰色
        self._set_live_log_indicator(False)

    def _set_live_log_indicator(self, on: bool, filename: str = "") -> None:
        """切换状态栏"实时日志"指示灯的亮/灰状态。
        教学要点：
            - QSS 通过 objectName 选中控件；objectName 变化需要 unpolish/polish 才能重绘
            - 这是 Qt 中"用 QSS 做状态切换"的标准套路（见 lbl_dot 的用法）
        """
        # _build_status_bar 可能在非常早期被触发；防御式写法
        if not hasattr(self, "lbl_log_dot") or not hasattr(self, "lbl_log_text"):
            return
        if on:
            self.lbl_log_dot.setObjectName("liveLogDotOn")
            self.lbl_log_text.setObjectName("liveLogTextOn")
            self.lbl_log_text.setText(t("status.live_log_on", name=filename))
            self.lbl_log_dot.setToolTip(t("status.tip.live_log_on", name=filename))
            self.lbl_log_text.setToolTip(t("status.tip.live_log_on", name=filename))
        else:
            self.lbl_log_dot.setObjectName("liveLogDotOff")
            self.lbl_log_text.setObjectName("liveLogTextOff")
            self.lbl_log_text.setText(t("status.live_log_off"))
            self.lbl_log_dot.setToolTip(t("status.tip.live_log_off"))
            self.lbl_log_text.setToolTip(t("status.tip.live_log_off"))
        # 强制 QSS 重新套用（objectName 变了之后必须做这一步）
        for w in (self.lbl_log_dot, self.lbl_log_text):
            w.style().unpolish(w)
            w.style().polish(w)
            w.update()

    def _write_live_log(self, text: str) -> None:
        """把一段文本写入实时日志文件（UI 面向文本）。
        所有调用者已经保证 text 是和接收区一致的"可读文本"。
        写入失败时自动关闭文件并提示，避免持续报错刷屏。
        """
        fp = self._live_log_fp
        if fp is None or not text:
            return
        try:
            fp.write(text)
            fp.flush()
            self._live_log_bytes += len(text.encode("utf-8", errors="replace"))
        except OSError as e:
            # 写失败（磁盘满 / 被删）→ 关闭实时日志并提示
            self._stop_live_log()
            QMessageBox.warning(
                self,
                t("msg.live_log.write_failed_title"),
                t("msg.live_log.write_failed_body", err=e),
            )

    def _show_about(self) -> None:
        """关于对话框：版本号 / 作者 / 功能列表 / 修改历史。
        教学要点：
            - QMessageBox.about 内容有限，对长文本用自定义 QDialog + QTextBrowser 更合适
            - QTextBrowser 支持基础 HTML，可直接渲染 <h3>/<ul>/<li>，外加可复制
        """
        from PyQt6.QtWidgets import QTextBrowser  # 局部导入避免顶部冗余

        # —— 1) 拼装功能描述 HTML 列表 ——
        features_html = "".join(f"<li>{t(feat_key)}</li>" for feat_key in APP_FEATURES)

        # —— 2) 拼装修改历史：版本号加粗 + 日期灰色 + 项目符号列表 ——
        changelog_blocks: list[str] = []
        for ver, date, items in APP_CHANGELOG:
            items_html = "".join(f"<li>{t(it)}</li>" for it in items)
            changelog_blocks.append(
                f"<p style='margin:6px 0 2px 0;'>"
                f"<b>v{ver}</b> "
                f"<span style='color:#8E8E93;font-size:11px;'>· {date}</span>"
                f"</p>"
                f"<ul style='margin-top:0;'>{items_html}</ul>"
            )
        changelog_html = "".join(changelog_blocks)

        html = (
            f"<h3 style='margin:0 0 4px 0;'>{APP_NAME}</h3>"
            f"<p style='margin:0;color:#8E8E93;'>"
            f"{t('about.version_line', ver=APP_VERSION, author=APP_AUTHOR)}"
            f"</p>"
            f"{t('about.intro')}"
            f"<h4 style='margin:10px 0 4px 0;'>{t('about.features_title')}</h4>"
            f"<ul>{features_html}</ul>"
            f"<h4 style='margin:10px 0 4px 0;'>{t('about.changelog_title')}</h4>"
            f"{changelog_html}"
        )

        dlg = QDialog(self)
        dlg.setWindowTitle(t("about.window_title", app=APP_NAME))
        dlg.setMinimumSize(560, 600)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        browser = QTextBrowser(dlg)
        browser.setOpenExternalLinks(True)
        browser.setHtml(html)
        v.addWidget(browser, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dlg)
        # Close 按钮在 Qt 中默认是 RejectRole，所以要把 rejected/accepted 都接到 close 上
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        close_btn = btns.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.clicked.connect(dlg.accept)
        v.addWidget(btns)

        dlg.exec()

    # ------------------------------------------------------------ 快捷键定义
    def _shortcut_definitions(self) -> list[tuple[str, str, str]]:
        """返回快捷键清单：[(分类, 功能, 快捷键)]。
        集中维护，便于"快捷键定义"对话框统一展示。
        """
        new_tab_key = "Ctrl+T" if self._embedded else "Ctrl+N"
        new_tab_name = t("sc.fn.new_tab") if self._embedded else t("sc.fn.new_window")
        return [
            (t("sc.cat.file"), new_tab_name, new_tab_key),
            (t("sc.cat.file"), t("sc.fn.close_tab_or_window"), "Ctrl+W"),
            (t("sc.cat.config"), t("sc.fn.serial_adv"), "Ctrl+,"),
            (t("sc.cat.config"), t("sc.fn.custom_baud"), "Ctrl+B"),
            (t("sc.cat.config"), t("sc.fn.qcmd_mgr"), "Ctrl+M"),
            (t("sc.cat.config"), t("sc.fn.display_send"), "Ctrl+D"),
            (t("sc.cat.config"), t("sc.fn.ts_fmt"), "Ctrl+Shift+T"),
            (t("sc.cat.config"), t("sc.fn.rx_max"), "Ctrl+Shift+B"),
            (t("sc.cat.config"), t("sc.fn.live_log_toggle"), "Ctrl+Shift+L"),
            (t("sc.cat.view"), t("sc.fn.toggle_send"), "Ctrl+E"),
            (t("sc.cat.view"), t("sc.fn.toggle_filter"), "Ctrl+L"),
            (t("sc.cat.tool"), t("sc.fn.toggle_serial"), "Ctrl+K"),
            (t("sc.cat.tool"), t("sc.fn.send_now"), "Ctrl+Enter"),
            (t("sc.cat.tool"), t("sc.fn.clear_recv"), "Ctrl+R"),
            (t("sc.cat.tool"), t("sc.fn.save_log"), "Ctrl+S"),
            (t("sc.cat.tool"), t("sc.fn.refresh_ports"), "F5"),
            (t("sc.cat.find"), t("sc.fn.find"), "Ctrl+F"),
            (t("sc.cat.find"), t("sc.fn.find_close"), "Esc"),
            (t("sc.cat.help"), t("sc.fn.shortcuts"), "F1"),
        ]

    def _show_shortcut_dialog(self) -> None:
        """以表格形式集中展示所有功能的快捷键。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.shortcut.title"))
        dlg.setMinimumSize(480, 520)
        v = QVBoxLayout(dlg)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        tip = QLabel(t("dlg.shortcut.intro"))
        v.addWidget(tip)

        items = self._shortcut_definitions()
        table = QTableWidget(len(items), 3, dlg)
        table.setHorizontalHeaderLabels([t("dlg.shortcut.col_cat"), t("dlg.shortcut.col_func"), t("dlg.shortcut.col_key")])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        for row, (cat, name, key) in enumerate(items):
            table.setItem(row, 0, QTableWidgetItem(cat))
            table.setItem(row, 1, QTableWidgetItem(name))
            it_key = QTableWidgetItem(key)
            it_key.setFont(QFont("Consolas", 10))
            table.setItem(row, 2, it_key)
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        v.addWidget(table, 1)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, parent=dlg)
        btns.rejected.connect(dlg.reject)
        btns.accepted.connect(dlg.accept)
        close_btn = btns.button(QDialogButtonBox.StandardButton.Close)
        if close_btn is not None:
            close_btn.clicked.connect(dlg.accept)
        v.addWidget(btns)

        dlg.exec()

    # ---------------------------------------------------------------- 右侧
    def _build_right_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)

        layout.addWidget(self._build_recv_card(), 3)
        self._send_card = self._build_send_card()
        layout.addWidget(self._send_card, 1)
        # 默认隐藏发送区，按需通过「视图 → 显示发送区」打开
        self._send_card.setVisible(self._show_send_panel)
        return panel

    def _build_recv_card(self) -> QFrame:
        card = make_card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(8)

        head = QHBoxLayout()
        title = QLabel(t("section.recv")); title.setObjectName("sectionTitle")
        head.addWidget(title)
        head.addStretch(1)

        self.btn_pause = QPushButton(t("btn.pause_recv"))
        self.btn_pause.setObjectName("recvAction")
        self.btn_pause.setToolTip(t("tip.pause_recv"))
        self.btn_pause.clicked.connect(self._toggle_rx_pause)
        head.addWidget(self.btn_pause)

        self.btn_find = QPushButton(t("btn.find"))
        self.btn_find.setObjectName("recvAction")
        self.btn_find.setToolTip(t("tip.find"))
        self.btn_find.clicked.connect(self._toggle_find_bar)
        head.addWidget(self.btn_find)

        self.btn_filter = QPushButton(t("btn.filter"))
        self.btn_filter.setObjectName("recvAction")
        self.btn_filter.setCheckable(True)
        self.btn_filter.setToolTip(t("tip.filter"))
        self.btn_filter.toggled.connect(self._toggle_filter_panel)
        head.addWidget(self.btn_filter)

        self.btn_marker = QPushButton(t("btn.marker"))
        self.btn_marker.setObjectName("recvAction")
        self.btn_marker.setToolTip(t("tip.marker"))
        self.btn_marker.clicked.connect(self._show_marker_menu)
        head.addWidget(self.btn_marker)

        self.btn_clear = QPushButton(t("btn.clear"))
        self.btn_save = QPushButton(t("btn.save_log"))
        self.btn_clear.clicked.connect(self._clear_recv)
        self.btn_save.clicked.connect(self._save_log)
        head.addWidget(self.btn_clear); head.addWidget(self.btn_save)
        v.addLayout(head)

        # —— 查找工具条（默认隐藏，Ctrl+F 显示）——
        self.find_bar = self._build_find_bar()
        self.find_bar.setVisible(False)
        v.addWidget(self.find_bar)

        self.txt_recv = QPlainTextEdit()
        self.txt_recv.setReadOnly(True)
        # 应用接收区行数上限（从 QSettings 读取，首次运行使用默认值）
        self.txt_recv.setMaximumBlockCount(self._load_rx_max_lines())
        v.addWidget(self.txt_recv, 1)

        # 监听接收区文本变化：在过滤开启时增量追加匹配行到 txt_filter
        self.txt_recv.textChanged.connect(self._on_recv_changed)

        # —— 过滤面板（默认隐藏，Ctrl+L 或 🧪 过滤 按钮显示）——
        self.filter_panel = self._build_filter_panel()
        self.filter_panel.setVisible(False)
        v.addWidget(self.filter_panel, 1)

        # 全局快捷键：在接收区获得焦点时 Ctrl+F 调出查找
        self.act_find = QAction(self)
        self.act_find.setShortcut("Ctrl+F")
        self.act_find.triggered.connect(self._show_find_bar)
        self.addAction(self.act_find)

        # Ctrl+L：切换过滤面板
        self.act_filter_toggle = QAction(self)
        self.act_filter_toggle.setShortcut("Ctrl+L")
        self.act_filter_toggle.triggered.connect(
            lambda: self.btn_filter.setChecked(not self.btn_filter.isChecked())
        )
        self.addAction(self.act_filter_toggle)

        # Esc：关闭查找栏
        self.act_find_close = QAction(self)
        self.act_find_close.setShortcut("Esc")
        self.act_find_close.triggered.connect(self._hide_find_bar)
        self.addAction(self.act_find_close)

        # Ctrl+Shift+M：打开标记下拉菜单
        self.act_marker_menu = QAction(self)
        self.act_marker_menu.setShortcut("Ctrl+Shift+M")
        self.act_marker_menu.triggered.connect(self._show_marker_menu)
        self.addAction(self.act_marker_menu)
        return card

    def _build_find_bar(self) -> QWidget:
        """查找工具条：输入 + 上一个/下一个 + 大小写/全字 + 关闭。"""
        w = QWidget()
        w.setObjectName("findBar")
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)

        lbl = QLabel(t("label.find"))
        lbl.setObjectName("muted")
        h.addWidget(lbl)

        self.ed_find = QLineEdit()
        self.ed_find.setPlaceholderText(t("ph.find"))
        self.ed_find.setMinimumWidth(220)
        self.ed_find.returnPressed.connect(self._find_next)
        self.ed_find.textChanged.connect(self._on_find_text_changed)
        h.addWidget(self.ed_find, 1)

        self.chk_find_case = QCheckBox(t("find.case"))
        self.chk_find_case.setToolTip(t("tip.find_case"))
        h.addWidget(self.chk_find_case)

        self.chk_find_word = QCheckBox(t("find.word"))
        self.chk_find_word.setToolTip(t("tip.find_word"))
        h.addWidget(self.chk_find_word)

        btn_prev = QPushButton("↑")
        btn_prev.setFixedWidth(28)
        btn_prev.setToolTip(t("tip.find_prev"))
        btn_prev.clicked.connect(self._find_prev)
        h.addWidget(btn_prev)

        btn_next = QPushButton("↓")
        btn_next.setFixedWidth(28)
        btn_next.setToolTip(t("tip.find_next"))
        btn_next.clicked.connect(self._find_next)
        h.addWidget(btn_next)

        self.lbl_find_status = QLabel("")
        self.lbl_find_status.setObjectName("muted")
        h.addWidget(self.lbl_find_status)

        btn_close = QPushButton("✕")
        btn_close.setFixedWidth(28)
        btn_close.setToolTip(t("tip.find_close"))
        btn_close.clicked.connect(self._hide_find_bar)
        h.addWidget(btn_close)
        return w

    # ---------------------------------------------------------------- 查找逻辑
    def _toggle_find_bar(self) -> None:
        if self.find_bar.isVisible():
            self._hide_find_bar()
        else:
            self._show_find_bar()

    def _show_find_bar(self) -> None:
        self.find_bar.setVisible(True)
        self.ed_find.setFocus()
        self.ed_find.selectAll()

    def _hide_find_bar(self) -> None:
        self.find_bar.setVisible(False)
        self.lbl_find_status.setText("")
        # 焦点回到接收区
        self.txt_recv.setFocus()

    def _find_flags(self, backward: bool = False):
        from PyQt6.QtGui import QTextDocument
        flags = QTextDocument.FindFlag(0)
        if self.chk_find_case.isChecked():
            flags |= QTextDocument.FindFlag.FindCaseSensitively
        if self.chk_find_word.isChecked():
            flags |= QTextDocument.FindFlag.FindWholeWords
        if backward:
            flags |= QTextDocument.FindFlag.FindBackward
        return flags

    def _do_find(self, backward: bool = False) -> None:
        kw = self.ed_find.text()
        if not kw:
            self.lbl_find_status.setText("")
            return
        flags = self._find_flags(backward=backward)
        ok = self.txt_recv.find(kw, flags)
        if not ok:
            # 自动循环：从头/尾再搜一次
            cursor = self.txt_recv.textCursor()
            cursor.movePosition(
                QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start
            )
            self.txt_recv.setTextCursor(cursor)
            ok = self.txt_recv.find(kw, flags)
            if ok:
                self.lbl_find_status.setText(t("find.cycled"))
            else:
                self.lbl_find_status.setText(t("find.not_found"))
                return
        else:
            self.lbl_find_status.setText("")

    def _find_next(self) -> None:
        from PyQt6.QtWidgets import QApplication as _QA
        mods = _QA.keyboardModifiers()
        backward = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        self._do_find(backward=backward)

    def _find_prev(self) -> None:
        self._do_find(backward=True)

    def _on_find_text_changed(self, _text: str) -> None:
        # 输入变化时清空状态提示
        self.lbl_find_status.setText("")

    # ---------------------------------------------------------------- 日志过滤
    def _build_filter_panel(self) -> QWidget:
        """过滤面板：上方一行控件，下方 QPlainTextEdit 实时显示匹配的日志行。
        教学要点：
            - 过滤是"派生视图"，源数据仍是 txt_recv，过滤区只读、可单独保存
            - 用增量游标 _filter_pos 避免每次都从头扫整个接收区，O(N) 退化为 O(Δ)
            - 通过 textChanged 信号自动驱动，避开侵入既有的多条 insert 路径
        """
        w = QFrame()
        w.setObjectName("filterPanel")
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 4, 0, 0)
        outer.setSpacing(6)

        bar = QWidget()
        bar.setObjectName("filterBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)

        lbl = QLabel(t("label.filter")); lbl.setObjectName("muted")
        h.addWidget(lbl)

        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText(t("ph.filter"))
        self.ed_filter.setMinimumWidth(220)
        self.ed_filter.textChanged.connect(self._on_filter_text_changed)
        h.addWidget(self.ed_filter, 1)

        self.chk_filter_case = QCheckBox(t("find.case"))
        self.chk_filter_case.setToolTip(t("tip.find_case"))
        self.chk_filter_case.toggled.connect(self._refilter_all)
        h.addWidget(self.chk_filter_case)

        self.chk_filter_regex = QCheckBox(t("filter.regex"))
        self.chk_filter_regex.setToolTip(t("tip.filter_regex"))
        self.chk_filter_regex.toggled.connect(self._refilter_all)
        h.addWidget(self.chk_filter_regex)

        self.chk_filter_invert = QCheckBox(t("filter.invert"))
        self.chk_filter_invert.setToolTip(t("tip.filter_invert"))
        self.chk_filter_invert.toggled.connect(self._refilter_all)
        h.addWidget(self.chk_filter_invert)

        self.lbl_filter_count = QLabel(t("label.lines_n", n=0)); self.lbl_filter_count.setObjectName("muted")
        h.addWidget(self.lbl_filter_count)

        btn_clear_filter = QPushButton(t("btn.clear"))
        btn_clear_filter.setObjectName("recvAction")
        btn_clear_filter.setFixedHeight(26)
        btn_clear_filter.setToolTip(t("tip.clear_filter"))
        btn_clear_filter.clicked.connect(self._clear_filter_view)
        h.addWidget(btn_clear_filter)

        btn_save_filter = QPushButton(t("btn.save"))
        btn_save_filter.setObjectName("recvAction")
        btn_save_filter.setFixedHeight(26)
        btn_save_filter.setToolTip(t("tip.save_filter"))
        btn_save_filter.clicked.connect(self._save_filter_log)
        h.addWidget(btn_save_filter)

        outer.addWidget(bar)

        self.txt_filter = QPlainTextEdit()
        self.txt_filter.setReadOnly(True)
        self.txt_filter.setObjectName("filterText")
        self.txt_filter.setPlaceholderText(t("filter.tip_open"))
        outer.addWidget(self.txt_filter, 1)
        return w

    def _toggle_filter_panel(self, checked: bool) -> None:
        """🧪 过滤 按钮回调：显示/隐藏过滤面板。"""
        self._filter_enabled = bool(checked)
        self.filter_panel.setVisible(self._filter_enabled)
        # 同步菜单状态
        if hasattr(self, "act_toggle_filter"):
            self.act_toggle_filter.setChecked(self._filter_enabled)
        if self._filter_enabled:
            # 重新对全量历史做一次过滤
            self._refilter_all()

    def _on_filter_text_changed(self, _text: str) -> None:
        self._refilter_all()

    def _filter_match(self, line: str) -> bool:
        """单行是否命中过滤条件。"""
        kw = self.ed_filter.text() if hasattr(self, "ed_filter") else ""
        if not kw:
            return True  # 空关键字：全部显示
        invert = self.chk_filter_invert.isChecked()
        case_sensitive = self.chk_filter_case.isChecked()
        if self.chk_filter_regex.isChecked():
            try:
                import re
                flags = 0 if case_sensitive else re.IGNORECASE
                hit = re.search(kw, line, flags) is not None
            except re.error:
                # 正则非法：当作"无匹配"，避免抛异常
                return False
        else:
            # 普通模式支持 | 分隔多关键字（任一命中即可）
            parts = [p for p in kw.split("|") if p]
            if not parts:
                return True
            if case_sensitive:
                hit = any(p in line for p in parts)
            else:
                low = line.lower()
                hit = any(p.lower() in low for p in parts)
        return (not hit) if invert else hit

    def _refilter_all(self) -> None:
        """全量重过滤：清空过滤区，从主接收区重新扫一遍。"""
        if not self._filter_enabled:
            return
        text = self.txt_recv.toPlainText()
        self.txt_filter.clear()
        self._filter_pos = 0
        self._filter_pending = ""
        self._filter_tentative = ""
        if not text:
            self.lbl_filter_count.setText(t("label.lines_n", n=0))
            return
        self._append_filter_from(text)
        self._filter_pos = len(text)

    def _on_recv_changed(self) -> None:
        """接收区文本变化：增量把新增的完整行追加到过滤区。"""
        if not self._filter_enabled:
            return
        text = self.txt_recv.toPlainText()
        cur_len = len(text)
        if cur_len < self._filter_pos:
            self._refilter_all()
            return
        if cur_len == self._filter_pos:
            return
        delta = text[self._filter_pos:]
        self._filter_pos = cur_len
        self._append_filter_from(delta)

    def _filter_remove_last_block(self) -> None:
        """从过滤区抹掉最后一行（含其前面的换行符）。用于撤销上次的试探行。"""
        from PyQt6.QtGui import QTextCursor
        cursor = self.txt_filter.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.select(QTextCursor.SelectionType.BlockUnderCursor)
        cursor.removeSelectedText()
        # BlockUnderCursor 会留下一个空块或前导换行，统一收尾
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.txt_filter.setTextCursor(cursor)

    def _append_filter_from(self, delta: str) -> None:
        """处理 delta：把新出现的"完整行"写入过滤区，并把当前末尾未结束的行作为
        "试探行"也写出（带尾标记），下次 delta 到来时若仍未结束就先撤销再重写。

        这样既支持以行为单位的高效增量，又不会出现"最后一行永远看不到"的问题。
        """
        # 第一步：撤销上次的试探行（若存在）
        if self._filter_tentative:
            self._filter_remove_last_block()
            self._filter_tentative = ""

        chunk = self._filter_pending + delta
        self._filter_pending = ""
        if not chunk:
            self._update_filter_count()
            return

        # 拆分：最后一段如果没有 \n 收尾，就是"未结束"的当前行
        if chunk.endswith("\n"):
            complete_part = chunk[:-1]  # 去掉尾部 \n 避免空尾行
            tentative = ""
        elif "\n" in chunk:
            last_nl = chunk.rfind("\n")
            complete_part = chunk[:last_nl]
            tentative = chunk[last_nl + 1:]
        else:
            complete_part = ""
            tentative = chunk

        # 完整行：直接追加（这些行不会再变了）
        if complete_part:
            lines = complete_part.split("\n")
            matched = [line for line in lines if self._filter_match(line)]
            if matched:
                self.txt_filter.appendPlainText("\n".join(matched))

        # 试探行：写出来给用户看，标记下次需要撤销
        if tentative:
            self._filter_pending = tentative  # 下一段 delta 拼回去
            if self._filter_match(tentative):
                self.txt_filter.appendPlainText(tentative)
                self._filter_tentative = tentative

        self._update_filter_count()

    def _update_filter_count(self) -> None:
        total = sum(1 for _l in self.txt_filter.toPlainText().splitlines() if _l)
        self.lbl_filter_count.setText(t("label.lines_n", n=total))

    def _clear_recv(self) -> None:
        """统一的清空入口：同步重置过滤增量游标与本会话标记历史。"""
        self.txt_recv.clear()
        self._filter_pos = 0
        self._filter_pending = ""
        self._filter_tentative = ""
        self.marker_history.clear()
        if self._filter_enabled:
            self.txt_filter.clear()
            self.lbl_filter_count.setText(t("label.lines_n", n=0))

    def _clear_filter_view(self) -> None:
        """只清空过滤区，不影响主接收区。"""
        self.txt_filter.clear()
        self.lbl_filter_count.setText(t("label.lines_n", n=0))
        # 把游标移到当前末尾，避免再次刷新时把历史灌一次
        self._filter_pos = len(self.txt_recv.toPlainText())
        self._filter_pending = ""
        self._filter_tentative = ""

    def _save_filter_log(self) -> None:
        """保存过滤后的日志到文件。"""
        if not self.txt_filter.toPlainText():
            QMessageBox.information(self, t("common.info"), t("msg.empty_filter_body"))
            return
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"serial_filter_{ts}.log"
        path, _ = QFileDialog.getSaveFileName(
            self, t("dlg.save_filter.title"), default_name, t("dlg.save_filter.filter")
        )
        if not path:
            return
        try:
            Path(path).write_text(self.txt_filter.toPlainText(), encoding="utf-8")
            self._append_status_msg(t("status.saved", name=Path(path).name))
        except OSError as e:
            QMessageBox.critical(self, t("msg.save_failed_title"), str(e))

    def _build_send_card(self) -> QFrame:
        card = make_card()
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 16)
        v.setSpacing(8)

        title = QLabel(t("section.send")); title.setObjectName("sectionTitle")
        v.addWidget(title)

        self.txt_send = QPlainTextEdit()
        self.txt_send.setPlaceholderText(t("ph.send"))
        self.txt_send.setFixedHeight(96)
        v.addWidget(self.txt_send)

        h = QHBoxLayout(); h.setSpacing(8)
        h.addStretch(1)
        self.btn_send = QPushButton(t("btn.send"))
        self.btn_send.setObjectName("primary")
        self.btn_send.clicked.connect(self._on_send_clicked)
        h.addWidget(self.btn_send)
        v.addLayout(h)
        return card

    # ---------------------------------------------------------------- 底部快捷命令栏
    def _build_quick_bar(self) -> QWidget:
        """底部一行：分组下拉 + 可滚动的快捷命令按钮 + 右侧管理入口。"""
        bar = QWidget()
        bar.setObjectName("quickBar")
        bar.setFixedHeight(46)
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 6, 10, 6)
        h.setSpacing(8)

        lbl = QLabel(t("label.group"))
        lbl.setObjectName("muted")
        h.addWidget(lbl)

        self.cmb_quick_group = QComboBox()
        self.cmb_quick_group.setObjectName("quickGroupCombo")
        self.cmb_quick_group.setFixedHeight(28)
        self.cmb_quick_group.setMinimumWidth(120)
        self.cmb_quick_group.currentIndexChanged.connect(self._on_quick_group_changed)
        h.addWidget(self.cmb_quick_group)

        self.quick_scroll = QScrollArea()
        self.quick_scroll.setObjectName("quickScroll")
        self.quick_scroll.setWidgetResizable(True)
        self.quick_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.quick_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.quick_scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.quick_inner = QWidget()
        self.quick_inner_layout = QHBoxLayout(self.quick_inner)
        self.quick_inner_layout.setContentsMargins(2, 2, 2, 2)
        self.quick_inner_layout.setSpacing(6)
        self.quick_inner_layout.addStretch(1)
        self.quick_scroll.setWidget(self.quick_inner)
        h.addWidget(self.quick_scroll, 1)

        btn_manage = QPushButton(t("btn.qcmd_manage"))
        btn_manage.setObjectName("quickManage")
        btn_manage.setFixedHeight(28)
        btn_manage.clicked.connect(self._open_quick_cmd_manage_dialog)
        h.addWidget(btn_manage)

        self._reload_quick_groups()
        self._reload_quick_buttons()
        return bar

    # ---------------------------------------------------------------- 分组逻辑
    def _all_groups(self) -> list[str]:
        """返回当前所有分组名（保留顺序、去重，含默认组）。"""
        seen, out = set(), []
        # 默认分组始终首位
        out.append(DEFAULT_QUICK_GROUP)
        seen.add(DEFAULT_QUICK_GROUP)
        for it in self.quick_cmds:
            g = (it.get("group") or DEFAULT_QUICK_GROUP).strip() or DEFAULT_QUICK_GROUP
            if g not in seen:
                seen.add(g)
                out.append(g)
        return out

    def _reload_quick_groups(self) -> None:
        """重新填充分组下拉。"""
        if not hasattr(self, "cmb_quick_group"):
            return
        self.cmb_quick_group.blockSignals(True)
        self.cmb_quick_group.clear()
        groups = self._all_groups()
        for g in groups:
            self.cmb_quick_group.addItem(g)
        # 恢复选中：优先恢复 _current_quick_group，否则回落第一个
        if self._current_quick_group in groups:
            self.cmb_quick_group.setCurrentText(self._current_quick_group)
        else:
            self._current_quick_group = groups[0]
            self.cmb_quick_group.setCurrentIndex(0)
        self.cmb_quick_group.blockSignals(False)

    def _on_quick_group_changed(self, _idx: int) -> None:
        g = self.cmb_quick_group.currentText() or DEFAULT_QUICK_GROUP
        self._current_quick_group = g
        self.settings.setValue("current_quick_group", g)
        self._reload_quick_buttons()

    def _visible_quick_indices(self) -> list[int]:
        """返回属于当前选中分组的命令在 self.quick_cmds 中的索引列表。"""
        g = self._current_quick_group or DEFAULT_QUICK_GROUP
        return [
            i for i, it in enumerate(self.quick_cmds)
            if (it.get("group") or DEFAULT_QUICK_GROUP) == g
        ]

    def _reload_quick_buttons(self) -> None:
        """根据 self.quick_cmds + 当前分组 重建底部按钮区。"""
        # 清空 layout 中现有按钮（保留尾部 stretch）
        while self.quick_inner_layout.count() > 0:
            item = self.quick_inner_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        visible = self._visible_quick_indices()

        if not visible:
            tip_text = (
                t("qcmd.empty_group", group=self._current_quick_group)
                if self.quick_cmds else t("qcmd.empty_all")
            )
            tip = QLabel(tip_text)
            tip.setObjectName("muted")
            self.quick_inner_layout.addWidget(tip)
            self.quick_inner_layout.addStretch(1)
            return

        for idx in visible:
            item = self.quick_cmds[idx]
            btn = QPushButton(item["name"])
            btn.setObjectName("quickCmdBtn")
            btn.setFixedHeight(28)
            mode_text = "HEX" if item["hex"] else "ASCII"
            if not item["hex"] and item["newline"]:
                mode_text += t("qcmd.btn_tip_nl")
            btn.setToolTip(t(
                "qcmd.btn_tip",
                group=item.get("group", DEFAULT_QUICK_GROUP),
                cmd=item["cmd"],
                mode=mode_text,
            ))
            btn.clicked.connect(lambda _checked=False, i=idx: self._send_quick_cmd(i))
            btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            btn.customContextMenuRequested.connect(
                lambda _pos, i=idx: self._edit_quick_cmd(i)
            )
            self.quick_inner_layout.addWidget(btn)
        self.quick_inner_layout.addStretch(1)

    def _send_quick_cmd(self, index: int) -> None:
        """点击快捷按钮：按命令自身的 HEX/换行配置发送。"""
        if not (0 <= index < len(self.quick_cmds)):
            return
        if not (self.ser and self.ser.is_open):
            QMessageBox.information(self, t("common.info"), t("msg.no_open_body"))
            return
        item = self.quick_cmds[index]
        text = item["cmd"]
        try:
            if item["hex"]:
                cleaned = text.replace(",", " ").replace("\n", " ").strip()
                parts = [p for p in cleaned.split(" ") if p]
                data = bytes(int(p, 16) for p in parts)
            else:
                data = text.encode("utf-8")
                if item["newline"]:
                    data += b"\r\n"
            self.ser.write(data)
            self._tx_bytes += len(data)
            self._update_counter()

            if self._show_options["timestamp"]:
                ts = self._format_timestamp()
                preview = " ".join(f"{b:02X}" for b in data) if item["hex"] \
                    else data.decode("utf-8", errors="replace").rstrip("\r\n")
                self.txt_recv.appendPlainText(f"[{ts}] »  [{item['name']}] {preview}")
        except ValueError:
            QMessageBox.warning(self, t("msg.qcmd_format_title"),
                                t("msg.qcmd_format_body", name=item['name']))
        except serial.SerialException as e:
            QMessageBox.critical(self, t("msg.send_failed_title"), str(e))
            self._disconnect()

    def _edit_quick_cmd(self, index: int) -> None:
        """右键单个按钮：弹出编辑对话框（含删除入口）。"""
        if not (0 <= index < len(self.quick_cmds)):
            return
        result = self._quick_cmd_dialog(self.quick_cmds[index], allow_delete=True)
        if result is None:
            return
        if result == "__delete__":
            del self.quick_cmds[index]
        else:
            self.quick_cmds[index] = result
        self._save_quick_cmds()
        self._reload_quick_groups()
        self._reload_quick_buttons()

    def _quick_cmd_dialog(self, init: dict | None, allow_delete: bool = False) -> dict | str | None:
        """单条命令的新建/编辑弹窗。返回新 dict / "__delete__" / None。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.qcmd.edit_title") if init else t("dlg.qcmd.new_title"))
        dlg.setMinimumWidth(380)
        form = QFormLayout(dlg)
        form.setSpacing(10)

        ed_name = QLineEdit(init["name"] if init else "")
        ed_name.setPlaceholderText(t("ph.cmd_name"))
        form.addRow(t("dlg.qcmd.field_name"), ed_name)

        # 分组：可下拉选已有，也可输入新名（QComboBox 设 editable）
        cmb_group = QComboBox()
        cmb_group.setEditable(True)
        existing_groups = self._all_groups()
        for g in existing_groups:
            cmb_group.addItem(g)
        init_group = (init.get("group") if init else None) or self._current_quick_group or DEFAULT_QUICK_GROUP
        if init_group not in existing_groups:
            cmb_group.addItem(init_group)
        cmb_group.setCurrentText(init_group)
        form.addRow(t("dlg.qcmd.field_group"), cmb_group)

        ed_cmd = QPlainTextEdit(init["cmd"] if init else "")
        ed_cmd.setPlaceholderText(t("ph.cmd_content"))
        ed_cmd.setFixedHeight(80)
        form.addRow(t("dlg.qcmd.field_cmd"), ed_cmd)

        chk_hex = QCheckBox(t("dlg.qcmd.hex_mode"))
        chk_hex.setChecked(init["hex"] if init else False)
        form.addRow("", chk_hex)

        chk_nl = QCheckBox(t("dlg.qcmd.append_nl"))
        chk_nl.setChecked(init["newline"] if init else True)
        form.addRow("", chk_nl)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        if allow_delete:
            btn_del = btns.addButton(t("btn.del"), QDialogButtonBox.ButtonRole.DestructiveRole)
            btn_del.clicked.connect(lambda: dlg.done(2))
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        form.addRow(btns)

        code = dlg.exec()
        if code == 2:
            return "__delete__"
        if code != QDialog.DialogCode.Accepted:
            return None
        name = ed_name.text().strip() or t("dlg.qcmd.unnamed")
        group = cmb_group.currentText().strip() or DEFAULT_QUICK_GROUP
        return {
            "name": name,
            "cmd": ed_cmd.toPlainText(),
            "hex": chk_hex.isChecked(),
            "newline": chk_nl.isChecked(),
            "group": group,
        }

    def _open_quick_cmd_manage_dialog(self) -> None:
        """快捷命令统一管理：列表展示 + 增/编辑/删/上下移 + 分组管理。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.qcmd.title"))
        dlg.setMinimumSize(620, 420)
        v = QVBoxLayout(dlg)

        v.addWidget(QLabel(t("dlg.qcmd.intro")))
        tbl = QTableWidget(0, 4)
        tbl.setHorizontalHeaderLabels([t("dlg.qcmd.col_name"), t("dlg.qcmd.col_group"), t("dlg.qcmd.col_mode"), t("dlg.qcmd.col_content")])
        tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        v.addWidget(tbl, 1)

        def reload_table():
            tbl.setRowCount(0)
            for it in self.quick_cmds:
                row = tbl.rowCount()
                tbl.insertRow(row)
                tbl.setItem(row, 0, QTableWidgetItem(it["name"]))
                tbl.setItem(row, 1, QTableWidgetItem(it.get("group", DEFAULT_QUICK_GROUP)))
                tbl.setItem(row, 2, QTableWidgetItem("HEX" if it["hex"] else "ASCII"))
                preview = it["cmd"].replace("\n", " ⏎ ")
                if len(preview) > 80:
                    preview = preview[:80] + "…"
                tbl.setItem(row, 3, QTableWidgetItem(preview))

        reload_table()

        # —— 命令操作行 ——
        h = QHBoxLayout()
        btn_add = QPushButton(t("btn.new"))
        btn_edit = QPushButton(t("btn.edit"))
        btn_del = QPushButton(t("btn.del"))
        btn_up = QPushButton(t("btn.move_up"))
        btn_dn = QPushButton(t("btn.move_down"))
        for b in (btn_add, btn_edit, btn_del, btn_up, btn_dn):
            h.addWidget(b)
        h.addStretch(1)
        v.addLayout(h)

        # —— 分组操作行 ——
        h2 = QHBoxLayout()
        h2.addWidget(QLabel(t("dlg.qcmd.group_label")))
        btn_grp_new = QPushButton(t("dlg.qcmd.group_new"))
        btn_grp_rename = QPushButton(t("dlg.qcmd.group_rename"))
        btn_grp_del = QPushButton(t("dlg.qcmd.group_del"))
        for b in (btn_grp_new, btn_grp_rename, btn_grp_del):
            h2.addWidget(b)
        h2.addStretch(1)
        v.addLayout(h2)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(dlg.reject)
        box.accepted.connect(dlg.accept)
        v.addWidget(box)

        def cur_row() -> int:
            return tbl.currentRow()

        def do_add():
            res = self._quick_cmd_dialog(None, allow_delete=False)
            if isinstance(res, dict):
                self.quick_cmds.append(res)
                reload_table()

        def do_edit():
            r = cur_row()
            if r < 0:
                return
            res = self._quick_cmd_dialog(self.quick_cmds[r], allow_delete=True)
            if res == "__delete__":
                del self.quick_cmds[r]
            elif isinstance(res, dict):
                self.quick_cmds[r] = res
            reload_table()

        def do_del():
            r = cur_row()
            if r < 0:
                return
            if QMessageBox.question(dlg, t("common.confirm"),
                                    t("dlg.qcmd.confirm_del", name=self.quick_cmds[r]['name'])) \
                    == QMessageBox.StandardButton.Yes:
                del self.quick_cmds[r]
                reload_table()

        def do_up():
            r = cur_row()
            if r > 0:
                self.quick_cmds[r-1], self.quick_cmds[r] = self.quick_cmds[r], self.quick_cmds[r-1]
                reload_table()
                tbl.selectRow(r-1)

        def do_dn():
            r = cur_row()
            if 0 <= r < len(self.quick_cmds) - 1:
                self.quick_cmds[r+1], self.quick_cmds[r] = self.quick_cmds[r], self.quick_cmds[r+1]
                reload_table()
                tbl.selectRow(r+1)

        # —— 分组操作实现 ——
        def do_group_new():
            from PyQt6.QtWidgets import QInputDialog
            name, ok = QInputDialog.getText(dlg, t("dlg.qcmd.group_new_title"), t("dlg.qcmd.group_new_label"))
            if not ok:
                return
            name = name.strip()
            if not name:
                QMessageBox.warning(dlg, t("dlg.qcmd.group_empty_title"), t("dlg.qcmd.group_empty_body"))
                return
            if name in self._all_groups():
                QMessageBox.information(dlg, t("dlg.qcmd.group_empty_title"), t("dlg.qcmd.group_dup_body", name=name))
                return
            # 新建空分组：通过设置当前选中分组让下拉里出现该名
            # 由于 _all_groups 仅根据数据派生，我们临时用一条占位策略：
            # 选择把 _current_quick_group 切到新分组，待用户给该分组添加命令后会持久化
            self._current_quick_group = name
            self.settings.setValue("current_quick_group", name)
            QMessageBox.information(dlg, t("dlg.qcmd.group_created_title"),
                                    t("dlg.qcmd.group_created_body", name=name))

        def do_group_rename():
            from PyQt6.QtWidgets import QInputDialog
            groups = self._all_groups()
            if not groups:
                return
            old, ok = QInputDialog.getItem(dlg, t("dlg.qcmd.group_rename_title"),
                                           t("dlg.qcmd.group_pick_label"), groups, 0, False)
            if not ok or not old:
                return
            new, ok2 = QInputDialog.getText(dlg, t("dlg.qcmd.group_rename_title"),
                                            t("dlg.qcmd.group_rename_label", old=old), text=old)
            if not ok2:
                return
            new = new.strip()
            if not new or new == old:
                return
            if new in groups:
                QMessageBox.information(dlg, t("dlg.qcmd.group_empty_title"), t("dlg.qcmd.group_dup_body", name=new))
                return
            for it in self.quick_cmds:
                if (it.get("group") or DEFAULT_QUICK_GROUP) == old:
                    it["group"] = new
            if self._current_quick_group == old:
                self._current_quick_group = new
                self.settings.setValue("current_quick_group", new)
            reload_table()

        def do_group_del():
            groups = [g for g in self._all_groups() if g != DEFAULT_QUICK_GROUP]
            if not groups:
                QMessageBox.information(dlg, t("dlg.qcmd.group_empty_title"),
                                        t("dlg.qcmd.group_no_other_body", name=DEFAULT_QUICK_GROUP))
                return
            from PyQt6.QtWidgets import QInputDialog
            target, ok = QInputDialog.getItem(dlg, t("dlg.qcmd.group_del"),
                                              t("dlg.qcmd.group_del_pick_label"),
                                              groups, 0, False)
            if not ok or not target:
                return
            if QMessageBox.question(
                dlg, t("common.confirm"),
                t("dlg.qcmd.group_del_confirm", target=target, default=DEFAULT_QUICK_GROUP)
            ) != QMessageBox.StandardButton.Yes:
                return
            for it in self.quick_cmds:
                if (it.get("group") or DEFAULT_QUICK_GROUP) == target:
                    it["group"] = DEFAULT_QUICK_GROUP
            if self._current_quick_group == target:
                self._current_quick_group = DEFAULT_QUICK_GROUP
                self.settings.setValue("current_quick_group", DEFAULT_QUICK_GROUP)
            reload_table()

        btn_add.clicked.connect(do_add)
        btn_edit.clicked.connect(do_edit)
        btn_del.clicked.connect(do_del)
        btn_up.clicked.connect(do_up)
        btn_dn.clicked.connect(do_dn)
        btn_grp_new.clicked.connect(do_group_new)
        btn_grp_rename.clicked.connect(do_group_rename)
        btn_grp_del.clicked.connect(do_group_del)
        tbl.cellDoubleClicked.connect(lambda *_: do_edit())

        dlg.exec()
        self._save_quick_cmds()
        self._reload_quick_groups()
        self._reload_quick_buttons()

    # ---------------------------------------------------------------- 多窗口
    def _open_new_window(self) -> None:
        """新建一个独立的串口工具窗口（多开）。
        教学要点：
            - QMainWindow 实例需被强引用，否则会被 GC 销毁
            - 用模块级集合 _OPEN_WINDOWS 持有所有打开的实例
        """
        win = SerialToolWindow()
        _OPEN_WINDOWS.add(win)
        win.destroyed.connect(lambda _o=None, w=win: _OPEN_WINDOWS.discard(w))
        # 标题加上窗口序号，便于在任务栏/Alt+Tab 中区分
        win._update_title(t("win.title_n", n=len(_OPEN_WINDOWS)))
        # 错位显示，避免完全重叠在一起
        offset = 32 * (len(_OPEN_WINDOWS) % 8)
        geo = self.geometry()
        win.move(geo.x() + offset, geo.y() + offset)
        win.show()

    def _request_new_tab(self) -> None:
        """嵌入模式下，请求外壳 MainShell 新建一个会话标签。"""
        shell = self.window()
        if shell is not None and hasattr(shell, "new_tab"):
            try:
                shell.new_tab()
            except Exception:
                pass

    def _request_close_tab(self) -> None:
        """嵌入模式下，请求外壳关闭当前标签。"""
        shell = self.window()
        if shell is not None and hasattr(shell, "_close_current_tab"):
            try:
                shell._close_current_tab()
            except Exception:
                pass

    def _update_title(self, suffix: str = "") -> None:
        """统一刷新自定义标题栏文本。"""
        base = t("win.title_base")
        full = f"{base}    {suffix}" if suffix else base
        if hasattr(self, "_title_label"):
            self._title_label.setText(full)
        self.setWindowTitle(full)

    # ---------------------------------------------------------------- 发送区显隐
    def _toggle_send_panel(self, checked: bool) -> None:
        """显示/隐藏发送区。
        教学要点：
            - 隐藏发送区时，若定时发送正在跑，必须先停掉，避免后台暗中持续写串口
            - 状态写入 QSettings，下次打开窗口自动恢复用户选择
        """
        self._show_send_panel = bool(checked)
        if hasattr(self, "_send_card"):
            self._send_card.setVisible(self._show_send_panel)
        # 关闭时：把定时发送停掉，避免用户感知不到的后台发送
        if not self._show_send_panel and self.send_timer.isActive():
            self.send_timer.stop()
            self._show_options["timer_enabled"] = False
        self.settings.setValue("show_send_panel", self._show_send_panel)

    # ---------------------------------------------------------------- 状态栏
    def _build_status_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("titleBar")
        bar.setFixedHeight(30)
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 0, 14, 0)

        self.lbl_dot = QLabel("●")
        self.lbl_dot.setObjectName("statusDotDisconnected")
        self.lbl_status = QLabel(t("status.disconnected"))
        self.lbl_status.setObjectName("muted")
        h.addWidget(self.lbl_dot); h.addWidget(self.lbl_status)

        # 实时日志独立指示灯：默认关（灰色）；勾选后变亮绿并显示文件名
        #   注意：这是和串口连接状态灯平级的第二组指示，避免覆盖 lbl_status 文本
        h.addSpacing(16)
        self.lbl_log_dot = QLabel("●")
        self.lbl_log_dot.setObjectName("liveLogDotOff")
        self.lbl_log_text = QLabel(t("status.live_log_off"))
        self.lbl_log_text.setObjectName("liveLogTextOff")
        h.addWidget(self.lbl_log_dot); h.addWidget(self.lbl_log_text)

        h.addStretch(1)

        self.lbl_counter = QLabel(t("status.counter", rx=0, tx=0))
        self.lbl_counter.setObjectName("muted")
        h.addWidget(self.lbl_counter)
        return bar

    # ---------------------------------------------------------------- 业务
    def _open_flash_tab(self) -> None:
        """打开或切换到"固件烧录"标签页。

        设计要点：
            - 嵌入 MainShell 的模式下，沿 parent 链向上找到 MainShell 实例，
              调用其 ``new_flash_tab()``；该方法内部保证同类 Tab 只存在一份
            - 独立窗口（非嵌入）模式下无法打开烧录面板，弹提示说明需启动主程序
            - 用鸭子类型（hasattr）判断而不是 isinstance，避免循环 import
        """
        parent = self.parent()
        while parent is not None:
            if hasattr(parent, "new_flash_tab"):
                parent.new_flash_tab()
                return
            parent = parent.parent() if hasattr(parent, "parent") else None
        # 独立窗口模式（非 Shell 嵌入）兜底提示
        QMessageBox.information(
            self,
            t("common.info"),
            t("flash.msg.need_main_window"),
        )

    def _open_flash_config_dialog(self, method_name: str = "open_targets_dialog") -> None:
        """打开烧录面板的某个"配置"对话框。

        参数：
            method_name: FlashToolPanel 上要调用的方法名，取值范围：
                open_targets_dialog / open_options_dialog /
                open_addresses_dialog / open_factory_dialog

        若当前还没有烧录 Tab，会先通过 MainShell 创建一个再让它弹对话框。
        用字符串方法名 + getattr 派发，避免 window.py 直接 import flash_panel
        导致循环依赖。
        """
        parent = self.parent()
        shell = None
        while parent is not None:
            if hasattr(parent, "new_flash_tab"):
                shell = parent
                break
            parent = parent.parent() if hasattr(parent, "parent") else None
        if shell is None:
            QMessageBox.information(
                self, t("common.info"),
                t("flash.msg.need_main_window"))
            return
        panel = shell.new_flash_tab()
        fn = getattr(panel, method_name, None)
        if callable(fn):
            fn()
        elif hasattr(panel, "open_config_dialog"):
            # 兜底：方法名拼错/旧版本，走兼容别名
            panel.open_config_dialog()

    def _refresh_ports(self) -> None:
        self.cb_port.clear()
        ports = serial.tools.list_ports.comports()
        if not ports:
            self.cb_port.addItem(t("msg.port_not_detected"))
            self.cb_port.setEnabled(False)
        else:
            self.cb_port.setEnabled(True)
            for p in ports:
                desc = f"{p.device}  ({p.description})"
                self.cb_port.addItem(desc, userData=p.device)

    def _toggle_connection(self) -> None:
        """连接 / 断开切换。串口连接状态判断：self.ser 存在且 is_open 为真。"""
        if self.ser and self.ser.is_open:
            self._disconnect()
        else:
            self._connect()

    def _connect(self) -> None:
        """打开串口并启动后台读取线程。

        难点说明：
            - timeout=0 让 read() 立即返回（非阻塞），由 SerialReadWorker 自己控制轮询节奏
            - 流控同时只能开一种，所以 rtscts/xonxoff/dsrdtr 三个互斥
            - 错误处理：占用类错误（PermissionError / 拒绝访问 / Access is denied）给出友好提示
              新手最常踩的坑就是没关掉其他串口工具
        """
        if not self.cb_port.isEnabled():
            QMessageBox.warning(self, t("common.info"), t("msg.no_port_body"))
            return
        try:
            port = self.cb_port.currentData() or self.cb_port.currentText().split()[0]
            baud = int(self._current_baud())
            data = int(DATA_BITS[self._adv_data_idx])
            parity = PARITIES[self._adv_parity_idx][1]
            stop = STOP_BITS[self._adv_stop_idx][1]
            flow = FLOW_CONTROLS[self._adv_flow_idx][1]

            self.ser = serial.Serial(
                port=port, baudrate=baud, bytesize=data,
                parity=parity, stopbits=stop, timeout=0,
                rtscts=(flow == "RTS/CTS"),
                xonxoff=(flow == "XON/XOFF"),
                dsrdtr=(flow == "DSR/DTR"),
            )
        except (serial.SerialException, ValueError) as e:
            msg = str(e)
            hint = ""
            if "PermissionError" in msg or "拒绝访问" in msg or "Access is denied" in msg:
                hint = t("msg.open_failed_hint_busy")
            elif "FileNotFoundError" in msg or "找不到" in msg:
                hint = t("msg.open_failed_hint_missing")
            QMessageBox.critical(self, t("msg.open_failed_title"), t("msg.open_failed_body", msg=msg, hint=hint))
            self.ser = None
            return

        self.reader = SerialReadWorker(self.ser, self)
        self.reader.data_received.connect(self._on_data_received)
        self.reader.error_occurred.connect(self._on_serial_error)
        self.reader.start()

        self.btn_connect.setText(t("btn.close_serial"))
        self.btn_connect.setObjectName("danger")
        self.btn_connect.style().unpolish(self.btn_connect)
        self.btn_connect.style().polish(self.btn_connect)

        self.lbl_dot.setObjectName("statusDotConnected")
        self.lbl_dot.style().unpolish(self.lbl_dot)
        self.lbl_dot.style().polish(self.lbl_dot)
        self.lbl_status.setText(t("status.connected", port=port, baud=baud))
        self._update_title(f"[{port} @ {baud}]")

        for w in (self.cb_port, self.cmb_baud, self.btn_refresh, self.btn_add_baud):
            w.setEnabled(False)

    def _disconnect(self) -> None:
        if self.send_timer.isActive():
            self.send_timer.stop()
            self._show_options["timer_enabled"] = False

        # 断开前先把行缓冲里残留的数据带时间戳输出，避免数据丢失
        self._flush_rx_buffer()

        if self.reader:
            self.reader.stop()
            self.reader = None
        if self.ser:
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None

        self.btn_connect.setText(t("btn.open_serial"))
        self.btn_connect.setObjectName("primary")
        self.btn_connect.style().unpolish(self.btn_connect)
        self.btn_connect.style().polish(self.btn_connect)

        self.lbl_dot.setObjectName("statusDotDisconnected")
        self.lbl_dot.style().unpolish(self.lbl_dot)
        self.lbl_dot.style().polish(self.lbl_dot)
        self.lbl_status.setText(t("status.disconnected"))
        self._update_title()

        for w in (self.cb_port, self.cmb_baud, self.btn_refresh, self.btn_add_baud):
            w.setEnabled(True)
        if self.cb_port.count() == 1 and self.cb_port.itemText(0) == t("msg.port_not_detected"):
            self.cb_port.setEnabled(False)

    def _format_timestamp(self) -> str:
        """根据用户选择的格式生成时间戳字符串。"""
        idx = self._show_options.get("ts_format_idx", 2)
        if idx < 0 or idx >= len(TS_FORMATS):
            idx = 2
        fmt = TS_FORMATS[idx][1]
        now = datetime.now()
        if fmt == "UNIX_MS":
            return str(int(now.timestamp() * 1000))
        s = now.strftime(fmt)
        if "%f" in fmt:
            s = s[:-3]
        return s

    def _on_data_received(self, data: bytes) -> None:
        """串口数据到达回调（信号槽，由 SerialReadWorker 触发）。

        难点说明：本函数是整个程序的"数据热路径"，必须高效且健壮。
            1. 暂停接收：写入后台环形缓冲（超阈值丢最旧），不刷新 UI，避免冻结
            2. HEX 模式：整段直出，因为 HEX 没有"行"概念，按 \n 拆反而更乱
            3. ASCII 模式：用 _rx_line_buffer 做"行缓冲"，等收到 \n 才整行打时间戳
               —— 否则设备一次性吐 5 行，会被 5 个独立片段误打 5 个时间戳
            4. 不完整行的兜底：超过 1 秒没有 \n 或缓冲超 512 字节，则强制吐出
            5. 实时日志：在暂停判断之前就落盘（用户约定：暂停时日志照写）
        """
        self._rx_bytes += len(data)
        self._update_counter()

        # —— 实时日志：原始字节级别记录，不受暂停/HEX/过滤影响 ——
        # 设计折衷：统一按 UTF-8 解码写入（latin-1 兜底），保证文本可读
        #   若用户需要原始字节（HEX/bin），可以通过"保存日志"二次导出
        if self._live_log_fp is not None:
            try:
                raw_text = data.decode("utf-8", errors="replace")
            except Exception:
                raw_text = data.decode("latin-1", errors="replace")
            self._write_live_log(raw_text)

        # —— 暂停接收：数据进入后台缓冲，不写 UI；超过阈值丢弃最旧的字节 ——
        if self._rx_paused:
            self._rx_paused_buffer.extend(data)
            self._rx_paused_bytes += len(data)
            # 环形缓冲：超出 RX_PAUSE_BUFFER_MAX 时丢掉最旧部分（FIFO 头部切除）
            overflow = len(self._rx_paused_buffer) - RX_PAUSE_BUFFER_MAX
            if overflow > 0:
                del self._rx_paused_buffer[:overflow]
            self._update_pause_label()
            return

        show_ts = self._show_options["timestamp"]
        hex_mode = self._show_options["hex_recv"]
        autoscroll = self._show_options["autoscroll"]

        # HEX 模式：直接整段输出（不按行拆，HEX 数据本身没有"行"概念）
        if hex_mode:
            text = " ".join(f"{b:02X}" for b in data)
            line = f"[{self._format_timestamp()}] «  {text}\n" if show_ts else text
            self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)
            self.txt_recv.insertPlainText(line)
            if autoscroll:
                self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)
            return

        # ASCII 模式：行缓冲 + 逐行打时间戳，避免设备一次吐多行只打一次时间戳
        self._rx_line_buffer.extend(data)
        out_chunks: list[str] = []
        while True:
            idx = self._rx_line_buffer.find(b"\n")
            if idx < 0:
                break
            raw_line = bytes(self._rx_line_buffer[:idx + 1])
            del self._rx_line_buffer[:idx + 1]
            try:
                line_text = raw_line.decode("utf-8", errors="replace")
            except Exception:
                line_text = raw_line.decode("latin-1", errors="replace")
            line_text = line_text.rstrip("\r\n")
            if show_ts:
                out_chunks.append(f"[{self._format_timestamp()}] «  {line_text}\n")
            else:
                out_chunks.append(line_text + "\n")

        # 输出完整行
        if out_chunks:
            self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)
            self.txt_recv.insertPlainText("".join(out_chunks))

        # 残留的不完整行：超过 1 秒未补全则强制输出，避免持续无换行的数据无显示
        if self._rx_line_buffer:
            try:
                pending = bytes(self._rx_line_buffer).decode("utf-8", errors="replace")
            except Exception:
                pending = bytes(self._rx_line_buffer).decode("latin-1", errors="replace")
            # 长度超过 512 字节也强制吐出，防止内存堆积
            if len(self._rx_line_buffer) > 512:
                prefix = f"[{self._format_timestamp()}] «  " if show_ts else ""
                self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)
                self.txt_recv.insertPlainText(prefix + pending + "\n")
                self._rx_line_buffer.clear()

        if autoscroll:
            self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)

    def _flush_rx_buffer(self) -> None:
        """超时刷新：兼容无换行符设备（如传感器持续输出流）"""
        if not self._rx_line_buffer:
            return
        if self._show_options["hex_recv"]:
            self._rx_line_buffer.clear()
            return
        try:
            pending = bytes(self._rx_line_buffer).decode("utf-8", errors="replace")
        except Exception:
            pending = bytes(self._rx_line_buffer).decode("latin-1", errors="replace")
        self._rx_line_buffer.clear()
        prefix = f"[{self._format_timestamp()}] «  " if self._show_options["timestamp"] else ""
        self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)
        self.txt_recv.insertPlainText(prefix + pending + "\n")
        if self._show_options["autoscroll"]:
            self.txt_recv.moveCursor(QTextCursor.MoveOperation.End)

    # ---------------------------------------------------------------- 暂停/恢复接收
    def _toggle_rx_pause(self) -> None:
        """切换接收暂停状态。暂停时来自串口的数据进入后台缓冲，UI 不刷新；
        恢复时把缓冲一次性灌回 _on_data_received 走正常解析路径。
        """
        if not self._rx_paused:
            self._rx_paused = True
            self._rx_paused_buffer.clear()
            self._rx_paused_bytes = 0
            self.btn_pause.setText(t("btn.pause_recv_resume"))
            self._update_pause_label()
        else:
            self._rx_paused = False
            self.btn_pause.setText(t("btn.pause_recv"))
            buffered = bytes(self._rx_paused_buffer)
            self._rx_paused_buffer.clear()
            received = self._rx_paused_bytes
            self._rx_paused_bytes = 0
            # 状态条提示并清除暂停统计文字
            self._update_pause_label()
            if buffered:
                # 注意：再次进入 _on_data_received 时 _rx_paused 已是 False，
                # 会按正常路径输出（HEX 或行缓冲）。这里把 _rx_bytes 先回退，
                # 避免重复累加（_on_data_received 会再次累加一次）
                self._rx_bytes -= len(buffered)
                self._on_data_received(buffered)
            if received:
                self._append_status_msg(t("msg.resumed", n=received))

    def _update_pause_label(self) -> None:
        """状态条上同步显示暂停字节数；恢复后回到正常连接状态文本。"""
        if not hasattr(self, "lbl_status"):
            return
        if self._rx_paused:
            self.lbl_status.setText(
                t("status.paused", n=len(self._rx_paused_buffer))
            )
            return
        # 非暂停：根据连接状态恢复显示
        if self.ser and self.ser.is_open:
            try:
                self.lbl_status.setText(
                    t("status.connected", port=self.ser.port, baud=self.ser.baudrate)
                )
            except Exception:
                self.lbl_status.setText(t("status.connected_short"))
        else:
            self.lbl_status.setText(t("status.disconnected"))

    def _append_status_msg(self, msg: str) -> None:
        """状态条临时提示，3 秒后回到默认。"""
        if not hasattr(self, "lbl_status"):
            return
        self.lbl_status.setText(msg)
        QTimer.singleShot(3000, lambda: self._update_pause_label())

    def _on_serial_error(self, msg: str) -> None:
        QMessageBox.critical(self, t("msg.serial_error_title"), msg)
        self._disconnect()

    def _on_send_clicked(self) -> None:
        if not (self.ser and self.ser.is_open):
            QMessageBox.information(self, t("common.info"), t("msg.no_open_body"))
            return
        self._send_now()

    def _send_now(self) -> None:
        text = self.txt_send.toPlainText()
        if not text:
            return
        try:
            if self._show_options["hex_send"]:
                cleaned = text.replace(",", " ").replace("\n", " ").strip()
                parts = [p for p in cleaned.split(" ") if p]
                data = bytes(int(p, 16) for p in parts)
            else:
                data = text.encode("utf-8")
                if self._show_options["newline"]:
                    data += b"\r\n"
            self.ser.write(data)
            self._tx_bytes += len(data)
            self._update_counter()

            if self._show_options["timestamp"]:
                ts = self._format_timestamp()
                preview = " ".join(f"{b:02X}" for b in data) if self._show_options["hex_send"] \
                    else data.decode("utf-8", errors="replace").rstrip("\r\n")
                self.txt_recv.appendPlainText(f"[{ts}] »  {preview}")
        except ValueError:
            QMessageBox.warning(self, t("msg.qcmd_format_title"), t("msg.hex_invalid_body"))
        except serial.SerialException as e:
            QMessageBox.critical(self, t("msg.send_failed_title"), str(e))
            self._disconnect()

    def _toggle_timed_send(self, on: bool) -> None:
        if on:
            if not (self.ser and self.ser.is_open):
                QMessageBox.information(self, t("common.info"), t("msg.no_open_body"))
                self._show_options["timer_enabled"] = False
                return
            self.send_timer.start(self._show_options["timer_interval"])
        else:
            self.send_timer.stop()
        self._show_options["timer_enabled"] = on

    def _timed_send(self) -> None:
        if self.ser and self.ser.is_open:
            self._send_now()
            interval = self._show_options["timer_interval"]
            if self.send_timer.interval() != interval:
                self.send_timer.setInterval(interval)

    def _update_counter(self) -> None:
        self.lbl_counter.setText(t("status.counter", rx=self._rx_bytes, tx=self._tx_bytes))

    # ---------------------------------------------------------------- 日志标记功能
    def _show_marker_menu(self) -> None:
        """弹出 🏷 标记下拉菜单：预设快速插入 + 自定义 + 管理 + 历史跳转。"""
        menu = QMenu(self)

        if self.marker_presets:
            for preset in self.marker_presets:
                name = preset.get("name", "")
                color = preset.get("color", "#FFEB3B")
                act = QAction(self._marker_icon(color), name, self)
                act.triggered.connect(
                    lambda _checked=False, n=name, c=color: self._insert_marker(n, c)
                )
                menu.addAction(act)
            menu.addSeparator()

        act_custom = QAction(t("btn.custom_marker"), self)
        act_custom.triggered.connect(self._insert_custom_marker)
        menu.addAction(act_custom)

        act_manage = QAction(t("btn.manage_presets"), self)
        act_manage.triggered.connect(self._manage_marker_presets)
        menu.addAction(act_manage)

        menu.addSeparator()
        act_history = QAction(t("btn.session_markers", n=len(self.marker_history)), self)
        act_history.setEnabled(bool(self.marker_history))
        act_history.triggered.connect(self._show_marker_history)
        menu.addAction(act_history)

        menu.exec(self.btn_marker.mapToGlobal(
            self.btn_marker.rect().bottomLeft()
        ))

    def _marker_icon(self, color_hex: str) -> QIcon:
        """根据颜色生成一个 14×14 的色块小图标，用于菜单项前缀。"""
        from PyQt6.QtGui import QPixmap, QPainter
        pm = QPixmap(14, 14)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#8E8E93"))
        p.setBrush(QColor(color_hex))
        p.drawRoundedRect(1, 1, 12, 12, 3, 3)
        p.end()
        return QIcon(pm)

    def _insert_marker(self, name: str, color_hex: str) -> None:
        """向接收区末尾插入一条带色横幅标记行，并登记到历史。

        实现要点：
            - 用 QTextBlockFormat.setBackground 让整行（文本块）呈现色带
            - 前景色根据背景亮度自动选黑/白，保证对比度
            - 插入后把块格式重置回默认，避免后续接收行也被染色
            - 记录 block_number，方便"历史跳转"功能定位光标
        """
        ts = self._format_timestamp()
        text = f"━━━━━━━ 【{name}】 {ts} ━━━━━━━"

        cursor = self.txt_recv.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)

        # 如果当前行不是空行，先换行再插入，保证标记独占一行
        if cursor.block().text():
            cursor.insertBlock()

        bg = QColor(color_hex)
        fg = QColor("#000000") if self._is_light_color(bg) else QColor("#FFFFFF")

        block_fmt = QTextBlockFormat()
        block_fmt.setBackground(bg)
        char_fmt = QTextCharFormat()
        char_fmt.setForeground(fg)
        char_fmt.setFontWeight(QFont.Weight.Bold)

        cursor.setBlockFormat(block_fmt)
        cursor.setCharFormat(char_fmt)
        cursor.insertText(text)

        # 追加一个干净的新行，把后续接收恢复为默认样式
        cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())

        self.txt_recv.setTextCursor(cursor)
        self.txt_recv.ensureCursorVisible()

        # 登记历史（记录标记文本所在的块号）
        block_num = cursor.block().blockNumber() - 1
        self.marker_history.append({
            "name": name,
            "color": color_hex,
            "ts": ts,
            "block_num": block_num,
        })
        self.lbl_status.setText(t("status.marker_inserted", name=name, ts=ts))

    @staticmethod
    def _is_light_color(c: QColor) -> bool:
        """按 W3C 亮度公式判断是否浅色：Y = 0.299R + 0.587G + 0.114B。"""
        y = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return y >= 160

    def _insert_custom_marker(self) -> None:
        """弹出"自定义标记"输入框：输入名称 → 选颜色 → 选是否加入预设 → 插入。"""
        name, ok = QInputDialog.getText(self, t("dlg.marker.custom_title"), t("dlg.marker.custom_label"))
        if not ok:
            return
        name = name.strip()
        if not name:
            QMessageBox.information(self, t("common.info"), t("dlg.marker.empty_body"))
            return

        color = QColorDialog.getColor(QColor("#FFEB3B"), self, t("dlg.marker.color_title"))
        if not color.isValid():
            return
        color_hex = color.name()

        ret = QMessageBox.question(
            self, t("dlg.marker.save_preset_title"),
            t("dlg.marker.save_preset_body", name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ret == QMessageBox.StandardButton.Yes:
            self.marker_presets.append({"name": name, "color": color_hex})
            self._save_marker_presets()

        self._insert_marker(name, color_hex)

    def _manage_marker_presets(self) -> None:
        """预设管理对话框：增 / 删 / 改 / 调颜色。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.marker.mgr_title"))
        dlg.resize(460, 360)

        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(8)

        lbl = QLabel(t("dlg.marker.mgr_intro"))
        lbl.setObjectName("muted")
        layout.addWidget(lbl)

        lst = QListWidget()
        lst.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        layout.addWidget(lst, 1)

        def _reload():
            lst.clear()
            for pst in self.marker_presets:
                item = QListWidgetItem(
                    self._marker_icon(pst["color"]),
                    f"{pst['name']}    {pst['color']}"
                )
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setData(Qt.ItemDataRole.UserRole, pst)
                lst.addItem(item)

        _reload()

        # —— 操作按钮区 ——
        btn_row = QHBoxLayout()
        btn_add = QPushButton(t("btn.add_plus"))
        btn_del = QPushButton(t("btn.del"))
        btn_color = QPushButton(t("btn.color_picker"))
        btn_up = QPushButton(t("btn.move_up_arrow"))
        btn_down = QPushButton(t("btn.move_down_arrow"))
        for b in (btn_add, btn_del, btn_color, btn_up, btn_down):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        def _cur_index() -> int:
            return lst.currentRow()

        def _do_add():
            name, ok = QInputDialog.getText(dlg, t("dlg.marker.add_title"), t("dlg.marker.add_label"))
            if not ok or not name.strip():
                return
            color = QColorDialog.getColor(QColor("#FFEB3B"), dlg, t("dlg.marker.color_pick_title"))
            if not color.isValid():
                return
            self.marker_presets.append({"name": name.strip(), "color": color.name()})
            _reload()

        def _do_del():
            idx = _cur_index()
            if idx < 0:
                return
            del self.marker_presets[idx]
            _reload()

        def _do_color():
            idx = _cur_index()
            if idx < 0:
                return
            cur = QColor(self.marker_presets[idx]["color"])
            color = QColorDialog.getColor(cur, dlg, t("dlg.marker.color_pick_title"))
            if not color.isValid():
                return
            self.marker_presets[idx]["color"] = color.name()
            _reload()
            lst.setCurrentRow(idx)

        def _do_up():
            idx = _cur_index()
            if idx <= 0:
                return
            self.marker_presets[idx - 1], self.marker_presets[idx] = \
                self.marker_presets[idx], self.marker_presets[idx - 1]
            _reload()
            lst.setCurrentRow(idx - 1)

        def _do_down():
            idx = _cur_index()
            if idx < 0 or idx >= len(self.marker_presets) - 1:
                return
            self.marker_presets[idx + 1], self.marker_presets[idx] = \
                self.marker_presets[idx], self.marker_presets[idx + 1]
            _reload()
            lst.setCurrentRow(idx + 1)

        btn_add.clicked.connect(_do_add)
        btn_del.clicked.connect(_do_del)
        btn_color.clicked.connect(_do_color)
        btn_up.clicked.connect(_do_up)
        btn_down.clicked.connect(_do_down)

        def _item_changed(item: QListWidgetItem):
            # 双击改名后：从显示文本里解析新名字（取首段 "<name>    <color>"）
            idx = lst.row(item)
            if idx < 0 or idx >= len(self.marker_presets):
                return
            text = item.text().strip()
            # 以两个及以上空格分割，只取第一段作为新名字
            parts = text.split("    ", 1)
            new_name = parts[0].strip()
            if new_name:
                self.marker_presets[idx]["name"] = new_name
        lst.itemChanged.connect(_item_changed)

        box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        layout.addWidget(box)

        def _accept():
            self._save_marker_presets()
            dlg.accept()
        box.accepted.connect(_accept)
        box.rejected.connect(dlg.reject)

        dlg.exec()

    def _show_marker_history(self) -> None:
        """本次会话标记历史：列表 + 双击跳转到接收区对应位置。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(t("dlg.marker.history_title"))
        dlg.resize(520, 380)
        layout = QVBoxLayout(dlg)
        layout.setContentsMargins(14, 14, 14, 14)

        lbl = QLabel(t("dlg.marker.history_intro"))
        lbl.setObjectName("muted")
        layout.addWidget(lbl)

        lst = QListWidget()
        for i, m in enumerate(self.marker_history, 1):
            item = QListWidgetItem(
                self._marker_icon(m["color"]),
                f"{i:>3}.  【{m['name']}】  {m['ts']}"
            )
            item.setData(Qt.ItemDataRole.UserRole, m)
            lst.addItem(item)
        layout.addWidget(lst, 1)

        def _jump(item: QListWidgetItem):
            m = item.data(Qt.ItemDataRole.UserRole)
            if not m:
                return
            doc = self.txt_recv.document()
            block = doc.findBlockByNumber(m["block_num"])
            if block.isValid():
                cursor = QTextCursor(block)
                self.txt_recv.setTextCursor(cursor)
                self.txt_recv.ensureCursorVisible()
        lst.itemDoubleClicked.connect(_jump)

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(dlg.reject)
        box.accepted.connect(dlg.accept)
        layout.addWidget(box)
        dlg.exec()

    def _save_log(self) -> None:
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"serial_log_{ts}.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, t("dlg.save_log.title"), default_name,
            t("dlg.save_log.filter")
        )
        if path:
            try:
                Path(path).write_text(self.txt_recv.toPlainText(), encoding="utf-8")
                self.lbl_status.setText(t("status.saved", name=Path(path).name))
            except OSError as e:
                QMessageBox.critical(self, t("msg.save_failed_title"), str(e))

    def closeEvent(self, event) -> None:
        self._disconnect()
        # 关闭实时日志文件句柄，避免进程退出后文件锁残留
        self._stop_live_log()
        event.accept()
