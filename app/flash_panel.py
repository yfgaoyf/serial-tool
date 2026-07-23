"""固件烧录面板（PyQt6 版）。

移植自 ``dldtool_menu_gui.py``（Tkinter），适配到串口工具的
Tab 架构中。保持完整业务语义：

- COM 口 / 波特率 / 工程根目录 / Firmware Targets / 地址覆盖 /
  MAC 工厂信息 / --erase-chip / --reboot
- 调用 ``dldtool.exe``，实时解析 stdout，
  根据 "BURN START / BURN DATA" 事件驱动字节级进度条
- 配置持久化到 ``dldtool-menu-gui.json``（沿用原 bat/Tk 的配置）

设计要点：
    - 烧录是一个长耗时子进程任务，必须放进 ``QThread``，
      否则主线程事件循环阻塞会让整个串口工具 UI 卡死
    - 子线程只做 ``subprocess.Popen`` + 逐行读 stdout，
      通过信号把 log 和进度抛回主线程
    - 为了与串口工具"共存"，烧录前会回调 shell 让所有串口 Tab
      释放它们占用的 COM 口
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal, QObject
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout,
    QLabel, QPushButton, QComboBox, QLineEdit, QCheckBox, QGroupBox,
    QPlainTextEdit, QProgressBar, QFileDialog, QMessageBox, QScrollArea,
    QFrame, QSizePolicy, QDialog, QDialogButtonBox,
)

from .i18n import t
from .utils import make_card


def _app_dir() -> Path:
    """应用根目录（exe 所在目录 / 开发态的 serial-tool 根）。

    PyInstaller 单文件模式下 ``sys.executable`` 是 exe 本体，
    其父目录就是用户放置可执行文件的目录；开发环境回退到 serial-tool 根。
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _tools_dir() -> Path:
    """``dldtool.exe`` / ``programmer1700_dual.bin`` 的寻址目录。

    查找优先级（高→低）：
        1. 可执行文件同目录下的 ``tools/``  —— 用户放置的"外置工具"
        2. PyInstaller 单文件模式下的 ``_MEIPASS/tools``  —— 被打包进 exe 的内置工具
        3. 应用根目录下的 ``tools/``  —— 开发态 / 内置回退
    这样允许用户通过替换 exe 同目录 ``tools/dldtool.exe`` 来升级烧录工具，
    而不需要重新打包整个程序。
    """
    app = _app_dir()
    candidates = [app / "tools"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "tools")
    # 开发环境（非 frozen）：_app_dir() 已是 serial-tool 根，candidates[0] 就是它
    for c in candidates:
        if (c / "dldtool.exe").exists():
            return c
    # 一个都没找到：返回第一个候选，后续 _validate 时会提示缺失
    return candidates[0]


SCRIPT_DIR = _app_dir()
TOOLS_DIR = _tools_dir()
CONFIG_FILE = SCRIPT_DIR / "dldtool-menu-gui.json"
DLDTOOL = TOOLS_DIR / "dldtool.exe"
PROGRAMMER_BIN = TOOLS_DIR / "programmer1700_dual.bin"
DEFAULT_UART_RATE = "2000000"
UART_RATE_PRESETS = ["115200", "921600", "1500000", "2000000", "3000000", "6000000"]

PROGRESS_RE = re.compile(r"(?<!\d)(\d{1,3})\s*%")
BURN_START_RE = re.compile(
    r"BURN\s+START[^\n]*?\blen\s*=\s*(\d+)", re.IGNORECASE)
BURN_DATA_RE = re.compile(
    r"BURN\s+DATA[^\n]*?\bsec_seq\s*=\s*(\d+)[^\n]*?\bsec_len\s*=\s*(\d+)",
    re.IGNORECASE)


DEFAULT_FACTORY_INFO = {
    "btaddr": "62601F040E66",
    "bleaddr": "62601F040E65",
    "blename": "LN_S-LE",
    "btname": "LN_S",
    "btcalib": "127",
}

TARGETS = [
    ("ALL",         "flash.target.all"),
    ("M55C0",       "flash.target.m55c0"),
    ("M55C1",       "flash.target.m55c1"),
    ("M33C0",       "flash.target.m33c0"),
    ("HIFI4",       "flash.target.hifi4"),
    ("JSON",        "flash.target.json"),
    ("DLL",         "flash.target.dll"),
    ("BOOTLOADER",  "flash.target.bootloader"),
    ("OTA",         "flash.target.ota"),
    ("NOAPP_TEST",  "flash.target.noapp"),
    ("FACTORY",     "flash.target.factory"),
]

DEFAULT_PATHS = {
    "BL_FW":    r"rtos\nuttx\nuttx_bl.bin",
    "OTA_FW":   r"rtos\nuttx\nuttx_ota.bin",
    "AP_FW":    r"rtos\nuttx\nuttx_ap.bin",
    "APC1_FW":  r"rtos\nuttx\nuttx_apc1.bin",
    "BTH_FW":   r"rtos\nuttx\nuttx_bth.bin",
    "HIFI4_FW": r"prebuild\prj_0006\nuttx_audio_2800bp_mars.bin",
    "JSON_FILE": r"framework\services\multimedia\smf\projects\nuttx_1700_pri_0006\json\smf.json",
    "VAD_DLL":  r"framework\services\out\nx_bestbsp_bth\dll\pil_algo_vad_demo\pil_algo_vad_demo.dll",
    "UP_DLL":   r"prebuild\pil_algo_up_demo.dll",
    "NOAPP_FW": r"framework\services\out\noapp_test\noapp_test.bin",
}

