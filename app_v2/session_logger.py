"""会话日志记录器。

三种格式可同时启用：
    - txt  带 [HH:MM:SS.mmm] 前缀的纯文本（CR/LF 归一化）
    - bin  原始字节 1:1 存盘（可用于协议分析/回放）
    - html ANSI 颜色 → HTML span；浏览器打开即复现终端画面

所有文件保存在 `base_dir/{name}_{yyyymmdd_HHMMSS}.{ext}`。
base_dir 默认 `%APPDATA%/SerialTool/logs`，不存在会自动创建。

设计要点：为什么 write(data: bytes) 同时处理三种格式？
    让上游只需调用一个入口，不关心底层启用了几条格式。
    每种格式内部自己判断是否开启；未开启就 no-op，零开销。

为什么 txt 模式用"行缓冲 + \n 触发"而不是每次写 data 就加时间戳？
    设备经常把一行拆成多段发过来（10B / 50B / 3B...）。
    如果每段都加时间戳，一行会被劈成几十段、难以阅读。
    正确做法：累积字节到下一个 \n 为止，再整行前置一次时间戳。
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

# ANSI 转义序列匹配：剥离后写入 txt；保留下来用于 html 渲染
_ANSI_RE = re.compile(rb"\x1b\[[0-9;?]*[ -/]*[@-~]")

# SGR 属性 → CSS 颜色映射（16 色 + bright）
_SGR_FG = {
    30: "#1C1C1E", 31: "#FF3B30", 32: "#34C759", 33: "#FFCC00",
    34: "#0A84FF", 35: "#AF52DE", 36: "#5AC8FA", 37: "#F2F2F7",
    90: "#636366", 91: "#FF453A", 92: "#30D158", 93: "#FFD60A",
    94: "#409CFF", 95: "#BF5AF2", 96: "#64D2FF", 97: "#FFFFFF",
}
_SGR_BG = {k + 10: v for k, v in _SGR_FG.items()}


class SessionLogger:
    """一个会话一个 logger；format 可动态切换。"""

    #: 合法格式 token 集合
    VALID_FORMATS = {"off", "txt", "bin", "html", "all"}

    def __init__(
        self,
        session_name: str,
        base_dir: Optional[Path] = None,
    ):
        self._name = _sanitize_filename(session_name) or "session"
        self._base_dir = Path(base_dir) if base_dir else self._default_dir()
        self._format = "off"

        self._txt_fp = None
        self._bin_fp = None
        self._html_fp = None

        # txt 行缓冲
        self._txt_line_buf = bytearray()
        self._txt_last_flush_ts: float = 0.0

        # html 当前 SGR 状态（用于跨 write 边界保留颜色上下文）
        self._html_cur_fg: Optional[str] = None
        self._html_cur_bg: Optional[str] = None
        self._html_bold = False
        self._html_open_span = False

    # ---------------------------------------------------------------- 公开 API
    @property
    def format(self) -> str:
        return self._format

    @property
    def log_dir(self) -> Path:
        return self._base_dir

    def set_format(self, fmt: str) -> None:
        """切换格式。'off' 关闭全部文件；其它会按需打开新文件。"""
        fmt = (fmt or "off").lower()
        if fmt not in self.VALID_FORMATS:
            fmt = "off"
        if fmt == self._format:
            return
        self._close_all()
        self._format = fmt
        if fmt == "off":
            return

        self._base_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        stem = f"{self._name}_{ts}"

        want_txt = fmt in ("txt", "all")
        want_bin = fmt in ("bin", "all")
        want_html = fmt in ("html", "all")

        if want_txt:
            self._txt_fp = (self._base_dir / f"{stem}.txt").open(
                "w", encoding="utf-8", newline=""
            )
        if want_bin:
            self._bin_fp = (self._base_dir / f"{stem}.bin").open("wb")
        if want_html:
            self._html_fp = (self._base_dir / f"{stem}.html").open(
                "w", encoding="utf-8", newline=""
            )
            self._html_fp.write(_HTML_HEADER.format(name=self._name, ts=ts))
            self._html_fp.flush()

    def write(self, data: bytes) -> None:
        """喂字节。所有已启用格式都会写一份。"""
        if not data or self._format == "off":
            return
        if self._bin_fp is not None:
            try:
                self._bin_fp.write(data)
                self._bin_fp.flush()
            except OSError:
                pass
        if self._txt_fp is not None:
            self._write_txt(data)
        if self._html_fp is not None:
            self._write_html(data)

    def stop(self) -> None:
        self._close_all()

    # ---------------------------------------------------------------- 内部
    def _close_all(self) -> None:
        # 冲刷 txt 残留
        if self._txt_fp is not None and self._txt_line_buf:
            self._flush_txt_line(force=True)
        # html 收尾
        if self._html_fp is not None:
            try:
                if self._html_open_span:
                    self._html_fp.write("</span>")
                    self._html_open_span = False
                self._html_fp.write(_HTML_FOOTER)
            except OSError:
                pass
        for fp in (self._txt_fp, self._bin_fp, self._html_fp):
            if fp is not None:
                try:
                    fp.close()
                except OSError:
                    pass
        self._txt_fp = None
        self._bin_fp = None
        self._html_fp = None
        self._txt_line_buf.clear()

    # ---------- txt ----------
    def _write_txt(self, data: bytes) -> None:
        stripped = _ANSI_RE.sub(b"", data)
        # 按 \n 切行；\r 归一化为空
        stripped = stripped.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        for b in stripped:
            if b == 0x0A:  # \n
                self._flush_txt_line()
            else:
                self._txt_line_buf.append(b)

    def _flush_txt_line(self, force: bool = False) -> None:
        if not self._txt_line_buf and not force:
            return
        try:
            line = self._txt_line_buf.decode("utf-8", errors="replace")
        except Exception:
            line = self._txt_line_buf.decode("latin-1", errors="replace")
        self._txt_line_buf.clear()
        ts = datetime.now().strftime("%H:%M:%S.") + f"{datetime.now().microsecond // 1000:03d}"
        try:
            self._txt_fp.write(f"[{ts}] {line}\n")
            self._txt_fp.flush()
        except OSError:
            pass

    # ---------- html ----------
    def _write_html(self, data: bytes) -> None:
        """极简 SGR 解析：切出 ANSI 片段，维护前景/背景/粗体状态。"""
        try:
            text = data.decode("utf-8", errors="replace")
        except Exception:
            text = data.decode("latin-1", errors="replace")

        import re as _re
        pattern = _re.compile(r"\x1b\[([0-9;]*)m")
        pos = 0
        out_parts: list[str] = []
        for m in pattern.finditer(text):
            # 转义前一段普通文本
            if m.start() > pos:
                out_parts.append(_html_escape(text[pos:m.start()]))
            codes = m.group(1)
            out_parts.append(self._apply_sgr(codes))
            pos = m.end()
        if pos < len(text):
            out_parts.append(_html_escape(text[pos:]))

        try:
            self._html_fp.write("".join(out_parts))
            self._html_fp.flush()
        except OSError:
            pass

    def _apply_sgr(self, codes: str) -> str:
        """维护 SGR 状态机 → 输出 <span>/</span> 变更片段。"""
        if not codes:
            codes = "0"
        fragments: list[str] = []
        # 关闭当前 span 以便应用新状态
        if self._html_open_span:
            fragments.append("</span>")
            self._html_open_span = False

        for code_str in codes.split(";"):
            if not code_str:
                code_str = "0"
            try:
                code = int(code_str)
            except ValueError:
                continue
            if code == 0:
                self._html_cur_fg = None
                self._html_cur_bg = None
                self._html_bold = False
            elif code == 1:
                self._html_bold = True
            elif code == 22:
                self._html_bold = False
            elif code in _SGR_FG:
                self._html_cur_fg = _SGR_FG[code]
            elif code in _SGR_BG:
                self._html_cur_bg = _SGR_BG[code]
            elif code == 39:
                self._html_cur_fg = None
            elif code == 49:
                self._html_cur_bg = None

        # 若当前有任何样式，重新开 span
        css: list[str] = []
        if self._html_cur_fg:
            css.append(f"color:{self._html_cur_fg}")
        if self._html_cur_bg:
            css.append(f"background:{self._html_cur_bg}")
        if self._html_bold:
            css.append("font-weight:600")
        if css:
            fragments.append(f'<span style="{";".join(css)}">')
            self._html_open_span = True
        return "".join(fragments)

    # ---------------------------------------------------------------- 默认路径
    @staticmethod
    def _default_dir() -> Path:
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "SerialTool" / "logs"
        return Path.home() / ".config" / "SerialTool" / "logs"


def _sanitize_filename(name: str) -> str:
    """Windows 文件名非法字符替换。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if c in bad else c for c in name.strip())
    return out[:64]


def _html_escape(s: str) -> str:
    return (
        s.replace("&", "&amp;")
         .replace("<", "&lt;")
         .replace(">", "&gt;")
         .replace("\r\n", "<br>")
         .replace("\n", "<br>")
         .replace("\r", "<br>")
    )


_HTML_HEADER = """<!doctype html>
<html><head><meta charset="utf-8"><title>Serial Tool · {name} · {ts}</title>
<style>
 body {{ background:#1e1e1e; color:#dcdcdc; font-family:Consolas,'Cascadia Mono',monospace;
        font-size:13px; line-height:1.5; padding:16px; white-space:pre-wrap; }}
 h1 {{ color:#9cdcfe; font-weight:500; font-size:14px; margin:0 0 12px 0; }}
</style></head><body>
<h1>Serial Tool · {name} · {ts}</h1>
<div id="log">"""

_HTML_FOOTER = "</div></body></html>\n"
