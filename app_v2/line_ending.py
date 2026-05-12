"""CR / LF / CRLF 行结束符转换器。

背景知识
========
不同系统/设备对"换行"的表达方式不同：
    - Unix/Linux：     \n        (LF)
    - 旧版 MacOS：     \r        (CR)
    - Windows/HTTP：   \r\n      (CRLF)
    - 一些嵌入式串口： \r\n 甚至 \n\r 都有出现

SecureCRT 为每种连接都提供了两组独立开关：
    入站（Received）：把收到的字节流里的某种换行符规范化为另一种
    出站（Sending）：用户按 Enter 时要实际发送哪种换行序列

为什么不直接在渲染层处理？
    - 渲染层（pyte.Stream.feed）的输入是 str；转换要在 bytes → str 之前/之后做
    - 出站需要把 "Enter 键事件" 翻译成具体 bytes，放在发送路径最末端

教学要点：bytes 比 str 更严谨
    串口协议里 \r / \n 就是字面 0x0D / 0x0A；
    用 bytes 操作避免了编码不确定性带来的隐蔽 bug（例如 GBK 中某些字节会误触发）。
"""

from __future__ import annotations

from enum import Enum


class RecvNewline(str, Enum):
    """入站换行规范化模式。值与 SessionConfig.terminal.recv_newline 字段保持一致。"""
    AUTO = "auto"     # 原样透传，不做转换
    CR = "cr"         # 将单独的 \r 视为换行（\r -> \n）
    LF = "lf"         # 将单独的 \n 视为换行（保持 \n，\r 丢弃）
    CRLF = "crlf"     # 仅 \r\n 视为换行（\r\n -> \n），单独的 \r 或 \n 原样保留


class SendNewline(str, Enum):
    """出站附加换行模式。"""
    NONE = "none"
    CR = "cr"
    LF = "lf"
    CRLF = "crlf"


class RecvNormalizer:
    """入站字节流的换行归一化器。

    为什么要做"有状态"的归一化？
        \r\n 可能跨越两次 ``data_received`` 信号到达：第一次到 \r，第二次到 \n。
        若在第一次就简单 replace，会把 \r\n 错误拆成两行。
        正确做法：保留上次未决的尾字节，和下次数据拼接后再判定。
    """

    def __init__(self, mode: RecvNewline = RecvNewline.AUTO):
        self._mode = mode
        self._pending_cr = False  # 上一批结尾留下的孤立 \r（仅 CRLF 模式用）

    def set_mode(self, mode: RecvNewline) -> None:
        self._mode = mode
        self._pending_cr = False

    def feed(self, data: bytes) -> bytes:
        if not data:
            return data
        if self._mode == RecvNewline.AUTO:
            return data
        if self._mode == RecvNewline.CR:
            # 所有 \r 变 \n；原有 \n 保留
            return data.replace(b"\r", b"\n")
        if self._mode == RecvNewline.LF:
            # 丢弃 \r，保留 \n
            return data.replace(b"\r", b"")
        # CRLF 模式：\r\n -> \n，单独的 \r / \n 保留
        buf = bytearray()
        i = 0
        if self._pending_cr:
            # 上次尾部挂着 \r，这次第一个字节若是 \n 则组成 CRLF
            if data[:1] == b"\n":
                buf.append(0x0A)
                i = 1
            else:
                buf.append(0x0D)  # 上次的孤立 \r 此刻确认不是 CRLF，原样输出
            self._pending_cr = False

        n = len(data)
        while i < n:
            b = data[i]
            if b == 0x0D:  # \r
                if i + 1 < n:
                    if data[i + 1] == 0x0A:
                        buf.append(0x0A)
                        i += 2
                        continue
                    buf.append(0x0D)
                    i += 1
                else:
                    # 本批最后一个字节是 \r，留到下批判定
                    self._pending_cr = True
                    i += 1
            else:
                buf.append(b)
                i += 1
        return bytes(buf)

    def flush(self) -> bytes:
        """长时间无后续数据时调用，强制把悬挂的 \r 吐出。

        调用时机：与 v1.3.0 的 ``rx_flush_timer`` 同一拍，
        避免用户永远看不到最后那个单独的 \r。
        """
        if self._pending_cr:
            self._pending_cr = False
            return b"\r"
        return b""


def build_send_suffix(mode: SendNewline) -> bytes:
    """把 ``SendNewline`` 转为实际附加的字节序列。"""
    return {
        SendNewline.NONE: b"",
        SendNewline.CR: b"\r",
        SendNewline.LF: b"\n",
        SendNewline.CRLF: b"\r\n",
    }.get(mode, b"")