ADDR_FIELDS = [
    ("HIFI4",    "HIFI4 firmware",  "0x30E10000", True),
    ("M55_JSON", "M55 SMF JSON",    "0x30FD0000", True),
    ("M33_JSON", "M33 SMF JSON",    "0x282FB000", False),
    ("VAD",      "VAD DLL",         "0x2830B000", False),
    ("UP_DLL",   "Algo UP DLL",     "0x30FA9000", True),
]
DEFAULT_ADDRS = {k: v for k, _l, v, _a in ADDR_FIELDS}

DEFAULT_CONFIG = {
    "com_port": "",
    "project_root": str(SCRIPT_DIR.parent),
    "targets": ["ALL"],
    "program_mac": True,
    "erase_chip": False,
    "auto_reboot": False,
    "uart_rate": DEFAULT_UART_RATE,
    "factory_info": DEFAULT_FACTORY_INFO.copy(),
    "addresses": DEFAULT_ADDRS.copy(),
    "paths": DEFAULT_PATHS.copy(),
}


# ----------------------------- 工具函数 -----------------------------


def scan_com_ports():
    """读取 HKLM\\HARDWARE\\DEVICEMAP\\SERIALCOMM 下的所有 COM 口。"""
    ports = []
    if os.name != "nt":
        return ports
    try:
        import winreg
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"HARDWARE\DEVICEMAP\SERIALCOMM")
        i = 0
        while True:
            try:
                _, val, _ = winreg.EnumValue(key, i)
                ports.append(val)
                i += 1
            except OSError:
                break
        winreg.CloseKey(key)
    except OSError:
        pass
    ports.sort(key=lambda p: int("".join(ch for ch in p if ch.isdigit()) or 0))
    return ports


def load_config():
    if CONFIG_FILE.exists():
        try:
            with CONFIG_FILE.open("r", encoding="utf-8") as fp:
                data = json.load(fp)
            merged = json.loads(json.dumps(DEFAULT_CONFIG))
            merged.update(data)
            fi = DEFAULT_FACTORY_INFO.copy()
            fi.update(data.get("factory_info", {}) or {})
            merged["factory_info"] = fi
            ad = DEFAULT_ADDRS.copy()
            ad.update(data.get("addresses", {}) or {})
            merged["addresses"] = ad
            return merged
        except (OSError, json.JSONDecodeError):
            pass
    return json.loads(json.dumps(DEFAULT_CONFIG))


def save_config(cfg):
    try:
        with CONFIG_FILE.open("w", encoding="utf-8") as fp:
            json.dump(cfg, fp, indent=2, ensure_ascii=False)
    except OSError as exc:
        raise RuntimeError(f"保存配置失败: {exc}")


def check_alignment(addr_hex: str) -> bool:
    try:
        return (int(addr_hex, 16) & 0x7) == 0
    except ValueError:
        return False


# ----------------------------- 后台烧录线程 -----------------------------


