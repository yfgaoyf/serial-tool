"""极简多语言模块（纯 Python dict 方案）。

教学要点：
    1. 我们不用 Qt 的 QTranslator/.ts/.qm 体系——那个生态需要 lupdate/lrelease
       工具链，且每一处文本都得包 self.tr()，对老项目改造成本极高。
    2. 这里采用"key → 翻译表"的最小可用方案：
         t("menu.file") → 中文返回 "文件(&F)"，英文返回 "File(&F)"
       未命中 key 时返回 key 本身（开发期方便发现漏翻）。
    3. 当前语言写到 QSettings("language/code")，启动时由 init() 读取。
    4. 切换语言后**提示用户重启**才生效——这是和用户约定好的策略，避免做
       retranslateUi() 的繁琐工程，也避免动态切换时遗漏某些控件。

设计取舍：
    - 翻译表写在源码里好处：IDE 可直接 grep、搜索、跳转、code review
    - 不依赖额外文件，PyInstaller 打包零配置
    - 缺点：翻译表大了不好阅读——所以按"前缀分组"组织（menu.* / dlg.* / msg.*）
"""
from __future__ import annotations

from typing import Any

from PyQt6.QtCore import QSettings


# ---------- QSettings 持久化 key ----------
LANGUAGE_KEY = "language/code"
DEFAULT_LANGUAGE = "zh"
SUPPORTED_LANGUAGES = ("zh", "en")

# 当前进程内的语言代码（在 init() 后被设置）
_current_lang: str = DEFAULT_LANGUAGE


