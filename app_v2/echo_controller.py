"""Local Echo 控制器。

SecureCRT 的 Local Echo：
    开 —— 用户按键的同时把字符也显示到接收区（看得到自己在打什么）
    关 —— 靠设备回显；若设备不回显（例如只读传感器），用户看不到自己的输入

为什么要独立成类？
    - 逻辑极简，但"要不要写回接收区"的决策点散落在发送路径与键盘事件里
    - 抽成类便于统一开关 / 单元测试 / 未来扩展成"按会话差异化"
"""

from __future__ import annotations

from typing import Callable


class EchoController:
    """本地回显：把外发字节按需转发到渲染侧。

    用法
    ----
    sink 是渲染侧的写入回调（例如 ``TerminalView.feed_bytes``）。
    当 enabled=True，每次 echo(data) 会把 data 转交给 sink。
    enabled=False 时 echo 是 no-op。
    """

    def __init__(self, sink: Callable[[bytes], None], enabled: bool = False):
        self._sink = sink
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def echo(self, data: bytes) -> None:
        if self._enabled and data:
            self._sink(data)
