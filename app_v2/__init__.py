"""Serial Tool v2 —— 仿 SecureCRT 重构分支（骨架阶段）。

设计理念
========
本包与 ``app/`` 并行存在，互不影响：
    - ``app/``      —— v1.3.0 经典模式（用户现有工作流的稳定保证）
    - ``app_v2/``   —— 新架构，以"会话为核心"，逐步靠拢 SecureCRT 体验

路线图（分阶段交付，当前处于 M1）
----------------------------------
M1 [当前] 骨架落地
    - SessionConfig 数据模型 + JSON 持久化
    - 左侧会话树（分组 / 新建 / 克隆 / 删除 / 双击打开）
    - v2 主窗口外壳，能承载经典接收区
    - main.py 通过 ``--v2`` 启动开关接入

M2 终端内核
    - 引入 pyte：SGR 颜色 / CSI 光标 / 清屏
    - dirty 行增量渲染 QPlainTextEdit
    - CR / LF / CRLF 收发转换器（line_ending.py）
    - Local Echo 开关（echo_controller.py）

M3 交互升级
    - 双模式输入：经典命令行 ↔ 终端直发（键盘即传）
    - 方向键 / Ctrl 组合键的 CSI 序列映射
    - 状态栏加入 DCD / DSR / CTS / RI 信号灯

M4 工程化
    - 断线自动重连（指数退避）
    - 多格式日志（raw / filtered / stamped）
    - 会话级配色方案 / 字体

依赖方向
--------
    v2_shell  ─┐
    v2_window ─┼──► session_manager ──► session_model
               └──► (future) terminal_view ──► serial_worker（复用）

此 __init__ 仅做包标记，不写任何副作用代码（与 app/__init__.py 一致）。
"""

from __future__ import annotations

__all__ = [
    "session_model",
    "session_manager",
    "v2_window",
]