# ---------- 翻译表 ----------
# 命名规范：
#   menu.*    顶级菜单项 / 子菜单 / Action
#   dlg.*     对话框标题、按钮、字段
#   msg.*     QMessageBox 提示/警告/错误文案
#   status.*  状态栏文本
#   tip.*     ToolTip / placeholder
#   shortcut.*快捷键说明对话框
#   about.*   关于框
#   common.*  通用按钮（确定/取消/保存…）
TR: dict[str, dict[str, str]] = {
    # ============================================================
    # 中文（基准语言，永远完整）
    # ============================================================
    "zh": {
        # ---------- 通用 ----------
        "common.ok": "确定",
        "common.cancel": "取消",
        "common.save": "保存",
        "common.close": "关闭",
        "common.yes": "是",
        "common.no": "否",
        "common.warning": "警告",
        "common.error": "错误",
        "common.info": "提示",
        "common.confirm": "确认",
        "common.success": "成功",

        # ---------- 顶级菜单 ----------
        "menu.file": "文件(&F)",
        "menu.config": "配置(&C)",
        "menu.view": "视图(&V)",
        "menu.tool": "工具(&T)",
        "menu.help": "帮助(&H)",
        "menu.language": "语言/Language",

        # ---------- 文件菜单 ----------
        "menu.file.new_window": "新建窗口",
        "menu.file.new_tab": "新建标签",
        "menu.file.close_window": "关闭当前窗口",
        "menu.file.close_tab": "关闭当前标签",

        # ---------- 配置菜单 ----------
        "menu.config.serial_advanced": "串口高级参数…",
        "menu.config.custom_baud": "自定义波特率…",
        "menu.config.quick_cmd": "快捷命令管理…",
        "menu.config.display_send": "显示与发送选项…",
        "menu.config.timestamp": "时间戳格式…",
        "menu.config.rx_max": "接收区缓存上限…",
        "menu.config.live_log": "实时写入日志",

        # ---------- 视图菜单 ----------
        "menu.view.send_panel": "显示发送区",
        "menu.view.filter_panel": "显示过滤面板",

        # ---------- 工具菜单 ----------
        "menu.tool.connect_toggle": "打开 / 关闭串口",
        "menu.tool.send_now": "立即发送",
        "menu.tool.clear_recv": "清空接收区",
        "menu.tool.save_log": "保存日志…",
        "menu.tool.refresh_ports": "刷新串口列表",
        "menu.tool.flash_group": "烧录固件",
        "menu.tool.flash": "启动固件烧录…",
        "menu.tool.flash_config": "配置…",
        "menu.tool.flash_cfg_targets": "固件目标…",
        "menu.tool.flash_cfg_options": "烧录选项…",
        "menu.tool.flash_cfg_addresses": "固件地址…",
        "menu.tool.flash_cfg_factory": "MAC / 工厂信息…",

        # ---------- 帮助菜单 ----------
        "menu.help.shortcuts": "快捷键定义…",
        "menu.help.about": "关于 Serial Tool",

        # ---------- 语言菜单 ----------
        "menu.lang.zh": "中文",
        "menu.lang.en": "English",
        "msg.lang.restart_title": "需要重启",
        "msg.lang.restart_body": "语言已切换为：{name}\n\n请关闭并重新打开本程序以使所有界面生效。",

        # ---------- 状态栏 ----------
        "status.disconnected": "未连接",
        "status.connected": "已连接：{port} @ {baud}",
        "status.connected_short": "已连接",
        "status.paused": "已暂停接收（已缓冲 {n} 字节）",
        "status.live_log_off": "实时日志：关",
        "status.live_log_on": "实时日志：{name}",
        "status.tip.live_log_on": "正在实时写入：{name}",
        "status.tip.live_log_off": "实时日志已关闭",
        "status.counter": "RX: {rx} B    TX: {tx} B",
        "status.marker_inserted": "已插入标记：{name} @ {ts}",
        "status.saved": "已保存：{name}",

        # ---------- 接收区缓存上限 对话框 ----------
        "dlg.rx_max.title": "接收区缓存上限",
        "dlg.rx_max.label": "最大保留行数（0 = 不限制；建议 100000 ~ 1000000）：\n当前值：{cur}",
        "dlg.rx_max.unlimited": "不限制",

        # ---------- 实时日志 ----------
        "dlg.live_log.choose_title": "选择实时日志保存位置",
        "dlg.live_log.filter": "文本文件 (*.txt);;所有文件 (*.*)",
        "msg.live_log.open_failed": "打开日志文件失败",
        "msg.live_log.write_failed_title": "实时日志写入失败",
        "msg.live_log.write_failed_body": "已停止实时日志。\n原因：{err}",
        "live_log.header": "\n===== Live Log Started {ts} port={port} baud={baud} =====\n",
        "live_log.footer": "\n===== Live Log Stopped {ts} bytes_written={n} =====\n",

        # ---------- 关于 / 快捷键 ----------
        "about.title": "关于 {app}",
        "shortcut.title": "快捷键定义",

        # ---------- 工具条按钮 ----------
        "btn.refresh": "刷新",
        "btn.open_serial": "打开串口",
        "btn.close_serial": "关闭串口",
        "btn.pause_recv": "⏸ 暂停接收",
        "btn.resume_recv": "▶ 恢复接收",
        "btn.find": "🔍 查找",
        "btn.filter": "🧪 过滤",
        "btn.marker": "🏷 标记 ▾",
        "btn.clear": "清空",
        "btn.save_log": "保存日志",
        "btn.add": "添加",
        "btn.add_plus": "＋ 添加",
        "btn.del": "删除",
        "btn.del_selected": "删除选中",
        "btn.del_all": "全部清除",
        "btn.new": "新增",
        "btn.edit": "编辑",
        "btn.move_up": "上移",
        "btn.move_down": "下移",
        "btn.move_up_arrow": "↑ 上移",
        "btn.move_down_arrow": "↓ 下移",
        "btn.color_picker": "🎨 调色",
        "btn.custom_marker": "＋ 自定义标记…",
        "btn.manage_presets": "管理预设…",
        "btn.session_markers": "本次会话标记 ({n})…",

        # ---------- label / placeholder ----------
        "label.port": "端口",
        "label.baud": "波特率",
        "label.find": "查找：",
        "label.filter": "过滤：",
        "label.zero_lines": "0 行",
        "label.lines_n": "{n} 行",
        "tip.add_custom_baud": "添加自定义波特率",
        "tip.pause_recv": "暂停时数据继续从串口读取并缓冲，恢复后一次性输出",
        "tip.find": "Ctrl+F 快速调出查找栏",
        "tip.filter": "Ctrl+L 切换日志过滤面板（在下方实时显示匹配行）",
        "tip.marker": "在日志中插入带色横幅标记，用于圈定问题起止时间段 (Ctrl+Shift+M)",
        "tip.find_case": "区分大小写",
        "tip.find_word": "整词匹配",
        "tip.find_prev": "上一个 (Shift+Enter)",
        "tip.find_next": "下一个 (Enter)",
        "tip.find_close": "关闭 (Esc)",
        "tip.filter_case": "区分大小写",
        "tip.filter_regex": "启用 Python 正则表达式",
        "tip.filter_invert": "反向匹配：显示不包含关键字的行",
        "tip.clear_filter": "仅清空过滤区显示",
        "tip.save_filter": "保存过滤后的日志",
        "tip.new_tab": "新建会话标签 (Ctrl+T)",
        "tip.close_tab": "关闭此标签 (Ctrl+W)",
        "ph.find": "输入关键字，回车定位下一个，Shift+回车定位上一个",
        "ph.filter": "输入关键字，多个用 | 分隔；按行匹配，输入即生效",
        "ph.cmd_name": "按钮显示名，如：复位",
        "ph.cmd_content": "ASCII：直接输入文本\nHEX：用空格分隔，如 01 0A FF",

        # ---------- 接收区标题 / 过滤标签 ----------
        "section.recv": "接收数据",
        "section.send": "发送数据",
        "ph.send": "在此输入要发送的内容...   勾选 HEX 发送时输入: 01 02 0A FF",
        "btn.send": "发送",
        "label.group": "分组",
        "btn.qcmd_manage": "⚙ 管理",
        "qcmd.empty_group": "分组「{group}」暂无命令，点击「管理」添加…",
        "qcmd.empty_all": "点击右侧「管理」添加常用命令…",
        "qcmd.btn_tip": "分组：{group}\n内容：{cmd}\n模式：{mode}\n左键发送 / 右键编辑",
        "qcmd.btn_tip_nl": "，追加 \\r\\n",
        "qcmd.tip_left_right": "左键发送 / 右键编辑",
        "msg.qcmd_format_title": "格式错误",
        "msg.qcmd_format_body": "快捷命令「{name}」HEX 内容格式错误，应形如：01 0A FF",
        "msg.hex_invalid_body": "HEX 模式下输入需为 16 进制，例如：01 0A FF",
        "dlg.qcmd.edit_title": "编辑快捷命令",
        "dlg.qcmd.new_title": "新建快捷命令",
        "win.title_n": "窗口 #{n}",
        "btn.pause_recv_resume": "▶ 恢复接收",
        "msg.resumed": "已恢复接收，缓冲 {n} 字节已输出",
        "find.case": "Aa",
        "find.word": "全字",
        "find.cycled": "已循环",
        "find.not_found": "未找到",
        "filter.regex": "正则",
        "filter.invert": "反向",
        "filter.tip_open": "过滤已开启。输入关键字后，匹配的日志行会实时同步到此处。",

        # ---------- 自定义波特率对话框 ----------
        "dlg.add_baud.title": "添加自定义波特率",
        "dlg.add_baud.label": "请输入波特率（如 250000）：",
        "dlg.add_baud.invalid_title": "输入无效",
        "dlg.add_baud.invalid_body": "波特率必须为正整数。",
        "dlg.add_baud.dup_body": "波特率 {n} 已存在。",
        "dlg.baud_mgr.title": "自定义波特率管理",
        "dlg.baud_mgr.intro": "已添加的自定义波特率（不含内置标准值）：",
        "dlg.baud_mgr.confirm_clear": "清除所有自定义波特率？",

        # ---------- 串口高级参数对话框 ----------
        "dlg.serial_adv.title": "串口高级参数",
        "dlg.serial_adv.data_bits": "数据位",
        "dlg.serial_adv.parity": "校验位",
        "dlg.serial_adv.stop_bits": "停止位",
        "dlg.serial_adv.flow": "流控",

        # ---------- 显示与发送选项对话框 ----------
        "dlg.display.title": "显示与发送选项",
        "dlg.display.hex_recv": "HEX 接收",
        "dlg.display.timestamp": "显示时间戳",
        "dlg.display.autoscroll": "自动滚动",
        "dlg.display.hex_send": "HEX 发送",
        "dlg.display.newline": "发送追加 \\r\\n",
        "dlg.display.timer": "定时发送",

        # ---------- 时间戳格式对话框 ----------
        "dlg.ts.title": "时间戳格式",
        "dlg.ts.intro": "选择日志中显示的时间戳格式：",
        "dlg.ts.row": "{label}      示例：{sample}",

        # ---------- 时间戳格式标签（数据结构 → 显示） ----------
        "ts.fmt.hms": "时:分:秒",
        "ts.fmt.hms_ms": "时:分:秒.毫秒",
        "ts.fmt.ymd_hms_ms": "年-月-日 时:分:秒.毫秒",
        "ts.fmt.ymd_hms_ms_slash": "年/月/日 时:分:秒.毫秒",
        "ts.fmt.md_hms_ms": "月-日 时:分:秒.毫秒",
        "ts.fmt.unix_ms": "Unix 毫秒时间戳",

        # ---------- 校验位 / 流控 显示 ----------
        "parity.no": "无 None",
        "parity.odd": "奇 Odd",
        "parity.even": "偶 Even",
        "parity.mark": "Mark",
        "parity.space": "Space",
        "flow.none": "无",
        "flow.rtscts": "RTS/CTS",
        "flow.xonxoff": "XON/XOFF",
        "flow.dsrdtr": "DSR/DTR",

        # ---------- 快捷命令对话框 ----------
        "dlg.qcmd.title": "快捷命令管理",
        "dlg.qcmd.intro": "已添加的快捷命令（双击可编辑）：",
        "dlg.qcmd.col_name": "名称",
        "dlg.qcmd.col_group": "分组",
        "dlg.qcmd.col_mode": "模式",
        "dlg.qcmd.col_content": "内容",
        "dlg.qcmd.group_label": "分组：",
        "dlg.qcmd.group_new": "新建分组",
        "dlg.qcmd.group_rename": "重命名分组",
        "dlg.qcmd.group_del": "删除分组",
        "dlg.qcmd.confirm_del": "删除「{name}」？",
        "dlg.qcmd.field_name": "名称",
        "dlg.qcmd.field_group": "分组",
        "dlg.qcmd.field_cmd": "命令内容",
        "dlg.qcmd.hex_mode": "HEX 模式",
        "dlg.qcmd.append_nl": "ASCII 模式追加 \\r\\n",
        "dlg.qcmd.unnamed": "未命名",
        "dlg.qcmd.group_empty_title": "提示",
        "dlg.qcmd.group_empty_body": "分组名不能为空",
        "dlg.qcmd.group_dup_body": "分组「{name}」已存在",
        "dlg.qcmd.group_created_title": "已创建",
        "dlg.qcmd.group_created_body": "分组「{name}」已选中。\n新增命令时会自动归入该分组。",
        "dlg.qcmd.group_new_title": "新建分组",
        "dlg.qcmd.group_new_label": "分组名称：",
        "dlg.qcmd.group_rename_title": "重命名分组",
        "dlg.qcmd.group_pick_label": "选择要重命名的分组：",
        "dlg.qcmd.group_rename_label": "将「{old}」重命名为：",
        "dlg.qcmd.group_no_other_body": "除「{name}」之外暂无其它分组。",
        "dlg.qcmd.group_del_pick_label": "选择要删除的分组（其下命令将合并到「默认」）：",
        "dlg.qcmd.group_del_confirm": "删除分组「{target}」？\n该分组下的命令会被移动到「{default}」。",
        "common.confirm_title": "确认",

        # ---------- 默认分组名 ----------
        "qcmd.default_group": "默认",

        # ---------- 关于对话框 / 修改历史 / 功能描述 ----------
        "about.window_title": "关于 {app}",
        "about.version_line": "版本 v{ver} · 作者：{author}",
        "about.intro": "<p>Apple 风格 Windows 串口调试助手，基于 PyQt6 / pyserial 构建。</p>",
        "about.features_title": "支持的功能",
        "about.changelog_title": "修改历史",

        # ---------- 修改历史条目（与 constants.APP_CHANGELOG 对齐） ----------
        "changelog.v132.n1": "固件烧录面板全面国际化（i18n）：所有按钮、分组标题、对话框、验证提示均通过 t() 渲染",
        "changelog.v132.n2": "修复 QGroupBox 标题与内容重叠问题（增加 contentsMargins top=24）",
        "changelog.v132.n3": "4 个配置对话框拆分为独立窗口；菜单项「固件地址」与「烧录选项」对调顺序",
        "changelog.v132.n4": "新增「固件路径」配置组，支持覆盖每个固件 bin 的相对路径",
        "changelog.v131.n1": "新增「接收区缓存上限」配置：配置菜单 → 接收区缓存上限… / Ctrl+Shift+B",
        "changelog.v131.n2": "  - 默认 500000 行（约 500MB），超限自动按 FIFO 丢最旧（Qt 内置支持）",
        "changelog.v131.n3": "  - 0 = 不限制；值持久化到 QSettings，重启生效",
        "changelog.v131.n4": "新增「实时写入日志」开关：配置菜单 → 实时写入日志 / Ctrl+Shift+L",
        "changelog.v131.n5": "  - 勾选后弹选择框让用户选文件，随后每包数据立即 flush 落盘",
        "changelog.v131.n6": "  - 暂停接收时照写（数据不丢失）；上次选的目录会被记住",
        "changelog.v131.n7": "  - 打开时先写入当前接收区快照，保证日志连贯",
        "changelog.v131.n8": "  - 关窗 / 磁盘异常时自动关闭文件句柄",
        "changelog.v130.n1": "新增「日志标记」功能：接收区工具栏 🏷 标记 ▾ 按钮 / Ctrl+Shift+M",
        "changelog.v130.n2": "内置预设：问题开始 / 问题结束 / 异常 / 重要，支持自定义名称 + 任意颜色",
        "changelog.v130.n3": "预设可在「管理预设」中增删改排序，自动持久化到 QSettings",
        "changelog.v130.n4": "支持多个标记共存；本次会话标记列表可双击跳转定位",
        "changelog.v130.n5": "保存日志时标记以明文形式随日志一起导出，便于离线分析",
        "changelog.v130.n6": "新增「快捷键定义」对话框（F1），集中展示全部快捷键",
        "changelog.v130.n7": "About 对话框增加版本号、作者、功能描述与修改历史",
        "changelog.v130.n8": "为「配置 / 工具」菜单的全部功能项补齐快捷键",
        "changelog.v130.n9": "代码可读性优化：在难以理解处补充教学性中文注释",
        "changelog.v120.n1": "标签关闭按钮可见可点：QSS 去除 image:none，改用自定义 QPushButton",
        "changelog.v120.n2": "标题栏按钮改为 Windows 风格（─ ▢ ✕），关闭悬停红 #E81123",
        "changelog.v120.n3": "切换标签时自动把该 Tab 的菜单栏挂到 Shell 顶部，菜单不再丢失",
        "changelog.v110.n1": "引入 MainShell 多标签外壳，单窗口管理多个串口会话",
        "changelog.v110.n2": "SerialToolWindow 支持 embedded=True 嵌入模式",
        "changelog.v110.n3": "新增 Ctrl+T 新建标签、Ctrl+W 关闭标签、Ctrl+Tab 切换标签",
        "changelog.v100.n1": "首发版本：Apple 风格 PyQt6 串口调试助手",
        "changelog.v100.n2": "ASCII/HEX 收发、时间戳、自定义波特率、快捷命令、定时发送",
        "changelog.v100.n3": "接收区查找 + 过滤面板，日志保存",

        # ---------- 标记 / 颜色 / 历史 ----------
        "marker.preset.problem_start": "问题开始",
        "marker.preset.problem_end": "问题结束",
        "marker.preset.exception": "异常",
        "marker.preset.important": "重要",
        "dlg.marker.custom_title": "自定义标记",
        "dlg.marker.custom_label": "标记名称：",
        "dlg.marker.empty_body": "标记名称不能为空。",
        "dlg.marker.color_title": "选择标记颜色",
        "dlg.marker.save_preset_title": "加入预设？",
        "dlg.marker.save_preset_body": "是否把「{name}」保存为预设，便于下次快速插入？",
        "dlg.marker.mgr_title": "管理标记预设",
        "dlg.marker.mgr_intro": "双击可修改名称；「调色」可改颜色；支持添加/删除：",
        "dlg.marker.add_title": "新增预设",
        "dlg.marker.add_label": "名称：",
        "dlg.marker.color_pick_title": "选择颜色",
        "dlg.marker.history_title": "本次会话标记",
        "dlg.marker.history_intro": "双击条目跳转到接收区对应位置；仅当前会话有效。",

        # ---------- 快捷键对话框 ----------
        "dlg.shortcut.title": "快捷键定义",
        "dlg.shortcut.intro": "以下为本工具支持的快捷键，按分类分组：",
        "dlg.shortcut.col_cat": "分类",
        "dlg.shortcut.col_func": "功能",
        "dlg.shortcut.col_key": "快捷键",
        # 快捷键分类
        "sc.cat.file": "文件",
        "sc.cat.config": "配置",
        "sc.cat.view": "视图",
        "sc.cat.tool": "工具",
        "sc.cat.find": "查找",
        "sc.cat.help": "帮助",
        # 快捷键功能名
        "sc.fn.new_window": "新建窗口",
        "sc.fn.new_tab": "新建标签",
        "sc.fn.close_tab_or_window": "关闭当前标签 / 窗口",
        "sc.fn.serial_adv": "串口高级参数",
        "sc.fn.custom_baud": "自定义波特率",
        "sc.fn.qcmd_mgr": "快捷命令管理",
        "sc.fn.display_send": "显示与发送选项",
        "sc.fn.ts_fmt": "时间戳格式",
        "sc.fn.rx_max": "接收区缓存上限",
        "sc.fn.live_log_toggle": "实时写入日志 (开关)",
        "sc.fn.toggle_send": "显示 / 隐藏发送区",
        "sc.fn.toggle_filter": "显示 / 隐藏过滤面板",
        "sc.fn.toggle_serial": "打开 / 关闭串口",
        "sc.fn.send_now": "立即发送",
        "sc.fn.clear_recv": "清空接收区",
        "sc.fn.save_log": "保存日志",
        "sc.fn.refresh_ports": "刷新串口列表",
        "sc.fn.find": "在接收区中查找",
        "sc.fn.find_close": "关闭查找栏",
        "sc.fn.shortcuts": "快捷键定义",

        # ---------- 串口连接错误 ----------
        "msg.no_port_body": "未检测到可用串口",
        "msg.open_failed_title": "打开失败",
        "msg.open_failed_body": "无法打开串口：\n{msg}{hint}",
        "msg.open_failed_hint_busy": "\n\n该端口已被其他程序占用，常见原因：\n  • 已运行了一个 Serial Tool 实例\n  • XCOM / SSCOM / PuTTY / Arduino IDE 等串口工具正在使用\n  • 设备驱动未释放，可拔插一次 USB 设备\n\n建议：关闭其他占用串口的程序后重试。",
        "msg.open_failed_hint_missing": "\n\n端口已不存在，请点击\"刷新\"重新扫描。",
        "msg.serial_error_title": "串口错误",
        "msg.no_open_body": "请先打开串口",
        "msg.hex_invalid_title": "格式错误",
        "msg.hex_invalid_body": "HEX 模式下输入需为 16 进制，例如：01 0A FF",
        "msg.send_failed_title": "发送失败",
        "msg.save_failed_title": "保存失败",
        "msg.empty_filter_body": "过滤区为空，没有可保存的内容",
        "msg.resume_status": "已恢复接收，缓冲 {n} 字节已输出",
        "msg.port_not_detected": "（未检测到串口）",
        "msg.window_n": "窗口 #{n}",

        # ---------- 保存日志 / 过滤 ----------
        "dlg.save_log.title": "保存日志",
        "dlg.save_log.filter": "文本文件 (*.txt);;所有文件 (*.*)",
        "dlg.save_filter.title": "保存过滤日志",
        "dlg.save_filter.filter": "Log Files (*.log *.txt);;All Files (*)",

        # ---------- MainShell ----------
        "shell.title": "{app} · 多会话 · v{ver}",
        "shell.title_label": "{app} · 多会话调试 · v{ver}",
        "shell.session_n": "会话 {n}",
        "shell.keep_one_title": "提示",
        "shell.keep_one_body": "至少保留一个会话标签。如果想退出，请关闭整个窗口。",
        "shell.confirm_close_title": "确认关闭",
        "shell.confirm_close_body": "标签 [{name}] 仍处于连接状态，确认关闭？",
        "shell.rename_title": "重命名标签",
        "shell.rename_label": "新标签名：",
        "shell.confirm_quit_title": "确认退出",
        "shell.confirm_quit_body": "存在仍处于连接状态的会话，确认退出？",

        # ---------- 主窗口标题 ----------
        "win.title_base": "Serial Tool · 串口调试助手",
        "win.title_label": "Serial Tool · 串口调试助手",

        # ---------- About 功能描述 / 修改历史 ----------
        # 用占位符 features.k1...k12 / changelog.v131_n... 维护，避免大块 HTML 翻译
        "features.f1": "多会话标签管理：单窗口承载多个串口会话，支持新建 / 关闭 / 重命名 / 拖动排序",
        "features.f2": "Apple 风格 UI + Windows 风格标题栏控制按钮（最小化 / 最大化 / 关闭）",
        "features.f3": "ASCII / HEX 双向收发，毫秒级时间戳，自定义时间戳格式",
        "features.f4": "默认 + 用户自定义波特率，串口高级参数（数据位 / 校验 / 停止位 / 流控）",
        "features.f5": "定时发送、立即发送、快捷命令分组管理",
        "features.f6": "暂停接收带后台缓冲，恢复后批量回放，避免数据丢失",
        "features.f7": "接收区查找 (Ctrl+F)、过滤面板 (Ctrl+L)、保存日志为文件",
        "features.f8": "接收区缓存上限可配置 (Ctrl+Shift+B)：默认 500k 行，超限自动丢最旧",
        "features.f9": "实时写入日志 (Ctrl+Shift+L)：每包数据立即 flush 到用户选择的文件",
        "features.f10": "日志自定义标记 (Ctrl+Shift+M)：预设可管理，颜色区分，多标记支持，便于圈定问题起止时间",
        "features.f11": "完整快捷键体系（Ctrl+T/W/K/R/S/F/L/E/M/B/D/Enter, F5, F1）",
        "features.f12": "标签级菜单栏：每个会话独立菜单，切换标签自动同步到顶部菜单区",
        "features.f13": "中英文界面切换（语言菜单 / 重启生效）",

        # ---------- 固件烧录面板 ----------
        "flash.btn.refresh": "刷新",
        "flash.tab.title": "固件烧录",
        "flash.btn.browse": "浏览...",
        "flash.btn.program": "开始烧录",
        "flash.btn.stop": "停止",
        "flash.btn.save_cfg": "保存配置",
        "flash.btn.reset": "重置",
        "flash.btn.save_log": "保存日志",
        "flash.btn.clear_log": "清空日志",
        "flash.label.baud": "烧录波特率:",
        "flash.grp.targets": "固件目标 (可多选)",
        "flash.grp.options": "烧录选项",
        "flash.grp.addresses": "固件地址 (烧写偏移，可覆盖默认值)",
        "flash.grp.factory": "MAC / 工厂信息",
        "flash.grp.paths": "固件路径 (相对 Project Root)",
        "flash.opt.erase": "烧录前全片擦除 (--erase-chip)",
        "flash.opt.reboot": "烧录完成后自动复位 (--reboot)",
        "flash.opt.mac": "烧写 MAC / 工厂信息",
        "flash.addr.align_hint": "（必须 8 字节对齐）",
        "flash.factory.btaddr": "BT 地址",
        "flash.factory.bleaddr": "BLE 地址",
        "flash.factory.blename": "BLE 名称",
        "flash.factory.btname": "BT 名称",
        "flash.factory.btcalib": "BT 校准值",
        "flash.path.tooltip": "相对 Project Root 的路径，默认值：{rel}",
        "flash.path.ota": "OTA 固件",
        "flash.path.ap": "M55C0 (AP) 固件",
        "flash.path.apc1": "M55C1 (APC1) 固件",
        "flash.path.bth": "M33C0 (BTH) 固件",
        "flash.path.hifi4": "HIFI4 DSP 固件",
        "flash.path.json": "SMF JSON 配置",
        "flash.path.noapp": "noapp_test 固件",
        "flash.dlg.ok": "确定",
        "flash.dlg.cancel": "取消",
        "flash.dlg.targets_title": "固件目标",
        "flash.dlg.options_title": "烧录选项",
        "flash.dlg.addresses_title": "固件地址",
        "flash.dlg.factory_title": "MAC / 工厂信息",
        "flash.dlg.browse_project": "选择工程根目录",
        "flash.msg.save_failed_title": "保存失败",
        "flash.msg.cfg_saved": "配置已保存至 {path}",
        "flash.msg.reset_title": "重置配置",
        "flash.msg.reset_body": "确定要将所有设置恢复为默认值吗？",
        "flash.msg.cfg_reset": "配置已重置为默认值。",
        "flash.msg.save_log_title": "保存日志",
        "flash.msg.log_empty": "日志为空。",
        "flash.msg.log_saved": "日志已保存至 {path}",
        "flash.msg.addr_invalid_title": "地址无效",
        "flash.msg.addr_invalid_body": "{label} 不是合法的十六进制值: {val}",
        "flash.msg.align_error_title": "对齐错误",
        "flash.msg.align_error_body": "{label} 地址 {addr} 未 8 字节对齐",
        "flash.msg.no_port_title": "缺少串口",
        "flash.msg.no_port_body": "请先选择 COM 口。",
        "flash.msg.tool_missing_title": "工具缺失",
        "flash.msg.tool_missing_body": "未找到 dldtool.exe 或 programmer1700_dual.bin。\n请将它们放在：\n{path}",
        "flash.msg.prj_invalid_title": "工程根目录无效",
        "flash.msg.prj_invalid_body": "工程根目录为空或不存在。",
        "flash.msg.no_target_title": "未选目标",
        "flash.msg.no_target_body": "请至少勾选一个固件目标。",
        "flash.msg.baud_invalid_title": "波特率无效",
        "flash.msg.baud_invalid_body": "下载波特率必须为正整数，当前值: {val}",
        "flash.msg.need_main_window": "固件烧录需要在主程序窗口中使用。",
        "flash.status.started": "开始烧录（共 {n} 步）...",
        "flash.status.done": "完成",
        "flash.status.stopped": "已停止",
        "flash.status.failed": "失败 (rc={rc})",
        "flash.log.stopping": "[stop] 正在终止 dldtool.exe ...",
        "flash.target.all": "A. 全部固件 (BL+OTA+AP+APC1+BTH+HIFI4+JSON+DLL)",
        "flash.target.m55c0": "M. M55C0 (AP) 固件",
        "flash.target.m55c1": "C. M55C1 (APC1) 固件",
        "flash.target.m33c0": "B. M33C0 (BTH) 固件",
        "flash.target.hifi4": "H. HIFI4 DSP 固件",
        "flash.target.json": "J. SMF JSON 配置",
        "flash.target.dll": "D. SMF DLL 库",
        "flash.target.bootloader": "L. Bootloader",
        "flash.target.ota": "O. OTA 固件",
        "flash.target.noapp": "N. noapp_test 固件",
        "flash.target.factory": "F. 仅工厂信息 (AP + BT 地址)",
    },
    # ============================================================
    # English
    # ============================================================
    "en": {
        # ---------- common ----------
        "common.ok": "OK",
        "common.cancel": "Cancel",
        "common.save": "Save",
        "common.close": "Close",
        "common.yes": "Yes",
        "common.no": "No",
        "common.warning": "Warning",
        "common.error": "Error",
        "common.info": "Info",
        "common.confirm": "Confirm",
        "common.success": "Success",

        # ---------- top menus ----------
        "menu.file": "&File",
        "menu.config": "&Config",
        "menu.view": "&View",
        "menu.tool": "&Tool",
        "menu.help": "&Help",
        "menu.language": "Language/语言",

        # ---------- file menu ----------
        "menu.file.new_window": "New Window",
        "menu.file.new_tab": "New Tab",
        "menu.file.close_window": "Close Window",
        "menu.file.close_tab": "Close Tab",

        # ---------- config menu ----------
        "menu.config.serial_advanced": "Serial Advanced…",
        "menu.config.custom_baud": "Custom Baud Rates…",
        "menu.config.quick_cmd": "Quick Commands…",
        "menu.config.display_send": "Display & Send Options…",
        "menu.config.timestamp": "Timestamp Format…",
        "menu.config.rx_max": "RX Buffer Limit…",
        "menu.config.live_log": "Live Log to File",

        # ---------- view menu ----------
        "menu.view.send_panel": "Show Send Panel",
        "menu.view.filter_panel": "Show Filter Panel",

        # ---------- tool menu ----------
        "menu.tool.connect_toggle": "Open / Close Serial",
        "menu.tool.send_now": "Send Now",
        "menu.tool.clear_recv": "Clear Receive Area",
        "menu.tool.save_log": "Save Log…",
        "menu.tool.refresh_ports": "Refresh Port List",
        "menu.tool.flash_group": "Firmware Flash",
        "menu.tool.flash": "Launch Firmware Flasher…",
        "menu.tool.flash_config": "Config…",
        "menu.tool.flash_cfg_targets": "Firmware Targets…",
        "menu.tool.flash_cfg_options": "Flash Options…",
        "menu.tool.flash_cfg_addresses": "Flash Addresses…",
        "menu.tool.flash_cfg_factory": "MAC / Factory Info…",

        # ---------- help menu ----------
        "menu.help.shortcuts": "Shortcut Reference…",
        "menu.help.about": "About Serial Tool",

        # ---------- language menu ----------
        "menu.lang.zh": "中文",
        "menu.lang.en": "English",
        "msg.lang.restart_title": "Restart Required",
        "msg.lang.restart_body": "Language switched to: {name}\n\nPlease close and reopen the application for all UI elements to take effect.",

        # ---------- status bar ----------
        "status.disconnected": "Disconnected",
        "status.connected": "Connected: {port} @ {baud}",
        "status.connected_short": "Connected",
        "status.paused": "Receive paused (buffered {n} bytes)",
        "status.live_log_off": "Live Log: Off",
        "status.live_log_on": "Live Log: {name}",
        "status.tip.live_log_on": "Writing in real-time: {name}",
        "status.tip.live_log_off": "Live log is off",
        "status.counter": "RX: {rx} B    TX: {tx} B",
        "status.marker_inserted": "Marker inserted: {name} @ {ts}",
        "status.saved": "Saved: {name}",

        # ---------- rx max dialog ----------
        "dlg.rx_max.title": "RX Buffer Limit",
        "dlg.rx_max.label": "Max retained lines (0 = unlimited; recommended 100,000 ~ 1,000,000):\nCurrent: {cur}",
        "dlg.rx_max.unlimited": "Unlimited",

        # ---------- live log ----------
        "dlg.live_log.choose_title": "Choose Live Log File",
        "dlg.live_log.filter": "Text files (*.txt);;All files (*.*)",
        "msg.live_log.open_failed": "Failed to open log file",
        "msg.live_log.write_failed_title": "Live log write failed",
        "msg.live_log.write_failed_body": "Live log has been stopped.\nReason: {err}",
        "live_log.header": "\n===== Live Log Started {ts} port={port} baud={baud} =====\n",
        "live_log.footer": "\n===== Live Log Stopped {ts} bytes_written={n} =====\n",

        # ---------- about / shortcuts ----------
        "about.title": "About {app}",
        "shortcut.title": "Shortcut Reference",

        # ---------- toolbar buttons ----------
        "btn.refresh": "Refresh",
        "btn.open_serial": "Open Serial",
        "btn.close_serial": "Close Serial",
        "btn.pause_recv": "⏸ Pause RX",
        "btn.resume_recv": "▶ Resume RX",
        "btn.find": "🔍 Find",
        "btn.filter": "🧪 Filter",
        "btn.marker": "🏷 Marker ▾",
        "btn.clear": "Clear",
        "btn.save_log": "Save Log",
        "btn.add": "Add",
        "btn.add_plus": "＋ Add",
        "btn.del": "Delete",
        "btn.del_selected": "Delete Selected",
        "btn.del_all": "Delete All",
        "btn.new": "New",
        "btn.edit": "Edit",
        "btn.move_up": "Up",
        "btn.move_down": "Down",
        "btn.move_up_arrow": "↑ Up",
        "btn.move_down_arrow": "↓ Down",
        "btn.color_picker": "🎨 Color",
        "btn.custom_marker": "＋ Custom Marker…",
        "btn.manage_presets": "Manage Presets…",
        "btn.session_markers": "Session Markers ({n})…",

        # ---------- label / placeholder ----------
        "label.port": "Port",
        "label.baud": "Baud",
        "label.find": "Find:",
        "label.filter": "Filter:",
        "label.zero_lines": "0 lines",
        "label.lines_n": "{n} lines",
        "tip.add_custom_baud": "Add custom baud rate",
        "tip.pause_recv": "While paused, data is still read & buffered; flushed in bulk on resume",
        "tip.find": "Press Ctrl+F to open the find bar",
        "tip.filter": "Press Ctrl+L to toggle the filter panel (matched lines shown live)",
        "tip.marker": "Insert a colored banner marker for problem framing (Ctrl+Shift+M)",
        "tip.find_case": "Match case",
        "tip.find_word": "Whole word",
        "tip.find_prev": "Previous (Shift+Enter)",
        "tip.find_next": "Next (Enter)",
        "tip.find_close": "Close (Esc)",
        "tip.filter_case": "Match case",
        "tip.filter_regex": "Use Python regex",
        "tip.filter_invert": "Invert match: show lines NOT containing the keyword",
        "tip.clear_filter": "Clear filter view only",
        "tip.save_filter": "Save filtered log",
        "tip.new_tab": "New session tab (Ctrl+T)",
        "tip.close_tab": "Close this tab (Ctrl+W)",
        "ph.find": "Type a keyword. Enter for next, Shift+Enter for previous.",
        "ph.filter": "Keywords separated by | ; per-line match; live update",
        "ph.cmd_name": "Button label, e.g. Reset",
        "ph.cmd_content": "ASCII: type text\nHEX: separate bytes by space, e.g. 01 0A FF",

        # ---------- recv title / filter labels ----------
        "section.recv": "Received Data",
        "section.send": "Send Data",
        "ph.send": "Type content to send...   With HEX TX checked, enter: 01 02 0A FF",
        "btn.send": "Send",
        "label.group": "Group",
        "btn.qcmd_manage": "⚙ Manage",
        "qcmd.empty_group": "No commands in group \"{group}\". Click \"Manage\" to add…",
        "qcmd.empty_all": "Click \"Manage\" on the right to add quick commands…",
        "qcmd.btn_tip": "Group: {group}\nContent: {cmd}\nMode: {mode}\nLeft-click: send / Right-click: edit",
        "qcmd.btn_tip_nl": ", append \\r\\n",
        "qcmd.tip_left_right": "Left-click: send / Right-click: edit",
        "msg.qcmd_format_title": "Format error",
        "msg.qcmd_format_body": "Quick command \"{name}\" has invalid HEX content. Expected like: 01 0A FF",
        "msg.hex_invalid_body": "HEX mode input must be hexadecimal, e.g. 01 0A FF",
        "dlg.qcmd.edit_title": "Edit Quick Command",
        "dlg.qcmd.new_title": "New Quick Command",
        "win.title_n": "Window #{n}",
        "btn.pause_recv_resume": "▶ Resume RX",
        "msg.resumed": "Receive resumed; flushed {n} buffered bytes",
        "find.case": "Aa",
        "find.word": "Word",
        "find.cycled": "Wrapped",
        "find.not_found": "Not found",
        "filter.regex": "Regex",
        "filter.invert": "Invert",
        "filter.tip_open": "Filter is on. Matching lines from the receive area will appear here in real time.",

        # ---------- custom baud dialog ----------
        "dlg.add_baud.title": "Add Custom Baud Rate",
        "dlg.add_baud.label": "Enter baud rate (e.g. 250000):",
        "dlg.add_baud.invalid_title": "Invalid input",
        "dlg.add_baud.invalid_body": "Baud rate must be a positive integer.",
        "dlg.add_baud.dup_body": "Baud rate {n} already exists.",
        "dlg.baud_mgr.title": "Custom Baud Rate Manager",
        "dlg.baud_mgr.intro": "User-added baud rates (built-in standard rates excluded):",
        "dlg.baud_mgr.confirm_clear": "Clear all custom baud rates?",

        # ---------- serial advanced ----------
        "dlg.serial_adv.title": "Serial Advanced",
        "dlg.serial_adv.data_bits": "Data bits",
        "dlg.serial_adv.parity": "Parity",
        "dlg.serial_adv.stop_bits": "Stop bits",
        "dlg.serial_adv.flow": "Flow",

        # ---------- display & send dialog ----------
        "dlg.display.title": "Display & Send Options",
        "dlg.display.hex_recv": "HEX RX",
        "dlg.display.timestamp": "Show timestamp",
        "dlg.display.autoscroll": "Auto-scroll",
        "dlg.display.hex_send": "HEX TX",
        "dlg.display.newline": "Append \\r\\n on send",
        "dlg.display.timer": "Timed sending",

        # ---------- timestamp format dialog ----------
        "dlg.ts.title": "Timestamp Format",
        "dlg.ts.intro": "Choose the timestamp format used in the log:",
        "dlg.ts.row": "{label}      sample: {sample}",

        # ---------- timestamp labels ----------
        "ts.fmt.hms": "h:m:s",
        "ts.fmt.hms_ms": "h:m:s.ms",
        "ts.fmt.ymd_hms_ms": "Y-M-D h:m:s.ms",
        "ts.fmt.ymd_hms_ms_slash": "Y/M/D h:m:s.ms",
        "ts.fmt.md_hms_ms": "M-D h:m:s.ms",
        "ts.fmt.unix_ms": "Unix milliseconds",

        # ---------- parity / flow ----------
        "parity.no": "No / None",
        "parity.odd": "Odd",
        "parity.even": "Even",
        "parity.mark": "Mark",
        "parity.space": "Space",
        "flow.none": "None",
        "flow.rtscts": "RTS/CTS",
        "flow.xonxoff": "XON/XOFF",
        "flow.dsrdtr": "DSR/DTR",

        # ---------- quick command dialog ----------
        "dlg.qcmd.title": "Quick Commands",
        "dlg.qcmd.intro": "Quick commands (double-click to edit):",
        "dlg.qcmd.col_name": "Name",
        "dlg.qcmd.col_group": "Group",
        "dlg.qcmd.col_mode": "Mode",
        "dlg.qcmd.col_content": "Content",
        "dlg.qcmd.group_label": "Group:",
        "dlg.qcmd.group_new": "New Group",
        "dlg.qcmd.group_rename": "Rename Group",
        "dlg.qcmd.group_del": "Delete Group",
        "dlg.qcmd.confirm_del": "Delete \"{name}\"?",
        "dlg.qcmd.field_name": "Name",
        "dlg.qcmd.field_group": "Group",
        "dlg.qcmd.field_cmd": "Command",
        "dlg.qcmd.hex_mode": "HEX mode",
        "dlg.qcmd.append_nl": "Append \\r\\n in ASCII mode",
        "dlg.qcmd.unnamed": "Unnamed",
        "dlg.qcmd.group_empty_title": "Info",
        "dlg.qcmd.group_empty_body": "Group name cannot be empty",
        "dlg.qcmd.group_dup_body": "Group \"{name}\" already exists",
        "dlg.qcmd.group_created_title": "Created",
        "dlg.qcmd.group_created_body": "Group \"{name}\" selected.\nNew commands will be added to this group.",
        "dlg.qcmd.group_new_title": "New Group",
        "dlg.qcmd.group_new_label": "Group name:",
        "dlg.qcmd.group_rename_title": "Rename Group",
        "dlg.qcmd.group_pick_label": "Select a group to rename:",
        "dlg.qcmd.group_rename_label": "Rename \"{old}\" to:",
        "dlg.qcmd.group_no_other_body": "No groups other than \"{name}\".",
        "dlg.qcmd.group_del_pick_label": "Select a group to delete (commands will be moved to \"Default\"):",
        "dlg.qcmd.group_del_confirm": "Delete group \"{target}\"?\nIts commands will be moved to \"{default}\".",
        "common.confirm_title": "Confirm",

        # ---------- default group name ----------
        "qcmd.default_group": "Default",

        # ---------- about ----------
        "about.window_title": "About {app}",
        "about.version_line": "Version v{ver} · Author: {author}",
        "about.intro": "<p>An Apple-styled Windows serial tool built on PyQt6 / pyserial.</p>",
        "about.features_title": "Features",
        "about.changelog_title": "Changelog",

        # ---------- changelog entries (aligned with constants.APP_CHANGELOG) ----------
        "changelog.v132.n1": "Full i18n for Firmware Flash panel: all buttons, group titles, dialogs, and validation messages rendered via t()",
        "changelog.v132.n2": "Fixed QGroupBox title overlapping content (added contentsMargins top=24)",
        "changelog.v132.n3": "Split 4 config dialogs into separate windows; swapped menu order of Flash Addresses / Flash Options",
        "changelog.v132.n4": "Added Firmware Paths config group to override relative paths for each firmware bin",
        "changelog.v131.n1": "Added \"RX buffer limit\" config: Config → RX buffer limit… / Ctrl+Shift+B",
        "changelog.v131.n2": "  - Default 500000 lines (~500MB); oldest lines are dropped via FIFO once full (built into Qt)",
        "changelog.v131.n3": "  - 0 = unlimited; value persisted in QSettings, applied on next launch",
        "changelog.v131.n4": "Added \"Live log\" toggle: Config → Live log / Ctrl+Shift+L",
        "changelog.v131.n5": "  - Checking it opens a file picker, then every packet is flushed to disk immediately",
        "changelog.v131.n6": "  - Keeps logging while RX is paused (no data loss); last used directory is remembered",
        "changelog.v131.n7": "  - On open, a snapshot of the current receive area is written first for continuity",
        "changelog.v131.n8": "  - File handle is released automatically on window close / disk errors",
        "changelog.v130.n1": "New \"Log Markers\" feature: 🏷 Marker ▾ button in the receive toolbar / Ctrl+Shift+M",
        "changelog.v130.n2": "Built-in presets: Problem Start / End / Exception / Important, with custom name & color",
        "changelog.v130.n3": "Manage presets dialog lets you add / remove / edit / reorder; persisted to QSettings",
        "changelog.v130.n4": "Multiple markers can coexist; session marker list supports double-click jump",
        "changelog.v130.n5": "Markers are exported as plain text alongside the log for offline analysis",
        "changelog.v130.n6": "New \"Shortcut Reference\" dialog (F1) listing all shortcuts in one place",
        "changelog.v130.n7": "About dialog now shows version, author, features and changelog",
        "changelog.v130.n8": "Added shortcuts for every item in the Config / Tool menus",
        "changelog.v130.n9": "Readability improvement: tutorial-style comments added where logic is non-obvious",
        "changelog.v120.n1": "Tab close buttons are now visible & clickable: QSS drops image:none, custom QPushButton used",
        "changelog.v120.n2": "Title bar buttons use Windows style (─ ▢ ✕); close button turns red (#E81123) on hover",
        "changelog.v120.n3": "Switching tabs re-attaches that tab's menu bar to the Shell top so menus never disappear",
        "changelog.v110.n1": "Introduced MainShell multi-tab host — multiple serial sessions in a single window",
        "changelog.v110.n2": "SerialToolWindow supports embedded=True for being hosted as a tab widget",
        "changelog.v110.n3": "Added Ctrl+T new tab, Ctrl+W close tab, Ctrl+Tab next tab",
        "changelog.v100.n1": "Initial release: Apple-styled PyQt6 serial debugging helper",
        "changelog.v100.n2": "ASCII/HEX TX/RX, timestamps, custom baud rates, quick commands, timed send",
        "changelog.v100.n3": "Receive area Find + Filter panel, log save",

        # ---------- markers ----------
        "marker.preset.problem_start": "Problem Start",
        "marker.preset.problem_end": "Problem End",
        "marker.preset.exception": "Exception",
        "marker.preset.important": "Important",
        "dlg.marker.custom_title": "Custom Marker",
        "dlg.marker.custom_label": "Marker name:",
        "dlg.marker.empty_body": "Marker name cannot be empty.",
        "dlg.marker.color_title": "Pick marker color",
        "dlg.marker.save_preset_title": "Save as preset?",
        "dlg.marker.save_preset_body": "Save \"{name}\" as a preset for quick insertion next time?",
        "dlg.marker.mgr_title": "Manage Marker Presets",
        "dlg.marker.mgr_intro": "Double-click to rename; \"Color\" to change color; add/remove supported:",
        "dlg.marker.add_title": "Add Preset",
        "dlg.marker.add_label": "Name:",
        "dlg.marker.color_pick_title": "Pick color",
        "dlg.marker.history_title": "Session Markers",
        "dlg.marker.history_intro": "Double-click an entry to jump in the receive area; valid for current session only.",

        # ---------- shortcuts dialog ----------
        "dlg.shortcut.title": "Shortcut Reference",
        "dlg.shortcut.intro": "Shortcuts supported by this tool, grouped by category:",
        "dlg.shortcut.col_cat": "Category",
        "dlg.shortcut.col_func": "Function",
        "dlg.shortcut.col_key": "Shortcut",
        "sc.cat.file": "File",
        "sc.cat.config": "Config",
        "sc.cat.view": "View",
        "sc.cat.tool": "Tool",
        "sc.cat.find": "Find",
        "sc.cat.help": "Help",
        "sc.fn.new_window": "New Window",
        "sc.fn.new_tab": "New Tab",
        "sc.fn.close_tab_or_window": "Close current tab / window",
        "sc.fn.serial_adv": "Serial Advanced",
        "sc.fn.custom_baud": "Custom Baud",
        "sc.fn.qcmd_mgr": "Quick Commands",
        "sc.fn.display_send": "Display & Send",
        "sc.fn.ts_fmt": "Timestamp format",
        "sc.fn.rx_max": "RX buffer limit",
        "sc.fn.live_log_toggle": "Live log (toggle)",
        "sc.fn.toggle_send": "Show / hide send panel",
        "sc.fn.toggle_filter": "Show / hide filter panel",
        "sc.fn.toggle_serial": "Open / close serial",
        "sc.fn.send_now": "Send now",
        "sc.fn.clear_recv": "Clear receive area",
        "sc.fn.save_log": "Save log",
        "sc.fn.refresh_ports": "Refresh port list",
        "sc.fn.find": "Find in receive area",
        "sc.fn.find_close": "Close find bar",
        "sc.fn.shortcuts": "Shortcut reference",

        # ---------- serial open errors ----------
        "msg.no_port_body": "No serial port available",
        "msg.open_failed_title": "Open failed",
        "msg.open_failed_body": "Failed to open serial port:\n{msg}{hint}",
        "msg.open_failed_hint_busy": "\n\nThis port is in use by another program. Common causes:\n  • Another Serial Tool instance is running\n  • XCOM / SSCOM / PuTTY / Arduino IDE is using it\n  • Driver is not released — try replug the USB device\n\nClose the conflicting program and retry.",
        "msg.open_failed_hint_missing": "\n\nThe port no longer exists. Click \"Refresh\" to rescan.",
        "msg.serial_error_title": "Serial Error",
        "msg.no_open_body": "Please open the serial port first",
        "msg.hex_invalid_title": "Format error",
        "msg.hex_invalid_body": "In HEX mode, input must be hex bytes, e.g. 01 0A FF",
        "msg.send_failed_title": "Send failed",
        "msg.save_failed_title": "Save failed",
        "msg.empty_filter_body": "Filter view is empty, nothing to save",
        "msg.resume_status": "Receive resumed, {n} bytes flushed from buffer",
        "msg.port_not_detected": "(no serial port detected)",
        "msg.window_n": "Window #{n}",

        # ---------- save log / filter save ----------
        "dlg.save_log.title": "Save Log",
        "dlg.save_log.filter": "Text files (*.txt);;All files (*.*)",
        "dlg.save_filter.title": "Save Filtered Log",
        "dlg.save_filter.filter": "Log Files (*.log *.txt);;All Files (*)",

        # ---------- MainShell ----------
        "shell.title": "{app} · Multi-session · v{ver}",
        "shell.title_label": "{app} · Multi-session · v{ver}",
        "shell.session_n": "Session {n}",
        "shell.keep_one_title": "Info",
        "shell.keep_one_body": "Keep at least one session tab open. To exit, close the whole window.",
        "shell.confirm_close_title": "Confirm close",
        "shell.confirm_close_body": "Tab [{name}] is still connected. Close it?",
        "shell.rename_title": "Rename Tab",
        "shell.rename_label": "New tab name:",
        "shell.confirm_quit_title": "Confirm quit",
        "shell.confirm_quit_body": "Some sessions are still connected. Quit anyway?",

        # ---------- main window title ----------
        "win.title_base": "Serial Tool · Debug Assistant",
        "win.title_label": "Serial Tool · Debug Assistant",

        # ---------- features ----------
        "features.f1": "Multi-session tabs: one window hosting many serial sessions; new / close / rename / drag-reorder",
        "features.f2": "Apple-style UI + Windows-style title bar buttons (min / max / close)",
        "features.f3": "ASCII / HEX bidirectional I/O, ms-resolution timestamps, customizable formats",
        "features.f4": "Default + user-defined baud rates; advanced params (data / parity / stop / flow)",
        "features.f5": "Timed send, send-now, grouped quick commands",
        "features.f6": "Pause RX with background buffer, replay on resume; no data lost",
        "features.f7": "Find (Ctrl+F), filter panel (Ctrl+L), save log to file",
        "features.f8": "Configurable RX buffer limit (Ctrl+Shift+B): default 500k lines, FIFO overflow",
        "features.f9": "Live log to file (Ctrl+Shift+L): each packet flushed to a user-chosen file",
        "features.f10": "Custom log markers (Ctrl+Shift+M): managed presets, colors, multi-marker, frame issue windows",
        "features.f11": "Full shortcut suite (Ctrl+T/W/K/R/S/F/L/E/M/B/D/Enter, F5, F1)",
        "features.f12": "Per-tab menu bar: each session has its own menu, synced to the top bar on tab switch",
        "features.f13": "Chinese / English UI switch (Language menu, restart to apply)",

        # ---------- firmware flash panel ----------
        "flash.btn.refresh": "Refresh",
        "flash.tab.title": "Firmware Flash",
        "flash.btn.browse": "Browse...",
        "flash.btn.program": "Start Flash",
        "flash.btn.stop": "Stop",
        "flash.btn.save_cfg": "Save Config",
        "flash.btn.reset": "Reset",
        "flash.btn.save_log": "Save Log",
        "flash.btn.clear_log": "Clear Log",
        "flash.label.baud": "Flash Baud Rate:",
        "flash.grp.targets": "Firmware Targets (multi-select)",
        "flash.grp.options": "Flash Options",
        "flash.grp.addresses": "Flash Addresses (offsets, override defaults)",
        "flash.grp.factory": "MAC / Factory Info",
        "flash.grp.paths": "Firmware Paths (relative to Project Root)",
        "flash.opt.erase": "Erase chip before flash (--erase-chip)",
        "flash.opt.reboot": "Auto reboot after flash (--reboot)",
        "flash.opt.mac": "Program MAC / Factory Info",
        "flash.addr.align_hint": " (must be 8-byte aligned)",
        "flash.factory.btaddr": "BT Address",
        "flash.factory.bleaddr": "BLE Address",
        "flash.factory.blename": "BLE Name",
        "flash.factory.btname": "BT Name",
        "flash.factory.btcalib": "BT Calibration",
        "flash.path.tooltip": "Path relative to Project Root, default: {rel}",
        "flash.path.ota": "OTA Firmware",
        "flash.path.ap": "M55C0 (AP) Firmware",
        "flash.path.apc1": "M55C1 (APC1) Firmware",
        "flash.path.bth": "M33C0 (BTH) Firmware",
        "flash.path.hifi4": "HIFI4 DSP Firmware",
        "flash.path.json": "SMF JSON Config",
        "flash.path.noapp": "noapp_test Firmware",
        "flash.dlg.ok": "OK",
        "flash.dlg.cancel": "Cancel",
        "flash.dlg.targets_title": "Firmware Targets",
        "flash.dlg.options_title": "Flash Options",
        "flash.dlg.addresses_title": "Flash Addresses",
        "flash.dlg.factory_title": "MAC / Factory Info",
        "flash.dlg.browse_project": "Select Project Root",
        "flash.msg.save_failed_title": "Save Failed",
        "flash.msg.cfg_saved": "Config saved to {path}",
        "flash.msg.reset_title": "Reset Config",
        "flash.msg.reset_body": "Are you sure you want to reset all settings to defaults?",
        "flash.msg.cfg_reset": "Config has been reset to defaults.",
        "flash.msg.save_log_title": "Save Log",
        "flash.msg.log_empty": "Log is empty.",
        "flash.msg.log_saved": "Log saved to {path}",
        "flash.msg.addr_invalid_title": "Invalid Address",
        "flash.msg.addr_invalid_body": "{label} is not a valid hex value: {val}",
        "flash.msg.align_error_title": "Alignment Error",
        "flash.msg.align_error_body": "{label} address {addr} is not 8-byte aligned",
        "flash.msg.no_port_title": "No COM Port",
        "flash.msg.no_port_body": "Please select a COM port first.",
        "flash.msg.tool_missing_title": "Tool Missing",
        "flash.msg.tool_missing_body": "Cannot find dldtool.exe or programmer1700_dual.bin.\nPlease place them in:\n{path}",
        "flash.msg.prj_invalid_title": "Invalid Project Root",
        "flash.msg.prj_invalid_body": "Project root is empty or does not exist.",
        "flash.msg.no_target_title": "No Target Selected",
        "flash.msg.no_target_body": "Please select at least one firmware target.",
        "flash.msg.baud_invalid_title": "Invalid Baud Rate",
        "flash.msg.baud_invalid_body": "Flash baud rate must be a positive integer, current: {val}",
        "flash.msg.need_main_window": "Firmware flash requires the main application window.",
        "flash.status.started": "Flashing ({n} steps)...",
        "flash.status.done": "Done",
        "flash.status.stopped": "Stopped",
        "flash.status.failed": "Failed (rc={rc})",
        "flash.log.stopping": "[stop] Stopping dldtool.exe ...",
        "flash.target.all": "A. All Firmware (BL+OTA+AP+APC1+BTH+HIFI4+JSON+DLL)",
        "flash.target.m55c0": "M. M55C0 (AP) Firmware",
        "flash.target.m55c1": "C. M55C1 (APC1) Firmware",
        "flash.target.m33c0": "B. M33C0 (BTH) Firmware",
        "flash.target.hifi4": "H. HIFI4 DSP Firmware",
        "flash.target.json": "J. SMF JSON Config",
        "flash.target.dll": "D. SMF DLL Library",
        "flash.target.bootloader": "L. Bootloader",
        "flash.target.ota": "O. OTA Firmware",
        "flash.target.noapp": "N. noapp_test Firmware",
        "flash.target.factory": "F. Factory Info Only (AP + BT Address)",
    },
}