class FlashWorker(QThread):
    """负责依次执行 cmds，并通过信号汇报 log / 进度 / 结束。"""

    log_line = pyqtSignal(str)
    progress_update = pyqtSignal(float, str)   # (overall_pct, status_text)
    step_started = pyqtSignal(int, int, str)   # (idx, total, target)
    finished_all = pyqtSignal(int)             # last return code
    failed = pyqtSignal(int, str, int)         # (idx, target, rc)

    def __init__(self, cmds, script_dir: Path):
        super().__init__()
        self._cmds = cmds
        self._script_dir = script_dir
        self._proc: Optional[subprocess.Popen] = None
        self._proc_lock = threading.Lock()
        self._stop_requested = False

        self._cur_step_idx = 0
        self._cur_step_total = len(cmds)
        self._cur_step_name = ""
        self._last_inner_pct = 0
        self._cur_bin_total_bytes = 0
        self._cur_bin_sent_bytes = 0
        self._step_weight_prefix = [0.0]

    def request_stop(self):
        self._stop_requested = True
        with self._proc_lock:
            p = self._proc
        if p and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    def _collect_step_bytes(self, cmd) -> int:
        total = 0
        for tok in cmd:
            if not isinstance(tok, str):
                continue
            low = tok.lower()
            if not (low.endswith(".bin") or low.endswith(".dll")
                    or low.endswith(".json") or low.endswith(".elf")
                    or low.endswith(".img")):
                continue
            if os.path.isfile(tok):
                try:
                    total += os.path.getsize(tok)
                except OSError:
                    pass
        return total

    def _build_step_weights(self, cmds):
        n = len(cmds)
        if n <= 0:
            self._step_weight_prefix = [0.0]
            return
        sizes = [max(1, self._collect_step_bytes(cmd)) for _t, cmd in cmds]
        total = float(sum(sizes))
        if total <= 0.0:
            weights = [1.0 / n] * n
        else:
            weights = [s / total for s in sizes]
        prefix = [0.0]
        acc = 0.0
        for w in weights:
            acc += w
            prefix.append(acc)
        prefix[-1] = 1.0
        self._step_weight_prefix = prefix

    def _overall_from_inner(self, inner_pct: int) -> float:
        idx = self._cur_step_idx
        total = self._cur_step_total
        if total > 0 and len(self._step_weight_prefix) == total + 1:
            base = self._step_weight_prefix[idx] * 100.0
            slice_w = (self._step_weight_prefix[idx + 1]
                       - self._step_weight_prefix[idx]) * 100.0
        elif total > 0:
            slice_w = 100.0 / total
            base = idx * slice_w
        else:
            return 0.0
        return base + (inner_pct / 100.0) * slice_w

    def _handle_burn_lines(self, line: str) -> bool:
        m = BURN_START_RE.search(line)
        if m:
            try:
                self._cur_bin_total_bytes = int(m.group(1))
            except ValueError:
                self._cur_bin_total_bytes = 0
            self._cur_bin_sent_bytes = 0
            return True
        m = BURN_DATA_RE.search(line)
        if m:
            try:
                seq = int(m.group(1))
                sec_len = int(m.group(2))
            except ValueError:
                return True
            sent = (seq + 1) * sec_len
            if sent > self._cur_bin_sent_bytes:
                self._cur_bin_sent_bytes = sent
            if self._cur_bin_total_bytes > 0:
                ratio = min(1.0, self._cur_bin_sent_bytes
                            / float(self._cur_bin_total_bytes))
                inner_pct = int(ratio * 100.0)
                if inner_pct < self._last_inner_pct:
                    inner_pct = self._last_inner_pct
                self._last_inner_pct = inner_pct
                overall = self._overall_from_inner(inner_pct)
                text = ("Step %d/%d: %s ... %d%% (%d/%d KB)"
                        % (self._cur_step_idx + 1,
                           self._cur_step_total,
                           self._cur_step_name,
                           inner_pct,
                           self._cur_bin_sent_bytes // 1024,
                           self._cur_bin_total_bytes // 1024))
                self.progress_update.emit(overall, text)
            return True
        return False

    def _handle_progress_line(self, line: str):
        if self._cur_step_total <= 0:
            return
        matches = PROGRESS_RE.findall(line)
        if not matches:
            return
        candidates = []
        for m in matches:
            try:
                v = int(m)
            except ValueError:
                continue
            if 0 <= v <= 100:
                candidates.append(v)
        if not candidates:
            return
        inner = candidates[-1]
        if inner < self._last_inner_pct:
            return
        self._last_inner_pct = inner
        overall = self._overall_from_inner(inner)
        text = ("Step %d/%d: %s ... %d%%"
                % (self._cur_step_idx + 1, self._cur_step_total,
                   self._cur_step_name, inner))
        self.progress_update.emit(overall, text)

    def _spawn(self, cmd) -> int:
        try:
            with self._proc_lock:
                self._proc = subprocess.Popen(
                    cmd,
                    cwd=str(self._script_dir),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    bufsize=1,
                    universal_newlines=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                if self._stop_requested:
                    break
                line = line.rstrip("\r\n")
                self.log_line.emit(line)
                if not self._handle_burn_lines(line):
                    self._handle_progress_line(line)
            self._proc.wait()
            rc = self._proc.returncode
        except OSError as exc:
            self.log_line.emit(f"[error] 启动失败: {exc}")
            rc = -1
        finally:
            with self._proc_lock:
                self._proc = None
        return rc

    def run(self):
        self._build_step_weights(self._cmds)
        total = len(self._cmds)
        last_rc = 0
        for idx, (target, cmd) in enumerate(self._cmds):
            if self._stop_requested:
                break
            self._cur_step_idx = idx
            self._cur_step_name = target
            self._last_inner_pct = 0
            self._cur_bin_total_bytes = 0
            self._cur_bin_sent_bytes = 0

            start_pct = (self._step_weight_prefix[idx] * 100.0
                         if len(self._step_weight_prefix) == total + 1
                         else (idx / total) * 100.0)
            self.progress_update.emit(
                start_pct,
                f"Step {idx+1}/{total}: {target} ... 等待设备")
            self.step_started.emit(idx, total, target)
            self.log_line.emit("")
            self.log_line.emit(
                f"==== [{idx+1}/{total}] 烧录目标: {target} ====")
            self.log_line.emit("CMD: " + " ".join(
                (f'"{x}"' if " " in x else x) for x in cmd))

            rc = self._spawn(cmd)
            last_rc = rc
            self.log_line.emit(f"---- rc={rc} ----")
            done_pct = (self._step_weight_prefix[idx + 1] * 100.0
                        if len(self._step_weight_prefix) == total + 1
                        else ((idx + 1) / total) * 100.0)
            if rc != 0:
                self.progress_update.emit(
                    done_pct,
                    f"Step {idx+1}/{total}: {target} FAILED (rc={rc})")
                self.failed.emit(idx, target, rc)
                self.finished_all.emit(rc)
                return
            self.progress_update.emit(
                done_pct,
                f"Step {idx+1}/{total}: {target} OK")
        self.finished_all.emit(last_rc)


# ----------------------------- 烧录面板 -----------------------------


class FlashToolPanel(QWidget):
    """作为一个 Tab 嵌入主窗口的烧录面板。"""

    # 烧录开始前，通知 Shell 释放所有串口连接
    request_release_port = pyqtSignal(str)   # 参数：COM 口字符串，如 'COM4'

    def __init__(self, release_port_cb: Optional[Callable[[str], None]] = None,
                 parent=None):
        """release_port_cb: Shell 传入的回调，用于释放占用该 COM 的串口 Tab。"""
        super().__init__(parent)
        self._release_port_cb = release_port_cb
        self._worker: Optional[FlashWorker] = None
        self.cfg = load_config()

        self._build_ui()
        self._refresh_ports()
        self._apply_config_to_ui(self.cfg)

    # --------------- UI 构造 ---------------

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(10)

        # 顶部：串口 + 波特率 + 工程根
        top_card = make_card()
        top_lay = QVBoxLayout(top_card)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("COM:"))
        self.cb_port = QComboBox()
        self.cb_port.setEditable(True)
        self.cb_port.setMinimumWidth(120)
        row1.addWidget(self.cb_port)
        self.btn_rescan = QPushButton(t("flash.btn.refresh"))
        self.btn_rescan.clicked.connect(self._refresh_ports)
        row1.addWidget(self.btn_rescan)

        row1.addSpacing(18)
        row1.addWidget(QLabel(t("flash.label.baud")))
        self.cb_rate = QComboBox()
        self.cb_rate.setEditable(True)
        self.cb_rate.addItems(UART_RATE_PRESETS)
        self.cb_rate.setMinimumWidth(120)
        row1.addWidget(self.cb_rate)
        row1.addWidget(QLabel("(--pgm-rate)"))
        row1.addStretch(1)
        top_lay.addLayout(row1)

        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Project Root:"))
        self.ed_prj = QLineEdit()
        row2.addWidget(self.ed_prj, 1)
        self.btn_browse = QPushButton(t("flash.btn.browse"))
        self.btn_browse.clicked.connect(self._on_browse_project)
        row2.addWidget(self.btn_browse)
        top_lay.addLayout(row2)

        root.addWidget(top_card)

        # —— 先构造五个配置 GroupBox，但不放入主界面 —— 
        # 这些 widget 会在"配置"对话框打开时被临时 re-parent 进对话框；
        # 关闭后回到一个隐藏的 holder 容器，保留所有字段值，供 _collect_cfg / _validate 使用。
        self._grp_targets = self._build_targets_group()
        self._grp_paths = self._build_paths_group()
        self._grp_options = self._build_options_group()
        self._grp_addresses = self._build_addresses_group()
        self._grp_factory = self._build_factory_group()

        # 隐藏的 holder：不可见，仅用于让这些 QGroupBox 保有一个合法的父对象，
        # 以便信号槽生命周期正常；对话框关闭后把它们放回这里。
        self._cfg_holder = QWidget(self)
        self._cfg_holder.setVisible(False)
        _holder_lay = QVBoxLayout(self._cfg_holder)
        _holder_lay.setContentsMargins(0, 0, 0, 0)
        for _g in (self._grp_targets, self._grp_paths, self._grp_options,
                   self._grp_addresses, self._grp_factory):
            _holder_lay.addWidget(_g)

        # 底部：操作按钮 + 进度条 + 日志
        btn_row = QHBoxLayout()
        self.btn_program = QPushButton(t("flash.btn.program"))
        self.btn_program.setObjectName("primary")
        self.btn_program.clicked.connect(self._on_program)
        btn_row.addWidget(self.btn_program)

        self.btn_stop = QPushButton(t("flash.btn.stop"))
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._on_stop)
        btn_row.addWidget(self.btn_stop)

        self.btn_save = QPushButton(t("flash.btn.save_cfg"))
        self.btn_save.clicked.connect(self._on_save)
        btn_row.addWidget(self.btn_save)

        self.btn_reset = QPushButton(t("flash.btn.reset"))
        self.btn_reset.clicked.connect(self._on_reset)
        btn_row.addWidget(self.btn_reset)

        btn_row.addStretch(1)

        self.btn_save_log = QPushButton(t("flash.btn.save_log"))
        self.btn_save_log.clicked.connect(self._on_save_log)
        btn_row.addWidget(self.btn_save_log)

        self.btn_clear_log = QPushButton(t("flash.btn.clear_log"))
        self.btn_clear_log.clicked.connect(lambda: self.txt_log.clear())
        btn_row.addWidget(self.btn_clear_log)

        root.addLayout(btn_row)

        prog_row = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setValue(0)
        self.progress.setFixedHeight(16)
        prog_row.addWidget(self.progress, 1)
        self.lbl_status = QLabel("Idle")
        self.lbl_status.setMinimumWidth(300)
        prog_row.addWidget(self.lbl_status)
        root.addLayout(prog_row)

        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setFont(QFont("Cascadia Mono", 9))
        self.txt_log.setMinimumHeight(160)
        root.addWidget(self.txt_log, 2)

    def _build_targets_group(self) -> QGroupBox:
        grp = QGroupBox(t("flash.grp.targets"))
        lay = QGridLayout(grp)
        lay.setContentsMargins(12, 24, 12, 12)
        lay.setHorizontalSpacing(16)
        lay.setVerticalSpacing(6)
        self.target_checks = {}
        for i, (key, label_key) in enumerate(TARGETS):
            cb = QCheckBox(t(label_key))
            self.target_checks[key] = cb
            lay.addWidget(cb, i // 2, i % 2)
        return grp

    def _build_options_group(self) -> QGroupBox:
        grp = QGroupBox(t("flash.grp.options"))
        lay = QVBoxLayout(grp)
        lay.setContentsMargins(12, 24, 12, 12)
        lay.setSpacing(6)
        self.chk_erase = QCheckBox(t("flash.opt.erase"))
        self.chk_reboot = QCheckBox(t("flash.opt.reboot"))
        self.chk_mac = QCheckBox(t("flash.opt.mac"))
        lay.addWidget(self.chk_erase)
        lay.addWidget(self.chk_reboot)
        lay.addWidget(self.chk_mac)
        return grp

    def _build_addresses_group(self) -> QGroupBox:
        grp = QGroupBox(t("flash.grp.addresses"))
        lay = QFormLayout(grp)
        lay.setContentsMargins(12, 24, 12, 12)
        lay.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        lay.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        lay.setHorizontalSpacing(12)
        lay.setVerticalSpacing(8)
        self.addr_edits = {}
        for key, label, default, aligned in ADDR_FIELDS:
            ed = QLineEdit()
            ed.setText(default)
            ed.setMinimumWidth(220)
            tip = f"{label}"
            if aligned:
                tip += t("flash.addr.align_hint")
            ed.setToolTip(tip)
            self.addr_edits[key] = ed
            lay.addRow(label + ":", ed)
        return grp

    def _build_factory_group(self) -> QGroupBox:
        grp = QGroupBox(t("flash.grp.factory"))
        lay = QFormLayout(grp)
        lay.setContentsMargins(12, 24, 12, 12)
        lay.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        lay.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        lay.setHorizontalSpacing(12)
        lay.setVerticalSpacing(8)
        self.factory_edits = {}
        labels = {
            "btaddr": t("flash.factory.btaddr"),
            "bleaddr": t("flash.factory.bleaddr"),
            "blename": t("flash.factory.blename"),
            "btname": t("flash.factory.btname"),
            "btcalib": t("flash.factory.btcalib"),
        }
        for key in ("btaddr", "bleaddr", "blename", "btname", "btcalib"):
            ed = QLineEdit()
            ed.setMinimumWidth(260)
            self.factory_edits[key] = ed
            lay.addRow(labels[key] + ":", ed)
        return grp

    def _build_paths_group(self) -> QGroupBox:
        """固件路径（相对 Project Root）分组。

        新增目的：让用户覆盖每个固件 .bin 的磁盘相对路径。
        设计要点：
            - 字段 key 与 ``DEFAULT_PATHS`` 完全对齐，运行时直接被
              ``_fw_paths`` 使用，避免再做一层映射
            - 单独一组放在"固件目标"正下方，与"固件地址 (烧写偏移)"
              区分：地址是 flash offset，此处是源文件路径
            - 用 QFormLayout 并设置宽松的 horizontalSpacing / minimumWidth，
              防止 label 和 QLineEdit 相互挤压
        """
        grp = QGroupBox(t("flash.grp.paths"))
        lay = QFormLayout(grp)
        lay.setContentsMargins(12, 24, 12, 12)
        lay.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        lay.setFormAlignment(Qt.AlignmentFlag.AlignTop)
        lay.setHorizontalSpacing(12)
        lay.setVerticalSpacing(6)
        lay.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        self.path_edits = {}
        labels = {
            "BL_FW":    "Bootloader",
            "OTA_FW":   t("flash.path.ota"),
            "AP_FW":    t("flash.path.ap"),
            "APC1_FW":  t("flash.path.apc1"),
            "BTH_FW":   t("flash.path.bth"),
            "HIFI4_FW": t("flash.path.hifi4"),
            "JSON_FILE": t("flash.path.json"),
            "VAD_DLL":  "VAD DLL",
            "UP_DLL":   "Algo UP DLL",
            "NOAPP_FW": t("flash.path.noapp"),
        }
        for key, rel in DEFAULT_PATHS.items():
            ed = QLineEdit()
            ed.setText(rel)
            ed.setMinimumWidth(360)
            ed.setToolTip(t("flash.path.tooltip", rel=rel))
            self.path_edits[key] = ed
            lay.addRow(labels.get(key, key) + ":", ed)
        return grp

    # --------------- 配置 <-> UI ---------------

    def _apply_config_to_ui(self, cfg):
        self.ed_prj.setText(cfg.get("project_root", ""))
        self.cb_rate.setCurrentText(str(cfg.get("uart_rate", DEFAULT_UART_RATE)))
        # 预设 com_port（若当前扫描列表里有则选中）
        port = cfg.get("com_port", "")
        if port:
            idx = self.cb_port.findText(port)
            if idx >= 0:
                self.cb_port.setCurrentIndex(idx)
            else:
                self.cb_port.setEditText(port)
        self.chk_erase.setChecked(bool(cfg.get("erase_chip", False)))
        self.chk_reboot.setChecked(bool(cfg.get("auto_reboot", False)))
        self.chk_mac.setChecked(bool(cfg.get("program_mac", True)))
        saved_targets = set(cfg.get("targets") or [])
        for key, cb in self.target_checks.items():
            cb.setChecked(key in saved_targets)
        fi = cfg.get("factory_info", DEFAULT_FACTORY_INFO)
        for key, ed in self.factory_edits.items():
            ed.setText(str(fi.get(key, DEFAULT_FACTORY_INFO[key])))
        ad = cfg.get("addresses", DEFAULT_ADDRS)
        for key, ed in self.addr_edits.items():
            ed.setText(str(ad.get(key, DEFAULT_ADDRS[key])))
        pt = cfg.get("paths", DEFAULT_PATHS)
        for key, ed in self.path_edits.items():
            ed.setText(str(pt.get(key, DEFAULT_PATHS[key])))
        self._refresh_summary()

    def _refresh_summary(self) -> None:
        """（已废弃）主界面不再显示烧录配置概要。

        保留为空方法是为了兼容 `_apply_config_to_ui` 内已有的调用点，
        避免删掉引发 AttributeError；后续如需恢复摘要条，只要在此
        方法内重新渲染即可，不用改调用方。
        """
        return

    def _show_groups_dialog(self, title: str, groups: tuple,
                            width: int = 640, height: int = 520) -> None:
        """通用的"配置对话框"显示器。

        设计目的：把原来 1 个大对话框拆成 4 个专题对话框后，打开流程
        高度重复（QDialog + ScrollArea + GroupBox re-parent + OK/Cancel），
        抽成通用函数避免代码重复。

        参数：
            title:  对话框标题
            groups: 需要临时 re-parent 到此对话框的 QGroupBox 元组
            width / height: 默认尺寸
        """
        dlg = QDialog(self)
        dlg.setWindowTitle(title)
        dlg.setModal(True)
        dlg.resize(width, height)

        dlg_lay = QVBoxLayout(dlg)
        dlg_lay.setContentsMargins(12, 12, 12, 12)
        dlg_lay.setSpacing(10)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)

        inner = QWidget()
        inner_lay = QVBoxLayout(inner)
        inner_lay.setContentsMargins(4, 4, 4, 4)
        inner_lay.setSpacing(12)

        for g in groups:
            inner_lay.addWidget(g)
        inner_lay.addStretch(1)

        scroll.setWidget(inner)
        dlg_lay.addWidget(scroll, 1)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
        )
        btns.button(QDialogButtonBox.StandardButton.Ok).setText(t("flash.dlg.ok"))
        btns.button(QDialogButtonBox.StandardButton.Cancel).setText(t("flash.dlg.cancel"))
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        dlg_lay.addWidget(btns)

        try:
            dlg.exec()
        finally:
            # 无论 OK / Cancel / 直接关窗，都把 group 送回 holder，
            # 否则它们会随对话框一起销毁，下次打开对话框会全部丢失
            holder_lay = self._cfg_holder.layout()
            for g in groups:
                g.setParent(self._cfg_holder)
                holder_lay.addWidget(g)
            self._refresh_summary()

    # —— 4 个专题配置对话框入口 —— 
    # 拆分成 4 个独立对话框的原因：
    #   - 用户反馈：大对话框滚动区信息密度太高、任务边界模糊
    #   - 每次打开只做一件事，符合"单一职责"原则，心智负担更低
    #   - 菜单项与对话框一一对应，方便日后做快捷键 / 工具栏按钮

    def open_targets_dialog(self) -> None:
        """固件目标 + 固件路径（强关联，合并在同一对话框）。"""
        self._show_groups_dialog(
            t("flash.dlg.targets_title"),
            (self._grp_targets, self._grp_paths),
            width=760, height=680,
        )

    def open_options_dialog(self) -> None:
        """烧录选项：全片擦除 / 自动复位 / 烧写 MAC。"""
        self._show_groups_dialog(
            t("flash.dlg.options_title"),
            (self._grp_options,),
            width=460, height=240,
        )

    def open_addresses_dialog(self) -> None:
        """固件地址（flash 烧写偏移）。"""
        self._show_groups_dialog(
            t("flash.dlg.addresses_title"),
            (self._grp_addresses,),
            width=520, height=360,
        )

    def open_factory_dialog(self) -> None:
        """MAC / 工厂信息。"""
        self._show_groups_dialog(
            t("flash.dlg.factory_title"),
            (self._grp_factory,),
            width=520, height=340,
        )

    # 向后兼容别名：旧代码/插件若仍调用 open_config_dialog，
    # 默认打开第一个（固件目标+路径）对话框，避免直接报错。
    def open_config_dialog(self) -> None:
        self.open_targets_dialog()

    def _collect_cfg(self):
        cfg = {
            "com_port": self.cb_port.currentText().strip(),
            "project_root": self.ed_prj.text().strip(),
            "uart_rate": self.cb_rate.currentText().strip() or DEFAULT_UART_RATE,
            "erase_chip": self.chk_erase.isChecked(),
            "auto_reboot": self.chk_reboot.isChecked(),
            "program_mac": self.chk_mac.isChecked(),
            "targets": [k for k, cb in self.target_checks.items() if cb.isChecked()],
            "factory_info": {k: ed.text().strip()
                             for k, ed in self.factory_edits.items()},
            "addresses": {k: (ed.text().strip() or DEFAULT_ADDRS[k])
                          for k, ed in self.addr_edits.items()},
            "paths": {k: (ed.text().strip() or DEFAULT_PATHS[k])
                      for k, ed in self.path_edits.items()},
        }
        self.cfg = cfg
        return cfg

    # --------------- 事件 ---------------

    def _refresh_ports(self):
        ports = scan_com_ports()
        cur = self.cb_port.currentText().strip()
        self.cb_port.blockSignals(True)
        self.cb_port.clear()
        for p in ports:
            self.cb_port.addItem(p)
        if cur:
            idx = self.cb_port.findText(cur)
            if idx >= 0:
                self.cb_port.setCurrentIndex(idx)
            else:
                self.cb_port.setEditText(cur)
        self.cb_port.blockSignals(False)

    def _on_browse_project(self):
        cur = self.ed_prj.text().strip() or str(SCRIPT_DIR)
        d = QFileDialog.getExistingDirectory(self, t("flash.dlg.browse_project"), cur)
        if d:
            self.ed_prj.setText(d)

    def _on_save(self):
        cfg = self._collect_cfg()
        try:
            save_config(cfg)
        except RuntimeError as exc:
            QMessageBox.critical(self, t("flash.msg.save_failed_title"), str(exc))
            return
        self._log(t("flash.msg.cfg_saved", path=str(CONFIG_FILE)))

    def _on_reset(self):
        if QMessageBox.question(
                self, t("flash.msg.reset_title"), t("flash.msg.reset_body"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        self._apply_config_to_ui(self.cfg)
        try:
            if CONFIG_FILE.exists():
                CONFIG_FILE.unlink()
        except OSError:
            pass
        self._refresh_ports()
        self._log(t("flash.msg.cfg_reset"))

    def _on_save_log(self):
        text = self.txt_log.toPlainText()
        if not text:
            QMessageBox.information(self, t("flash.msg.save_log_title"), t("flash.msg.log_empty"))
            return
        fn, _ = QFileDialog.getSaveFileName(
            self, t("flash.msg.save_log_title"),
            str(SCRIPT_DIR / f"dldtool_log_{int(time.time())}.txt"),
            "Text Files (*.txt);;All Files (*)")
        if not fn:
            return
        try:
            Path(fn).write_text(text, encoding="utf-8")
            self._log(t("flash.msg.log_saved", path=fn))
        except OSError as exc:
            QMessageBox.critical(self, t("flash.msg.save_failed_title"), str(exc))

    # --------------- 烧录命令构造 ---------------

    def _fw_paths(self, prj_root: str):
        """返回 ``{key: 绝对路径}``。

        优先读取"固件路径"分组里用户可能覆盖的相对路径；若未覆盖则
        fallback 到 ``DEFAULT_PATHS``。绝对路径 = project_root + 相对路径。
        """
        root = Path(prj_root)
        result = {}
        for key, default_rel in DEFAULT_PATHS.items():
            ed = getattr(self, "path_edits", {}).get(key)
            rel = (ed.text().strip() if ed is not None else "") or default_rel
            result[key] = str(root / Path(rel))
        return result

    def _factory_args(self):
        fi = {k: ed.text().strip() for k, ed in self.factory_edits.items()}
        return ["--btaddr",  fi["btaddr"],
                "--bleaddr", fi["bleaddr"],
                "--blename", fi["blename"],
                "--btname",  fi["btname"],
                "--btcalib", fi["btcalib"]]

    def _uart_tail(self):
        rate = self.cb_rate.currentText().strip() or DEFAULT_UART_RATE
        return ["--pgm-rate", rate]

    def _addr(self, key: str) -> str:
        v = self.addr_edits[key].text().strip()
        if not v:
            return DEFAULT_ADDRS[key]
        if not v.lower().startswith("0x"):
            v = "0x" + v
        return v

    def _build_cmd_for_target(self, target, port_num, paths):
        base = [str(DLDTOOL), port_num, PROGRAMMER_BIN.name]
        mac = self.chk_mac.isChecked()
        addr_hifi4   = self._addr("HIFI4")
        addr_m55json = self._addr("M55_JSON")
        addr_m33json = self._addr("M33_JSON")
        addr_vad     = self._addr("VAD")
        addr_updll   = self._addr("UP_DLL")

        if target == "ALL":
            cmd = base + ["-M", paths["BL_FW"],
                          "--set-dual-chip", "1",
                          "-M", paths["OTA_FW"],
                          "-M", "--appbinary", paths["AP_FW"],
                          "-M", paths["APC1_FW"],
                          "-M", paths["BTH_FW"],
                          "--addr", addr_hifi4, paths["HIFI4_FW"]]
            if mac:
                cmd += self._factory_args()
            cmd += ["--addr", addr_m55json, paths["JSON_FILE"],
                    "--addr", addr_m33json, paths["JSON_FILE"],
                    "--addr", addr_vad,     paths["VAD_DLL"],
                    "--addr", addr_updll,   paths["UP_DLL"]]
            return cmd + self._uart_tail()
        if target == "FACTORY":
            cmd = base + ["--set-dual-chip", "1",
                          "-M", "--appbinary", paths["AP_FW"]]
            if mac:
                cmd += self._factory_args()
            return cmd + self._uart_tail()
        if target == "M55C0":
            return base + ["--set-dual-chip", "1",
                           "-M", "--appbinary", paths["AP_FW"]] + self._uart_tail()
        if target == "M55C1":
            return base + ["--set-dual-chip", "1",
                           "-M", paths["APC1_FW"]] + self._uart_tail()
        if target == "M33C0":
            return base + ["--set-dual-chip", "1",
                           "-M", paths["BTH_FW"]] + self._uart_tail()
        if target == "OTA":
            return base + ["--set-dual-chip", "1",
                           "-M", paths["OTA_FW"]] + self._uart_tail()
        if target == "BOOTLOADER":
            return base + ["-M", paths["BL_FW"]] + self._uart_tail()
        if target == "HIFI4":
            return base + ["--set-dual-chip", "1",
                           "--addr", addr_hifi4, paths["HIFI4_FW"]] + self._uart_tail()
        if target == "JSON":
            return base + ["--set-dual-chip", "1",
                           "--addr", addr_m55json, paths["JSON_FILE"],
                           "--addr", addr_m33json, paths["JSON_FILE"]] + self._uart_tail()
        if target == "DLL":
            return base + ["--set-dual-chip", "1",
                           "--addr", addr_vad,   paths["VAD_DLL"],
                           "--addr", addr_updll, paths["UP_DLL"]] + self._uart_tail()
        if target == "NOAPP_TEST":
            return base + [paths["NOAPP_FW"]] + self._uart_tail()
        raise ValueError(f"Unknown target: {target}")

    def _build_erase_cmd(self, port_num):
        return [str(DLDTOOL), port_num,
                "--erase-chip",
                PROGRAMMER_BIN.name] + self._uart_tail()

    def _validate(self) -> bool:
        for key, label, _d, must_align in ADDR_FIELDS:
            raw = self.addr_edits[key].text().strip() or DEFAULT_ADDRS[key]
            normalized = raw if raw.lower().startswith("0x") else "0x" + raw
            try:
                int(normalized, 16)
            except ValueError:
                QMessageBox.critical(self, t("flash.msg.addr_invalid_title"),
                                     t("flash.msg.addr_invalid_body", label=label, val=raw))
                return False
            if must_align and not check_alignment(normalized):
                QMessageBox.critical(self, t("flash.msg.align_error_title"),
                                     t("flash.msg.align_error_body", label=label, addr=normalized))
                return False
        port = self.cb_port.currentText().strip()
        if not port:
            QMessageBox.critical(self, t("flash.msg.no_port_title"), t("flash.msg.no_port_body"))
            return False
        if not (DLDTOOL.exists() and PROGRAMMER_BIN.exists()):
            QMessageBox.critical(
                self, t("flash.msg.tool_missing_title"),
                t("flash.msg.tool_missing_body", path=str(TOOLS_DIR)))
            return False
        prj = self.ed_prj.text().strip()
        if not prj or not Path(prj).is_dir():
            QMessageBox.critical(self, t("flash.msg.prj_invalid_title"),
                                 t("flash.msg.prj_invalid_body"))
            return False
        if not any(cb.isChecked() for cb in self.target_checks.values()):
            QMessageBox.critical(self, t("flash.msg.no_target_title"),
                                 t("flash.msg.no_target_body"))
            return False
        rate = self.cb_rate.currentText().strip()
        if not rate.isdigit() or int(rate) <= 0:
            QMessageBox.critical(self, t("flash.msg.baud_invalid_title"),
                                 t("flash.msg.baud_invalid_body", val=rate))
            return False
        return True

    # --------------- 烧录执行 ---------------

    def _on_program(self):
        if self._worker is not None:
            return
        if not self._validate():
            return

        # 保存当前配置（与原版行为一致）
        try:
            save_config(self._collect_cfg())
        except RuntimeError as exc:
            QMessageBox.warning(self, t("flash.msg.save_failed_title"), str(exc))

        port = self.cb_port.currentText().strip()

        # 烧录前请求 Shell 释放占用此 COM 的所有串口 Tab
        if self._release_port_cb is not None:
            try:
                self._release_port_cb(port)
            except Exception as exc:
                self._log(f"[warn] 释放串口回调失败: {exc}")

        port_num = port.upper().replace("COM", "") \
            if port.upper().startswith("COM") else port
        paths = self._fw_paths(self.ed_prj.text().strip())
        targets = [k for k, cb in self.target_checks.items() if cb.isChecked()]

        cmds = []
        if self.chk_erase.isChecked():
            cmds.append(("ERASE_CHIP", self._build_erase_cmd(port_num)))
        for tgt in targets:
            try:
                cmds.append((tgt, self._build_cmd_for_target(tgt, port_num, paths)))
            except ValueError as exc:
                self._log(f"[skip] {exc}")
        if not cmds:
            return
        if self.chk_reboot.isChecked():
            last_t, last_cmd = cmds[-1]
            cmds[-1] = (last_t, last_cmd + ["--reboot"])

        self.btn_program.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.progress.setValue(0)
        self._set_status(t("flash.status.started", n=len(cmds)))

        self._worker = FlashWorker(cmds, TOOLS_DIR)
        self._worker.log_line.connect(self._on_log_line)
        self._worker.progress_update.connect(self._on_progress)
        self._worker.finished_all.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _on_stop(self):
        if self._worker is None:
            return
        self._log(t("flash.log.stopping"))
        self._worker.request_stop()

    def _on_finished(self, last_rc: int):
        self._worker = None
        self.btn_program.setEnabled(True)
        self.btn_stop.setEnabled(False)
        cur_val = self.progress.value()
        if last_rc == 0 and cur_val >= 990:
            self._set_status(t("flash.status.done"))
            self.progress.setValue(1000)
        elif last_rc == 0:
            self._set_status(t("flash.status.stopped"))
        else:
            self._set_status(t("flash.status.failed", rc=last_rc))

    def _on_failed(self, idx: int, target: str, rc: int):
        self._log(f"[abort] target {target} failed, queue aborted.")

    def _on_log_line(self, line: str):
        self._append_log(line)

    def _on_progress(self, overall_pct: float, text: str):
        v = max(0, min(1000, int(overall_pct * 10)))
        self.progress.setValue(v)
        self._set_status(text)

    # --------------- 通用 ---------------

    def _set_status(self, text: str):
        self.lbl_status.setText(text)

    def _append_log(self, line: str):
        self.txt_log.appendPlainText(line)
        self.txt_log.moveCursor(QTextCursor.MoveOperation.End)

    def _log(self, line: str):
        self._append_log(line)
