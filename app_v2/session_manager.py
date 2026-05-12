"""左侧会话管理器（SecureCRT Sessions Manager 同款）。

本模块负责
==========
1. 维护内存里的会话列表（从 SessionStore 加载、写回）
2. 渲染一棵 QTreeWidget：分组为父节点、会话为子节点
3. 提供新建 / 克隆 / 重命名 / 删除 / 分组 / 双击打开 等交互
4. 通过信号把"会话被请求打开"告诉主窗口，不直接操作主窗口

设计原则
========
- 单向依赖：session_manager → session_model；不反向依赖
- 业务解耦：本模块只知道"用户想打开 session X"，不关心主窗口如何开

教学要点：Qt 信号的解耦威力
--------------------------
如果这里直接调用 v2_window.open_session()，就形成循环依赖：
    session_manager 需要 v2_window 类引用才能调用
    v2_window 的布局里又要放 session_manager 实例
信号槽破解此问题 —— 管理器只负责 "emit session_open_requested(cfg)"，
v2_window 在组装时 connect 到自己的方法即可。
"""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QPushButton, QLabel, QMenu, QInputDialog, QMessageBox, QLineEdit,
)

from .session_model import SessionConfig, SessionStore, DEFAULT_GROUP


ITEM_ROLE_SESSION = Qt.ItemDataRole.UserRole + 1
ITEM_ROLE_KIND = Qt.ItemDataRole.UserRole + 2  # "group" 或 "session"


