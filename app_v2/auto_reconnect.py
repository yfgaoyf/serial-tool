"""自动重连器。

触发条件
========
1. 用户在切换条勾选「自动重连」；
2. `SerialReadWorker.error_occurred` 信号携带非空错误串（意外断开）。
3. 或串口在 running 标志下变为 ``is_open is False``（设备拔出但未抛异常）。

退避策略（指数退避 + 上限）
---------------------------
    尝试 1 → 1s
    尝试 2 → 2s
    尝试 3 → 4s
    尝试 4 → 8s
    尝试 5+ → 30s（封顶）
    超过 ``max_attempts`` 次后放弃，等用户手动再次点击「打开串口」。

为什么不无限重试？
    - 端口被别的程序长期占用时，疯狂重连毫无意义
    - 过多重试会把日志刷满，掩盖真正有用的错误信息
    - SecureCRT 默认也是"放弃后等用户干预"

设计要点：如何在不"看到弹窗"的情况下复用 `session._connect`？
    v1.3.0 的 `_connect` 在失败时会调 ``QMessageBox.critical(...)``，
    自动重连过程中这是噪音。做法：**临时猴补丁** QMessageBox 的
    critical / warning / information 方法为 no-op，`_connect` 结束立刻还原。
    单线程 UI 场景下这是安全的。
"""

from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QMessageBox


class AutoReconnector(QObject):
    """附着在一个 SerialToolWindow 上的自动重连控制器。

    生命周期与 session 标签同步；session 关闭时由 Qt 父子关系自动销毁。

    信号
    ----
    status_changed(str)
        每次重连状态变化时发出描述文本，可供状态栏显示。
    """

    status_changed = pyqtSignal(str)

    BACKOFF_SCHEDULE_MS = [1000, 2000, 4000, 8000, 16000, 30000]
    DEFAULT_MAX_ATTEMPTS = 8

    def __init__(
        self,
        session,  # SerialToolWindow
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent or session)
        self._session = session
        self._max_attempts = max_attempts
        self._enabled = False
        self._attempts = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._try_reconnect)
        self._wired = False
        self._user_initiated_disconnect = False

    # ---------------------------------------------------------------- 公开 API
    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if not self._enabled:
            self._timer.stop()
            self._attempts = 0
            self.status_changed.emit("自动重连：已关闭")
        else:
            self.status_changed.emit("自动重连：待机中（意外断开时触发）")
            self._wire_session()

    def is_enabled(self) -> bool:
        return self._enabled

    def mark_user_disconnect(self) -> None:
        """在用户**主动**点"关闭串口"前调用，下一次断开事件不会触发重连。"""
        self._user_initiated_disconnect = True

    def stop(self) -> None:
        self._timer.stop()
        self._attempts = 0

    # ---------------------------------------------------------------- 内部
    def _wire_session(self) -> None:
        """把 reader.error_occurred 串上触发器；重入安全。"""
        if self._wired:
            return
        try:
            reader = getattr(self._session, "reader", None)
            if reader is not None:
                reader.error_occurred.connect(self._on_error)
        except (AttributeError, RuntimeError):
            pass
        self._wired = True

    def rewire_on_reconnect(self) -> None:
        """外部在 _connect 之后调：新建的 reader 需要重新连信号。"""
        self._wired = False
        self._wire_session()

    def _on_error(self, _msg: str) -> None:
        """reader 抛出错误 → 视为意外断开。"""
        if not self._enabled:
            return
        if self._user_initiated_disconnect:
            self._user_initiated_disconnect = False
            return
        self._attempts = 0
        self._schedule_next()

    def notify_disconnect(self) -> None:
        """外部（如监控 is_open 的轮询）通知"疑似断开"。"""
        if not self._enabled:
            return
        if self._user_initiated_disconnect:
            self._user_initiated_disconnect = False
            return
        self._schedule_next()

    def _schedule_next(self) -> None:
        if self._attempts >= self._max_attempts:
            self.status_changed.emit(
                f"自动重连：放弃（已尝试 {self._attempts} 次）"
            )
            return
        delay = self.BACKOFF_SCHEDULE_MS[
            min(self._attempts, len(self.BACKOFF_SCHEDULE_MS) - 1)
        ]
        self._attempts += 1
        self.status_changed.emit(
            f"自动重连：{delay//1000}s 后第 {self._attempts}/{self._max_attempts} 次尝试"
        )
        self._timer.start(delay)

    def _try_reconnect(self) -> None:
        """实际执行一次连接尝试。

        成功判据：调 `_connect` 后 `session.ser` 为 open。
        若已经连上（用户手动恢复了）就视为成功、重置计数。
        """
        if not self._enabled:
            return
        session = self._session
        if getattr(session, "ser", None) is not None and session.ser.is_open:
            self.status_changed.emit("自动重连：串口已恢复")
            self._attempts = 0
            return

        # 临时抑制弹窗
        _suppress = lambda *a, **kw: QMessageBox.StandardButton.Ok
        saved = {
            "critical": QMessageBox.critical,
            "warning": QMessageBox.warning,
            "information": QMessageBox.information,
        }
        QMessageBox.critical = _suppress        # type: ignore[assignment]
        QMessageBox.warning = _suppress         # type: ignore[assignment]
        QMessageBox.information = _suppress     # type: ignore[assignment]
        try:
            session._connect()
        except Exception:  # noqa: BLE001 - 任何异常都视为"这次失败，下次再试"
            pass
        finally:
            QMessageBox.critical = saved["critical"]        # type: ignore[assignment]
            QMessageBox.warning = saved["warning"]          # type: ignore[assignment]
            QMessageBox.information = saved["information"]  # type: ignore[assignment]

        if getattr(session, "ser", None) is not None and session.ser.is_open:
            self.status_changed.emit(
                f"自动重连：成功（第 {self._attempts} 次尝试）"
            )
            self._attempts = 0
            self.rewire_on_reconnect()
        else:
            self._schedule_next()


def attach_auto_reconnect(session, max_attempts: int = AutoReconnector.DEFAULT_MAX_ATTEMPTS):
    """便捷工厂：创建并挂到 session 上（session._v2_reconnector）。"""
    rec = AutoReconnector(session, max_attempts=max_attempts)
    session._v2_reconnector = rec
    return rec
