"""
一次性脚本：生成串口工具的 Windows 任务栏图标。
设计理念：
    - 主体：DB-9 串口公头梯形剪影（用户最熟悉的串口符号）
    - 配色：苹果系统蓝 #007AFF，与主题一致
    - 多分辨率：16/24/32/48/64/128/256 共 7 档，Windows 会按 DPI 自动选用
    - 圆角白底 + 蓝色梯形 + 9 个金色针脚，远看像一颗"接口"图标
运行：
    python tools/make_icon.py
输出：
    assets/serial.ico
"""
from __future__ import annotations
from pathlib import Path
from PIL import Image, ImageDraw


SIZES = [16, 24, 32, 48, 64, 128, 256]
OUT_DIR = Path(__file__).resolve().parent.parent / "assets"
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT_ICO = OUT_DIR / "serial.ico"

BG = (255, 255, 255, 0)
APPLE_BLUE = (0, 122, 255, 255)
APPLE_BLUE_DARK = (0, 96, 210, 255)
PIN_GOLD = (255, 196, 0, 255)
PIN_GOLD_DARK = (180, 130, 0, 255)
ROUNDED_BG = (245, 247, 250, 255)


def _round_rect(draw: ImageDraw.ImageDraw, box, r, fill, outline=None, width=1):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle((x0, y0, x1, y1), radius=r, fill=fill,
                           outline=outline, width=width)


def make_icon(size: int) -> Image.Image:
    """绘制单个尺寸的图标。所有坐标按 size 比例缩放。"""
    s = size
    img = Image.new("RGBA", (s, s), BG)
    d = ImageDraw.Draw(img, "RGBA")

    # 1) 圆角白底
    pad = max(1, s // 16)
    radius = max(2, s // 6)
    _round_rect(d, (pad, pad, s - pad - 1, s - pad - 1), radius, ROUNDED_BG)

    # 2) DB-9 梯形（上宽下窄）
    inner_pad_x = s * 0.18
    top_y = s * 0.30
    bot_y = s * 0.78
    top_w_half = (s - 2 * inner_pad_x) / 2
    bot_w_half = top_w_half * 0.78  # 梯形收窄
    cx = s / 2
    trapezoid = [
        (cx - top_w_half, top_y),
        (cx + top_w_half, top_y),
        (cx + bot_w_half, bot_y),
        (cx - bot_w_half, bot_y),
    ]
    d.polygon(trapezoid, fill=APPLE_BLUE, outline=APPLE_BLUE_DARK)

    # 3) 9 针脚：上排 5 个 + 下排 4 个（DB-9 标准布局）
    # 计算针脚尺寸：相对梯形宽度
    pin_r = max(1, int(s * 0.045))  # 针脚半径
    # 上下两排 y 位置
    row1_y = top_y + (bot_y - top_y) * 0.30
    row2_y = top_y + (bot_y - top_y) * 0.65

    # 上排 5 针：x 范围在内部均匀分布
    row1_w = top_w_half * 2 * 0.78  # 留点边距
    row1_x_start = cx - row1_w / 2
    row1_step = row1_w / 4 if row1_w > 0 else 0
    for i in range(5):
        x = row1_x_start + i * row1_step
        bbox = (x - pin_r, row1_y - pin_r, x + pin_r, row1_y + pin_r)
        d.ellipse(bbox, fill=PIN_GOLD, outline=PIN_GOLD_DARK)

    # 下排 4 针：错开半步
    row2_w = bot_w_half * 2 * 0.78
    row2_x_start = cx - row2_w / 2
    row2_step = row2_w / 3 if row2_w > 0 else 0
    for i in range(4):
        x = row2_x_start + i * row2_step
        bbox = (x - pin_r, row2_y - pin_r, x + pin_r, row2_y + pin_r)
        d.ellipse(bbox, fill=PIN_GOLD, outline=PIN_GOLD_DARK)

    # 4) 顶部小连接线（暗示"线缆"，仅在 ≥32 像素时绘制，避免小图糊掉）
    if s >= 32:
        line_w = max(2, s // 24)
        line_top_y = s * 0.10
        d.line([(cx, line_top_y), (cx, top_y)], fill=APPLE_BLUE_DARK, width=line_w)
        # 顶部插头小方块
        plug_h = max(2, s // 16)
        plug_w = max(4, s // 8)
        d.rectangle(
            (cx - plug_w / 2, line_top_y - plug_h, cx + plug_w / 2, line_top_y),
            fill=APPLE_BLUE_DARK,
        )

    return img


def main() -> int:
    images = [make_icon(s) for s in SIZES]
    # PIL 要求传入最大尺寸的图像作为 base，并通过 sizes 参数传入需要的所有尺寸
    base = images[-1]
    base.save(
        OUT_ICO,
        format="ICO",
        sizes=[(s, s) for s in SIZES],
        append_images=images[:-1],
    )
    print(f"OK -> {OUT_ICO}  (sizes={SIZES})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
