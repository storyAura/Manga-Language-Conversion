import numpy as np
from PIL import Image, ImageDraw

from mlc.core.inpaint import cover_regions, expand_to_clean_edges
from mlc.core.types import Box, TextRegion


def test_expand_to_clean_edges_grows_over_ink():
    dark = np.zeros((100, 100), dtype=bool)
    dark[40:70, 30:80] = True          # "笔画"实际范围
    tight = Box(35, 45, 40, 15)        # OCR 给的框贴得太紧
    grown = expand_to_clean_edges(dark, tight)
    assert grown.y <= 39 and grown.y2 >= 70    # 上下都长到干净处
    assert grown.x <= 30 and grown.x2 >= 80


def test_expand_to_clean_edges_respects_budget():
    dark = np.ones((200, 200), dtype=bool)     # 整页全是"墨"（极端情况）
    box = Box(90, 90, 20, 20)
    grown = expand_to_clean_edges(dark, box, max_grow=10)
    assert grown.x >= 80 and grown.y >= 80     # 每边最多长 10px，不会失控
    assert grown.x2 <= 120 and grown.y2 <= 120


def test_expand_to_clean_edges_noop_when_clean():
    dark = np.zeros((100, 100), dtype=bool)
    box = Box(20, 20, 30, 30)
    grown = expand_to_clean_edges(dark, box)
    assert (grown.x, grown.y, grown.w, grown.h) == (20, 20, 30, 30)


def test_cover_is_watertight_for_antialiased_gray_text(zh_font):
    """真实漫画的抗锯齿灰字 + 页面大片深色背景：

    全局阈值会漏掉灰色笔画（这正是"糊成一坨"残迹 bug 的根因）。
    纯色底上必须整框垫色，覆盖后不允许留任何原字痕迹。
    """
    from mlc.fonts import load_font

    img = Image.new("RGB", (600, 800), (28, 32, 60))  # 深蓝页面背景
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([60, 80, 540, 400], radius=60, fill="white")  # 气泡
    font = load_font(zh_font, 42)
    # 故意用中灰色画字（模拟扫描/压缩后的低对比文字）
    d.text((300, 160), "请快从水里出来", font=font, fill=(120, 120, 120), anchor="mm")
    d.text((300, 240), "冬天的水温很低", font=font, fill=(135, 135, 135), anchor="mm")
    region = TextRegion(box=Box(85, 130, 430, 140))

    out = cover_regions(img, [region], mode="auto")
    arr = np.asarray(out.convert("L"), dtype=np.float32)
    covered = arr[132:268, 88:512]
    assert covered.min() > 230, "覆盖区仍有原字残迹"
    assert covered.std() < 6


def test_cover_rect_clipped_to_bubble_interior(zh_font):
    """检测框角戳出气泡时，外面的画面不能被垫色（按背景连通域裁剪）。"""
    from mlc.fonts import load_font

    beige = (210, 190, 160)
    img = Image.new("RGB", (400, 300), beige)
    d = ImageDraw.Draw(img)
    d.ellipse([40, 30, 360, 270], fill="white", outline="black", width=4)
    d.text((200, 150), "跨出边界的框", font=load_font(zh_font, 40), anchor="mm", fill="black")
    region = TextRegion(box=Box(30, 120, 340, 60))  # 左右两角在气泡外

    out = cover_regions(img, [region], mode="fill")
    rgb = np.asarray(out)
    # 框角在气泡外的部分保持米色画面
    assert tuple(rgb[130, 33]) == beige
    assert tuple(rgb[170, 367]) == beige
    # 气泡内的文字被垫成白色
    inner = np.asarray(out.convert("L"), dtype=np.float32)[125:175, 60:340]
    assert inner.min() > 230


def test_cover_inverse_polarity_dark_background(zh_font):
    """深底亮字（终端风）：亮色文字要被涂回深色底，而不是反过来。"""
    from mlc.fonts import load_font

    bg = (10, 16, 10)
    img = Image.new("RGB", (400, 300), bg)
    d = ImageDraw.Draw(img)
    font = load_font(zh_font, 36)
    d.text((200, 150), "SIGNAL LOW", font=font, fill=(140, 235, 150), anchor="mm")
    region = TextRegion(box=Box(90, 128, 220, 44))

    out = cover_regions(img, [region], mode="fill")
    arr = np.asarray(out.convert("L"), dtype=np.float32)
    covered = arr[125:180, 85:315]
    assert covered.mean() < 40   # 涂回接近黑底
    assert covered.std() < 12    # 均匀，没有残留亮字
    # 远处背景不受影响
    assert abs(float(arr[20, 20]) - 13) < 8


def test_cover_wipes_overflow_but_keeps_bubble_outline(zh_font):
    """OCR 框贴字太紧时：出头笔画要盖掉，但气泡轮廓不能被吞。"""
    from mlc.fonts import load_font

    img = Image.new("RGB", (400, 300), "white")
    d = ImageDraw.Draw(img)
    d.ellipse([40, 30, 360, 270], outline="black", width=5)  # 气泡轮廓
    font = load_font(zh_font, 48)
    d.text((200, 150), "翻译测试", font=font, fill="black", anchor="mm")
    # 模拟贴得过紧的 OCR 框：故意比真实字形矮一截（上下各切掉 12px）
    tight = TextRegion(box=Box(105, 138, 190, 24))

    out = cover_regions(img, [tight], mode="fill")
    arr = np.asarray(out.convert("L"), dtype=np.float32)
    # 字形上下出头的部分也要被盖掉（区域内应接近纯白）
    assert arr[120:180, 110:290].mean() > 240
    # 气泡轮廓要完好：顶部和底部弧线上仍有深色像素
    assert arr[30:40, 190:210].min() < 100
    assert arr[260:270, 190:210].min() < 100


def test_cover_makes_region_uniform(zh_font):
    from mlc.fonts import load_font

    img = Image.new("RGB", (300, 200), "white")
    d = ImageDraw.Draw(img)
    font = load_font(zh_font, 28)
    d.text((60, 80), "要被覆盖的字", font=font, fill="black")
    region = TextRegion(box=Box(50, 70, 200, 50))

    out = cover_regions(img, [region], mode="auto")
    assert out is not img
    arr = np.asarray(out.convert("L"), dtype=np.float32)
    covered = arr[70:120, 50:250]
    assert covered.mean() > 240  # 白气泡底 -> 填回接近白色
    assert covered.std() < 8     # 覆盖后应基本均匀


def test_cover_preserves_outside(zh_font):
    img = Image.new("RGB", (300, 200), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([5, 5, 20, 20], fill="black")  # 框外的画面元素
    region = TextRegion(box=Box(100, 100, 80, 40))
    out = cover_regions(img, [region], mode="fill")
    assert out.getpixel((10, 10)) == (0, 0, 0)


def test_cover_uses_surrounding_color():
    img = Image.new("RGB", (200, 200), (200, 220, 240))  # 淡蓝底
    d = ImageDraw.Draw(img)
    d.text((80, 90), "x", fill="black")
    out = cover_regions(img, [TextRegion(box=Box(70, 80, 60, 30))], mode="fill")
    r, g, b = out.getpixel((100, 95))
    assert abs(r - 200) < 12 and abs(g - 220) < 12 and abs(b - 240) < 12
