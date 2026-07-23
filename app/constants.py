"""全局常量定义。
教学要点：
    - 把"不变量"集中放在一个文件，方便日后改默认值时一眼定位
    - 模块顶层不写副作用代码（不调任何 IO），保证 import 速度
"""
from __future__ import annotations


# ============================================================
# 应用元信息：版本号、作者、功能说明、修改历史
# ------------------------------------------------------------
# 注意：版本号采用语义化版本（SemVer）—— MAJOR.MINOR.PATCH
#   - MAJOR：不兼容的接口变更
#   - MINOR：向下兼容的新功能
#   - PATCH：向下兼容的 bug 修复
# 修改历史按"由新到旧"排列，最新版本永远位于第一个元素。
# ============================================================
APP_NAME = "Serial Tool"
APP_VERSION = "1.3.2"
APP_AUTHOR = "高艳峰"

# 功能描述：存放 i18n key，About 对话框通过 t() 渲染
APP_FEATURES: list[str] = [
    "features.f1",
    "features.f2",
    "features.f3",
    "features.f4",
    "features.f5",
    "features.f6",
    "features.f7",
    "features.f8",
    "features.f9",
    "features.f10",
    "features.f11",
    "features.f12",
    "features.f13",
]

# 修改历史：(版本号, 发布日期, [变更条目 i18n key])
# 教学要点：条目文案通过 i18n 渲染（key 命名：changelog.v<ver>.n<idx>）
APP_CHANGELOG: list[tuple[str, str, list[str]]] = [
    ("1.3.2", "2026-05-13", [
        "changelog.v132.n1",
        "changelog.v132.n2",
        "changelog.v132.n3",
        "changelog.v132.n4",
    ]),
    ("1.3.1", "2026-05-12", [
        "changelog.v131.n1",
        "changelog.v131.n2",
        "changelog.v131.n3",
        "changelog.v131.n4",
        "changelog.v131.n5",
        "changelog.v131.n6",
        "changelog.v131.n7",
        "changelog.v131.n8",
    ]),
    ("1.3.0", "2026-05-11", [
        "changelog.v130.n1",
        "changelog.v130.n2",
        "changelog.v130.n3",
        "changelog.v130.n4",
        "changelog.v130.n5",
        "changelog.v130.n6",
        "changelog.v130.n7",
        "changelog.v130.n8",
        "changelog.v130.n9",
    ]),
    ("1.2.0", "2026-05-11", [
        "changelog.v120.n1",
        "changelog.v120.n2",
        "changelog.v120.n3",
    ]),
    ("1.1.0", "2026-05-11", [
        "changelog.v110.n1",
        "changelog.v110.n2",
        "changelog.v110.n3",
    ]),
    ("1.0.0", "2026-05-10", [
        "changelog.v100.n1",
        "changelog.v100.n2",
        "changelog.v100.n3",
    ]),
]


# ---------- 串口参数 ----------
DEFAULT_BAUD_RATES = [
    "300", "600", "1200", "2400", "4800", "9600", "14400", "19200",
    "38400", "57600", "115200", "230400", "460800", "921600",
    "1000000", "1500000", "2000000", "3000000",
]
DATA_BITS = ["5", "6", "7", "8"]
# PARITIES / FLOW_CONTROLS 第一字段为 i18n key，使用方通过 t() 渲染显示
PARITIES = [("parity.no", "N"), ("parity.odd", "O"), ("parity.even", "E"),
            ("parity.mark", "M"), ("parity.space", "S")]
STOP_BITS = [("1", 1), ("1.5", 1.5), ("2", 2)]
FLOW_CONTROLS = [("flow.none", "NONE"), ("flow.rtscts", "RTS/CTS"),
                 ("flow.xonxoff", "XON/XOFF"), ("flow.dsrdtr", "DSR/DTR")]


# ---------- 时间戳格式 ----------
# 第一字段为 i18n key，使用方通过 t() 渲染显示
TS_FORMATS = [
    ("ts.fmt.hms",              "%H:%M:%S"),
    ("ts.fmt.hms_ms",           "%H:%M:%S.%f"),
    ("ts.fmt.ymd_hms_ms",       "%Y-%m-%d %H:%M:%S.%f"),
    ("ts.fmt.ymd_hms_ms_slash", "%Y/%m/%d %H:%M:%S.%f"),
    ("ts.fmt.md_hms_ms",        "%m-%d %H:%M:%S.%f"),
    ("ts.fmt.unix_ms",          "UNIX_MS"),
]


# ---------- 快捷命令 ----------
# 默认分组 key（中文显示由 i18n 渲染：t("qcmd.default_group")）
DEFAULT_QUICK_GROUP = "默认"


# ---------- 暂停接收的缓冲上限（字节） ----------
# 暂停期间允许后台缓冲的最大字节数；超过后丢弃最旧数据，避免内存爆炸
RX_PAUSE_BUFFER_MAX = 2 * 1024 * 1024  # 2 MiB


# ---------- 接收区可视文本上限（行） ----------
# QPlainTextEdit 的 block = 一行。设置 setMaximumBlockCount(n) 后超限自动丢最旧
# 0 = 不限制（内存可能持续增长，仅高级用户手动选用）
# 默认 500000 行，按一行约 1KB 估算约占 500MB，适合整夜抓日志
DEFAULT_RX_MAX_LINES = 500_000
# QSettings 中持久化的 key
RX_MAX_LINES_KEY = "rx/max_lines"


# ---------- 实时日志 ----------
# 记住用户上次选择的实时日志目录（QSettings key）
LIVE_LOG_LAST_DIR_KEY = "live_log/last_dir"
