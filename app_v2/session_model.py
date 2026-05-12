"""会话数据模型。

教学要点
========
1. 为什么用 dataclass 而不是裸 dict？
   - 属性访问（cfg.baud）比字典访问（cfg["baud"]）IDE 友好、重构友好
   - 默认值一眼可见，向后兼容升级时新增字段只需加默认值
   - ``asdict`` / ``from_dict`` 是双向序列化的标配

2. 为什么不复用 QSettings？
   - QSettings 适合"单用户、全局唯一"的偏好设置
   - 会话库适合"多条记录、可导出、可备份"的结构化数据
   - 用 JSON 文件存到 %APPDATA%/SerialTool/sessions.json 便于用户迁移

3. 为什么终端选项内嵌在 SessionConfig 里？
   - SecureCRT 的会话是"串口参数 + 终端行为"的联合单元
   - 同一条设备在"工程师模式"和"生产模式"可能要切不同终端选项
   - 固化在会话里，切换会话即切换终端风格，所见即所得
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any


DEFAULT_GROUP = "默认"


@dataclass
class SerialParams:
    """串口物理层参数。字段命名与 pyserial 一致，便于直接 **kwargs 展开。"""
    port: str = ""
    baudrate: int = 115200
    bytesize: int = 8
    parity: str = "N"           # N / O / E / M / S
    stopbits: float = 1.0       # 1 / 1.5 / 2
    rtscts: bool = False
    xonxoff: bool = False
    dsrdtr: bool = False


@dataclass
class TerminalOptions:
    """终端交互行为。M1 阶段仅记录字段，渲染层在 M2/M3 消费。"""
    # 输入模式：classic(命令行+按钮) / terminal(键盘直发)
    input_mode: str = "classic"

    # 接收端换行策略：auto/cr/lf/crlf
    #   auto —— 原样显示
    #   cr   —— 把单独的 \r 视为换行
    #   lf   —— 把单独的 \n 视为换行
    #   crlf —— 仅 \r\n 视为换行，其余字面显示
    recv_newline: str = "auto"

    # 发送端换行附加：none/cr/lf/crlf
    send_newline: str = "crlf"

    # 本地回显：True 时把用户输入同时写到接收区
    local_echo: bool = False

    # 接收编码：ascii / utf-8 / gbk / latin-1
    encoding: str = "utf-8"

    # 是否启用 ANSI 颜色解析（M2 实现，M1 仅占位）
    ansi_colors: bool = True

    # 字体（None 时用应用默认）
    font_family: str | None = None
    font_size: int | None = None

    # M4 新增：色彩方案（参见 palettes.PALETTES 的键）
    palette: str = "default"

    # M4 新增：会话日志格式（off/txt/bin/html/all）
    log_format: str = "off"


@dataclass
class SessionConfig:
    """一条完整的会话配置。

    ``id`` 在创建时由 uuid4 生成，永不改变；名称、分组可自由改动。
    """
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    name: str = "新会话"
    group: str = DEFAULT_GROUP
    serial: SerialParams = field(default_factory=SerialParams)
    terminal: TerminalOptions = field(default_factory=TerminalOptions)
    # 备注：用户可写的描述性文字
    note: str = ""

    # ---------- 序列化 ----------
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SessionConfig":
        """容错反序列化：字段缺失时回退默认值，不抛异常。

        这种"宽进严出"的解析策略在配置文件演进中非常关键：
        即使 v2.5 的配置文件交给 v2.0 读，也不会崩溃。
        """
        if not isinstance(data, dict):
            return cls()

        serial_raw = data.get("serial") or {}
        term_raw = data.get("terminal") or {}

        serial = SerialParams(
            port=str(serial_raw.get("port", "")),
            baudrate=int(serial_raw.get("baudrate", 115200) or 115200),
            bytesize=int(serial_raw.get("bytesize", 8) or 8),
            parity=str(serial_raw.get("parity", "N") or "N"),
            stopbits=float(serial_raw.get("stopbits", 1.0) or 1.0),
            rtscts=bool(serial_raw.get("rtscts", False)),
            xonxoff=bool(serial_raw.get("xonxoff", False)),
            dsrdtr=bool(serial_raw.get("dsrdtr", False)),
        )

        terminal = TerminalOptions(
            input_mode=str(term_raw.get("input_mode", "classic") or "classic"),
            recv_newline=str(term_raw.get("recv_newline", "auto") or "auto"),
            send_newline=str(term_raw.get("send_newline", "crlf") or "crlf"),
            local_echo=bool(term_raw.get("local_echo", False)),
            encoding=str(term_raw.get("encoding", "utf-8") or "utf-8"),
            ansi_colors=bool(term_raw.get("ansi_colors", True)),
            font_family=term_raw.get("font_family") or None,
            font_size=term_raw.get("font_size") or None,
            palette=str(term_raw.get("palette", "default") or "default"),
            log_format=str(term_raw.get("log_format", "off") or "off"),
        )

        return cls(
            id=str(data.get("id") or uuid.uuid4().hex),
            name=str(data.get("name", "新会话") or "新会话"),
            group=str(data.get("group", DEFAULT_GROUP) or DEFAULT_GROUP),
            serial=serial,
            terminal=terminal,
            note=str(data.get("note", "") or ""),
        )

    def clone(self, new_name: str | None = None) -> "SessionConfig":
        """克隆一份（新 id，名称默认在原名后加 "(副本)"）。"""
        base_name = new_name if new_name is not None else f"{self.name} (副本)"
        data = self.to_dict()
        data["id"] = uuid.uuid4().hex
        data["name"] = base_name
        return SessionConfig.from_dict(data)


class SessionStore:
    """会话库的文件存取。

    存储位置：%APPDATA%/SerialTool/sessions.json（Windows）
             ~/.config/SerialTool/sessions.json（其它平台）

    教学要点：原子写入
        直接 open(path, 'w') 写入时，若进程中途崩溃文件会半截。
        正确做法：先写 .tmp，再 os.replace。os.replace 在绝大多数文件系统上是原子操作。
    """

    FILENAME = "sessions.json"
    OPEN_FILENAME = "open_sessions.json"
    WINDOW_STATE_FILENAME = "window_state.json"

    def __init__(self, override_dir: Path | None = None):
        self._dir = override_dir or self._default_dir()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path = self._dir / self.FILENAME
        self._open_path = self._dir / self.OPEN_FILENAME
        self._window_state_path = self._dir / self.WINDOW_STATE_FILENAME

    @staticmethod
    def _default_dir() -> Path:
        """%APPDATA% 优先，回退到用户目录。"""
        import os
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "SerialTool"
        return Path.home() / ".config" / "SerialTool"

    @property
    def path(self) -> Path:
        return self._path

    def load(self) -> list[SessionConfig]:
        if not self._path.exists():
            return []
        try:
            raw = self._path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return []

        if not isinstance(data, list):
            return []
        return [SessionConfig.from_dict(item) for item in data if isinstance(item, dict)]

    def save(self, sessions: list[SessionConfig]) -> bool:
        """原子写入。成功返回 True，失败吞掉异常返回 False（UI 层决定要不要提示）。"""
        try:
            payload = json.dumps(
                [s.to_dict() for s in sessions],
                ensure_ascii=False, indent=2,
            )
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(payload, encoding="utf-8")
            import os
            os.replace(tmp, self._path)
            return True
        except OSError:
            return False

    # ---------- M5：已打开会话 ID 列表（工作区恢复） ----------
    @property
    def open_path(self) -> Path:
        return self._open_path

    def load_open_ids(self) -> list[str]:
        """读取上次退出时打开的会话 id 列表（按 Tab 顺序）。"""
        if not self._open_path.exists():
            return []
        try:
            raw = self._open_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(data, list):
            return []
        return [str(x) for x in data if isinstance(x, (str, int))]

    def save_open_ids(self, ids: list[str]) -> bool:
        """原子写入已打开 id 列表。"""
        try:
            payload = json.dumps(list(ids), ensure_ascii=False, indent=2)
            tmp = self._open_path.with_suffix(".json.tmp")
            tmp.write_text(payload, encoding="utf-8")
            import os
            os.replace(tmp, self._open_path)
            return True
        except OSError:
            return False

    # ---------- M5.1：窗口状态（自动隐藏开关、splitter 尺寸等） ----------
    @property
    def window_state_path(self) -> Path:
        return self._window_state_path

    def load_window_state(self) -> dict:
        """读取窗口状态 dict；缺失/损坏返回空 dict。"""
        if not self._window_state_path.exists():
            return {}
        try:
            raw = self._window_state_path.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError):
            return {}
        return data if isinstance(data, dict) else {}

    def save_window_state(self, state: dict) -> bool:
        try:
            payload = json.dumps(dict(state), ensure_ascii=False, indent=2)
            tmp = self._window_state_path.with_suffix(".json.tmp")
            tmp.write_text(payload, encoding="utf-8")
            import os
            os.replace(tmp, self._window_state_path)
            return True
        except OSError:
            return False
