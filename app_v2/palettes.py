"""终端色彩方案。

每套方案含：
    背景 bg / 前景 fg / 边框 border / 选区 selection
    ANSI 16 色覆写（可为 None 表示沿用 terminal_view 默认映射）

设计要点：为什么用字典 + 函数而非 dataclass？
    方案结构简单、字段有限；dict 直接支持 JSON 导入导出（未来做"导入主题"功能）。
    终端视图消费时只挑需要的键，容错强。
"""

from __future__ import annotations

from typing import Dict


PALETTES: Dict[str, dict] = {
    "default": {
        "label": "默认（浅）",
        "bg": "#FFFFFF",
        "fg": "#1C1C1E",
        "border": "#E5E5EA",
        "selection": "#B3D7FF",
        "ansi": None,  # 沿用 _COLOR_MAP
    },
    "dark": {
        "label": "深色",
        "bg": "#1E1E1E",
        "fg": "#DCDCDC",
        "border": "#3C3C3C",
        "selection": "#264F78",
        "ansi": {
            "black": "#000000", "red": "#F44747", "green": "#6A9955",
            "brown": "#CE9178", "blue": "#569CD6", "magenta": "#C586C0",
            "cyan": "#4EC9B0", "white": "#D4D4D4",
            "brightblack": "#808080", "brightred": "#F44747",
            "brightgreen": "#B5CEA8", "brightbrown": "#D7BA7D",
            "brightblue": "#9CDCFE", "brightmagenta": "#C586C0",
            "brightcyan": "#4EC9B0", "brightwhite": "#FFFFFF",
            "yellow": "#D7BA7D", "brightyellow": "#FFD60A",
        },
    },
    "solarized_dark": {
        "label": "Solarized Dark",
        "bg": "#002B36",
        "fg": "#839496",
        "border": "#073642",
        "selection": "#073642",
        "ansi": {
            "black": "#073642", "red": "#DC322F", "green": "#859900",
            "brown": "#B58900", "blue": "#268BD2", "magenta": "#D33682",
            "cyan": "#2AA198", "white": "#EEE8D5",
            "brightblack": "#586E75", "brightred": "#CB4B16",
            "brightgreen": "#586E75", "brightbrown": "#657B83",
            "brightblue": "#839496", "brightmagenta": "#6C71C4",
            "brightcyan": "#93A1A1", "brightwhite": "#FDF6E3",
            "yellow": "#B58900", "brightyellow": "#B58900",
        },
    },
    "matrix": {
        "label": "Matrix",
        "bg": "#000000",
        "fg": "#00FF41",
        "border": "#003B00",
        "selection": "#007A2B",
        "ansi": {
            "black": "#000000", "red": "#008F11", "green": "#00FF41",
            "brown": "#00B62A", "blue": "#00A32A", "magenta": "#00D63D",
            "cyan": "#00C236", "white": "#00FF41",
            "brightblack": "#003B00", "brightred": "#00FF41",
            "brightgreen": "#8AFFA4", "brightbrown": "#00FF41",
            "brightblue": "#00FF41", "brightmagenta": "#00FF41",
            "brightcyan": "#00FF41", "brightwhite": "#BFFFBF",
            "yellow": "#00FF41", "brightyellow": "#BFFFBF",
        },
    },
}


def get_palette(name: str) -> dict:
    """查一套方案；未知名回退 default。"""
    return PALETTES.get(name) or PALETTES["default"]


def palette_names() -> list[str]:
    return list(PALETTES.keys())


def palette_label(name: str) -> str:
    return get_palette(name).get("label", name)