class SessionManagerPanel(QWidget):
    """左侧会话管理面板。"""

    # 用户请求打开某个会话（双击 / 右键"打开"）
    session_open_requested = pyqtSignal(object)   # SessionConfig
    # 会话库发生变化（用于主窗口刷新状态栏等）
    sessions_changed = pyqtSignal()

    def __init__(self, store: Optional[SessionStore] = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._store = store or SessionStore()
        self._sessions: list[SessionConfig] = self._store.load()

        self._build_ui()
        self._reload_tree()

    # ---------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        self.setObjectName("sessionPanel")
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        # 顶部标题 + 动作按钮
        header = QHBoxLayout()
        header.setSpacing(4)
        title = QLabel("会话")
        title.setObjectName("sessionPanelTitle")
        title.setStyleSheet("font-weight: 600; color: #1C1C1E;")
        header.addWidget(title)
        header.addStretch(1)

        self.btn_new = QPushButton("新建")
        self.btn_new.setToolTip("新建会话 (Ctrl+N)")
        self.btn_new.clicked.connect(self._action_new_session)
        header.addWidget(self.btn_new)

        self.btn_delete = QPushButton("删除")
        self.btn_delete.setToolTip("删除选中会话 (Delete)")
        self.btn_delete.clicked.connect(self._action_delete_selected)
        header.addWidget(self.btn_delete)

        root.addLayout(header)

        # 搜索框：实时过滤
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索会话名或分组…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        root.addWidget(self.search)

        # 树
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setObjectName("sessionTree")
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree.itemDoubleClicked.connect(self._on_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        root.addWidget(self.tree, 1)

        # 底部路径提示
        hint = QLabel(f"📁 {self._store.path}")
        hint.setObjectName("sessionPathHint")
        hint.setStyleSheet("color: #8E8E93; font-size: 11px;")
        hint.setToolTip("会话库文件路径")
        hint.setWordWrap(True)
        root.addWidget(hint)

    # ---------------------------------------------------------------- 渲染
    def _reload_tree(self) -> None:
        """重新渲染整棵树。当会话列表变化后调用。"""
        self.tree.clear()

        # 按分组归并
        groups: dict[str, list[SessionConfig]] = {}
        for s in self._sessions:
            groups.setdefault(s.group or DEFAULT_GROUP, []).append(s)

        # 分组名排序：默认分组置顶，其余按字典序
        def group_sort_key(name: str) -> tuple[int, str]:
            return (0 if name == DEFAULT_GROUP else 1, name)

        for gname in sorted(groups.keys(), key=group_sort_key):
            gitem = QTreeWidgetItem(self.tree)
            gitem.setText(0, f"📁 {gname}  ({len(groups[gname])})")
            gitem.setData(0, ITEM_ROLE_KIND, "group")
            gitem.setData(0, ITEM_ROLE_SESSION, gname)
            gitem.setFlags(gitem.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            gitem.setExpanded(True)

            for s in sorted(groups[gname], key=lambda x: x.name.lower()):
                sitem = QTreeWidgetItem(gitem)
                sitem.setText(0, self._format_session_label(s))
                sitem.setData(0, ITEM_ROLE_KIND, "session")
                sitem.setData(0, ITEM_ROLE_SESSION, s.id)
                sitem.setToolTip(0, self._format_session_tooltip(s))

        self._apply_filter(self.search.text())

    @staticmethod
    def _format_session_label(s: SessionConfig) -> str:
        port = s.serial.port or "未指定"
        return f"🔌 {s.name}   ·   {port} @ {s.serial.baudrate}"

    @staticmethod
    def _format_session_tooltip(s: SessionConfig) -> str:
        p = s.serial
        term = s.terminal
        parts = [
            f"名称：{s.name}",
            f"分组：{s.group}",
            f"串口：{p.port or '未指定'}",
            f"参数：{p.baudrate} {p.bytesize}{p.parity}{p.stopbits}",
            f"输入模式：{'终端直发' if term.input_mode == 'terminal' else '经典命令行'}",
            f"换行：recv={term.recv_newline} / send={term.send_newline}",
            f"回显：{'开' if term.local_echo else '关'}",
        ]
        if s.note:
            parts.append(f"备注：{s.note}")
        return "\n".join(parts)

    def _apply_filter(self, keyword: str) -> None:
        """按关键词（不区分大小写）过滤节点。空关键词恢复全显示。"""
        kw = keyword.strip().lower()
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            gitem = root.child(i)
            group_name = str(gitem.data(0, ITEM_ROLE_SESSION) or "").lower()
            visible_child = 0
            for j in range(gitem.childCount()):
                sitem = gitem.child(j)
                label = sitem.text(0).lower()
                match = (not kw) or (kw in label) or (kw in group_name)
                sitem.setHidden(not match)
                if match:
                    visible_child += 1
            gitem.setHidden(kw != "" and visible_child == 0 and kw not in group_name)

    # ---------------------------------------------------------------- 交互
    def _on_item_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        kind = item.data(0, ITEM_ROLE_KIND)
        if kind != "session":
            return
        sid = str(item.data(0, ITEM_ROLE_SESSION) or "")
        cfg = self._find(sid)
        if cfg is not None:
            self.session_open_requested.emit(cfg)

    def _show_context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        menu = QMenu(self)

        act_new = QAction("新建会话", self)
        act_new.triggered.connect(self._action_new_session)
        menu.addAction(act_new)

        if item is not None:
            kind = item.data(0, ITEM_ROLE_KIND)
            if kind == "session":
                menu.addSeparator()
                act_open = QAction("打开", self)
                act_open.triggered.connect(lambda: self._on_item_double_clicked(item, 0))
                menu.addAction(act_open)

                act_rename = QAction("重命名…", self)
                act_rename.triggered.connect(lambda: self._action_rename(item))
                menu.addAction(act_rename)

                act_move = QAction("移动到分组…", self)
                act_move.triggered.connect(lambda: self._action_move_group(item))
                menu.addAction(act_move)

                act_clone = QAction("克隆", self)
                act_clone.triggered.connect(lambda: self._action_clone(item))
                menu.addAction(act_clone)

                menu.addSeparator()
                act_del = QAction("删除", self)
                act_del.triggered.connect(lambda: self._action_delete(item))
                menu.addAction(act_del)
            elif kind == "group":
                menu.addSeparator()
                act_rename_g = QAction("重命名分组…", self)
                act_rename_g.triggered.connect(lambda: self._action_rename_group(item))
                menu.addAction(act_rename_g)

        menu.exec(self.tree.viewport().mapToGlobal(pos))

    # ---------------------------------------------------------------- 动作
    def _action_new_session(self) -> None:
        name, ok = QInputDialog.getText(self, "新建会话", "会话名称：", text="新会话")
        if not ok or not name.strip():
            return
        cfg = SessionConfig(name=name.strip())
        self._sessions.append(cfg)
        self._persist_and_refresh()

    def _action_delete_selected(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            return
        if item.data(0, ITEM_ROLE_KIND) == "session":
            self._action_delete(item)

    def _action_delete(self, item: QTreeWidgetItem) -> None:
        sid = str(item.data(0, ITEM_ROLE_SESSION) or "")
        cfg = self._find(sid)
        if cfg is None:
            return
        resp = QMessageBox.question(
            self, "删除确认",
            f"确定删除会话「{cfg.name}」吗？此操作不可恢复。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if resp != QMessageBox.StandardButton.Yes:
            return
        self._sessions = [s for s in self._sessions if s.id != sid]
        self._persist_and_refresh()

    def _action_rename(self, item: QTreeWidgetItem) -> None:
        sid = str(item.data(0, ITEM_ROLE_SESSION) or "")
        cfg = self._find(sid)
        if cfg is None:
            return
        name, ok = QInputDialog.getText(self, "重命名会话", "新名称：", text=cfg.name)
        if not ok or not name.strip():
            return
        cfg.name = name.strip()
        self._persist_and_refresh()

    def _action_move_group(self, item: QTreeWidgetItem) -> None:
        sid = str(item.data(0, ITEM_ROLE_SESSION) or "")
        cfg = self._find(sid)
        if cfg is None:
            return
        group, ok = QInputDialog.getText(
            self, "移动到分组", "分组名（留空使用默认分组）：",
            text=cfg.group,
        )
        if not ok:
            return
        cfg.group = group.strip() or DEFAULT_GROUP
        self._persist_and_refresh()

    def _action_clone(self, item: QTreeWidgetItem) -> None:
        sid = str(item.data(0, ITEM_ROLE_SESSION) or "")
        cfg = self._find(sid)
        if cfg is None:
            return
        self._sessions.append(cfg.clone())
        self._persist_and_refresh()

    def _action_rename_group(self, item: QTreeWidgetItem) -> None:
        old = str(item.data(0, ITEM_ROLE_SESSION) or DEFAULT_GROUP)
        new, ok = QInputDialog.getText(self, "重命名分组", "新名称：", text=old)
        if not ok or not new.strip():
            return
        new_name = new.strip()
        for s in self._sessions:
            if s.group == old:
                s.group = new_name
        self._persist_and_refresh()

    # ---------------------------------------------------------------- 辅助
    def _find(self, sid: str) -> SessionConfig | None:
        for s in self._sessions:
            if s.id == sid:
                return s
        return None

    def _persist_and_refresh(self) -> None:
        self._store.save(self._sessions)
        self._reload_tree()
        self.sessions_changed.emit()

    # ---------------------------------------------------------------- 对外 API
    def sessions(self) -> list[SessionConfig]:
        """给主窗口只读访问当前会话列表。"""
        return list(self._sessions)

    def update_session(self, cfg: SessionConfig) -> None:
        """主窗口修改了某条会话后回写（例如首次打开绑定端口）。"""
        for i, s in enumerate(self._sessions):
            if s.id == cfg.id:
                self._sessions[i] = cfg
                break
        else:
            self._sessions.append(cfg)
        self._persist_and_refresh()