# ---------- 公共 API ----------
def init() -> str:
    """从 QSettings 读取上次保存的语言并应用到本进程。
    返回当前生效的语言代码。
    """
    global _current_lang
    settings = QSettings("SerialTool", "SerialTool")
    raw = settings.value(LANGUAGE_KEY, DEFAULT_LANGUAGE, type=str)
    if raw not in SUPPORTED_LANGUAGES:
        raw = DEFAULT_LANGUAGE
    _current_lang = raw
    return _current_lang


def get_language() -> str:
    """获取当前进程语言代码。"""
    return _current_lang


def set_language(code: str) -> None:
    """切换语言并写入 QSettings；UI 需重启才能完整生效。"""
    global _current_lang
    if code not in SUPPORTED_LANGUAGES:
        return
    _current_lang = code
    settings = QSettings("SerialTool", "SerialTool")
    settings.setValue(LANGUAGE_KEY, code)
    settings.sync()


def t(key: str, **kwargs: Any) -> str:
    """翻译入口：t("menu.file") / t("status.connected", port="COM4", baud=115200)
    未命中 key 时返回 key 本身，方便开发期发现漏翻。
    """
    table = TR.get(_current_lang) or TR[DEFAULT_LANGUAGE]
    text = table.get(key)
    if text is None:
        # 兜底回中文，再兜底返回 key
        text = TR[DEFAULT_LANGUAGE].get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError):
            return text
    return text
