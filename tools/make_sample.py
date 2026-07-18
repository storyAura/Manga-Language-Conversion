"""生成模拟漫画测试页：白底、分格、对话气泡、竖排日文。

用法：python tools/make_sample.py [输出目录]
生成 sample_ja.png（单页）和 sample_ja.pdf（两页），用于测试 MLC 流水线。
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mlc.fonts import find_font, load_font  # noqa: E402

W, H = 900, 1350


def draw_vertical(draw: ImageDraw.ImageDraw, text: str, x: float, y: float,
                  size: int, font_path: str, fill="black") -> None:
    """从右往左的竖排文字：每列一个字符串（用 | 分隔列）。"""
    font = load_font(font_path, size)
    for col_index, column in enumerate(text.split("|")):
        cx = x - col_index * int(size * 1.25)
        cy = y
        for ch in column:
            draw.text((cx, cy), ch, font=font, fill=fill, anchor="mm")
            cy += int(size * 1.1)


def draw_page(lines: list[tuple], title: str = "") -> Image.Image:
    ja_font = str(find_font("ja"))
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    # 两个分格
    d.rectangle([30, 30, W - 30, 640], outline="black", width=4)
    d.rectangle([30, 680, W - 30, H - 30], outline="black", width=4)

    # 一些"画面"元素：斜线、实心色块（考验检测的抗噪能力）
    for i in range(6):
        d.line([60 + i * 40, 600, 260 + i * 40, 380], fill="black", width=2)
    d.ellipse([90, 760, 300, 1000], fill=(40, 40, 40))
    d.ellipse([130, 800, 190, 870], fill="white")  # 角色的"眼睛"

    # 气泡 1：右上，竖排两列
    d.ellipse([560, 70, 860, 430], fill="white", outline="black", width=4)
    draw_vertical(d, lines[0][0], lines[0][1], lines[0][2], 36, ja_font)

    # 气泡 2：第二格中部，横排
    d.rounded_rectangle([400, 780, 830, 930], radius=48, fill="white",
                        outline="black", width=4)
    font = load_font(ja_font, 40)
    d.text((615, 855), lines[1][0], font=font, fill="black", anchor="mm")

    # 旁白框：右下角
    d.rectangle([600, 1180, 860, 1270], fill="white", outline="black", width=3)
    font_small = load_font(ja_font, 34)
    d.text((730, 1225), lines[2][0], font=font_small, fill="black", anchor="mm")

    if title:
        font_title = load_font(ja_font, 22)
        d.text((70, 55), title, font=font_title, fill="black")
    return img


PAGE1 = [
    ("こんにちは！|いい天気だね", 770, 140),
    ("ちょっと待ってよ！", None, None),
    ("つづく", None, None),
]
PAGE2 = [
    ("何を食べる？|ラーメンだ！", 770, 140),
    ("お腹がすいたなあ", None, None),
    ("おわり", None, None),
]


def draw_zh_page() -> Image.Image:
    """中文测试页（横排对话），用于回归 PaddleOCR 路径。"""
    zh_font = str(find_font("zh"))
    img = Image.new("RGB", (900, 1200), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, 870, 560], outline="black", width=4)
    d.rectangle([30, 600, 870, 1170], outline="black", width=4)
    d.ellipse([90, 300, 300, 520], fill=(45, 45, 45))  # 干扰：实心剪影
    d.ellipse([420, 80, 850, 300], fill="white", outline="black", width=4)
    d.text((635, 160), "今天天气真好！", font=load_font(zh_font, 40), fill="black", anchor="mm")
    d.text((635, 220), "我们出去玩吧", font=load_font(zh_font, 40), fill="black", anchor="mm")
    d.rounded_rectangle([120, 680, 620, 830], radius=40, fill="white", outline="black", width=4)
    d.text((370, 755), "等等我，别走那么快！", font=load_font(zh_font, 36), fill="black", anchor="mm")
    d.rectangle([620, 1060, 860, 1150], fill="white", outline="black", width=3)
    d.text((740, 1105), "未完待续", font=load_font(zh_font, 32), fill="black", anchor="mm")
    return img


def draw_dark_page() -> Image.Image:
    """深底亮字测试页（终端/夜景风格），回归"反色文字"覆盖路径。"""
    en_font = str(find_font("en"))
    bg, green = (10, 16, 10), (140, 235, 150)
    img = Image.new("RGB", (900, 1200), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([40, 40, 860, 1160], outline=green, width=3)
    d.text((70, 80), "LAPD  OFFICER  K D6-3.7", font=load_font(en_font, 40), fill=green)
    d.text((70, 160), "SIGNAL LOW", font=load_font(en_font, 32), fill=green)
    d.rectangle([70, 260, 830, 300], fill=green)  # 干扰：实心亮条
    para = load_font(en_font, 28)
    lines = [
        "AUTHORIZATION GRANTED TO THE ABOVE",
        "USER TO DETAIN AND IDENTIFY ANY",
        "ENTITY IN BREACH OF ALLOWED",
        "OPERATIONAL PARAMETERS.",
    ]
    for i, line in enumerate(lines):
        d.text((70, 400 + i * 44), line, font=para, fill=green)
    d.text((70, 1080), "PROPERTY OF LOS ANGELES", font=load_font(en_font, 30), fill=green)
    return img


def draw_adjacent_page() -> Image.Image:
    """深色页面 + 两个相邻白气泡。

    回归三类 bug：相邻气泡被合并、垫色戳出气泡、
    深色页面导致亮色掩码把气泡内部当"笔画"从而拒绝合并同泡的行。
    """
    zh_font = str(find_font("zh"))
    img = Image.new("RGB", (700, 900), (32, 38, 66))  # 深蓝画格底色
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 700, 80], fill=(40, 40, 60))       # 画面元素：深色横幅
    d.ellipse([480, 620, 680, 860], fill=(120, 90, 60))   # 画面元素：棕色色块
    d.ellipse([40, 90, 300, 210], fill="white", outline="black", width=4)
    f30 = load_font(zh_font, 30)
    d.text((170, 130), "噢，司辰，", font=f30, fill="black", anchor="mm")
    d.text((170, 172), "您在这儿!", font=f30, fill="black", anchor="mm")
    d.ellipse([60, 225, 640, 640], fill="white", outline="black", width=4)
    f32 = load_font(zh_font, 32)
    lines = [
        "我刚刚想到了一个能够",
        "以理线学为主导的新项",
        "目……是的，我认为它",
        "相当有发展前景，当然",
        "现在的它还不完整，尤",
        "其是在资金上……",
    ]
    for i, line in enumerate(lines):
        d.text((350, 310 + i * 46), line, font=f32, fill="black", anchor="mm")
    return img


def draw_compound_page() -> Image.Image:
    """复合气泡（两泡交融、重叠区无内边框），两组文字距离约一行高。

    回归"复合气泡内的两组文字被合并成一块"（几何间距规则负责分离，
    因为两组文字之间没有任何边框线可作阻隔证据）。
    """
    import cv2
    import numpy as np

    zh_font = str(find_font("zh"))
    img = Image.new("RGB", (760, 700), (222, 196, 158))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 60, 760, 130], fill=(35, 35, 50))
    mask = Image.new("L", img.size, 0)
    md = ImageDraw.Draw(mask)
    md.ellipse([40, 90, 320, 260], fill=255)
    md.ellipse([90, 200, 700, 640], fill=255)
    arr = np.array(mask)
    img_arr = np.array(img)
    img_arr[arr > 0] = (255, 255, 255)
    contours, _ = cv2.findContours(
        (arr > 0).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE
    )
    cv2.drawContours(img_arr, contours, -1, (0, 0, 0), thickness=4)
    img = Image.fromarray(img_arr)
    d = ImageDraw.Draw(img)
    f28 = load_font(zh_font, 28)
    d.text((170, 140), "噢，司辰，", font=f28, fill="black", anchor="mm")
    d.text((170, 178), "您在这儿!", font=f28, fill="black", anchor="mm")
    f30 = load_font(zh_font, 30)
    lines = [
        "我刚刚想到了一个能够",
        "以理线学为主导的新项",
        "目……是的，我认为它",
        "相当有发展前景，当然",
        "现在的它还不完整。",
    ]
    for i, line in enumerate(lines):
        d.text((390, 280 + i * 44), line, font=f30, fill="black", anchor="mm")
    return img


def main() -> None:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent / "sample"
    out_dir.mkdir(parents=True, exist_ok=True)

    page1 = draw_page(PAGE1)
    page1.save(out_dir / "sample_ja.png")
    print(f"已生成 {out_dir / 'sample_ja.png'}")

    page2 = draw_page(PAGE2)
    from mlc.pageio import save_pdf
    save_pdf([page1, page2], out_dir / "sample_ja.pdf", dpi=200)
    print(f"已生成 {out_dir / 'sample_ja.pdf'}")

    draw_zh_page().save(out_dir / "sample_zh.png")
    print(f"已生成 {out_dir / 'sample_zh.png'}")

    draw_dark_page().save(out_dir / "sample_dark.png")
    print(f"已生成 {out_dir / 'sample_dark.png'}")

    draw_adjacent_page().save(out_dir / "sample_adjacent.png")
    print(f"已生成 {out_dir / 'sample_adjacent.png'}")

    draw_compound_page().save(out_dir / "sample_compound.png")
    print(f"已生成 {out_dir / 'sample_compound.png'}")


if __name__ == "__main__":
    main()
