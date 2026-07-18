import numpy as np
from PIL import Image, ImageDraw

from mlc.core.detect import (
    DetectParams,
    detect_regions,
    merge_boxes,
    merge_text_lines,
    sort_reading_order,
)
from mlc.core.types import Box, TextRegion
from tests.conftest import draw_text_page


def test_detects_vertical_text_column(zh_font):
    img = draw_text_page(zh_font, vertical=True)
    regions = detect_regions(img, "ja")
    assert len(regions) == 1
    box = regions[0].box
    assert regions[0].vertical  # 高瘦区域应判定为竖排
    assert box.x <= 300 <= box.x2 and box.y <= 120 <= box.y2


def test_ignores_speed_lines_and_solid_art(zh_font):
    img = draw_text_page(zh_font, vertical=False)
    d = ImageDraw.Draw(img)
    for i in range(6):  # 速度线
        d.line([40 + i * 30, 700, 200 + i * 30, 500], fill="black", width=2)
    d.ellipse([50, 60, 220, 260], fill="black")  # 实心涂黑
    regions = detect_regions(img, "ja")
    assert len(regions) == 1  # 只剩真正的文字
    assert regions[0].box.y <= 320 <= regions[0].box.y2


def test_ignores_empty_page():
    img = Image.new("RGB", (400, 400), "white")
    assert detect_regions(img, "ja") == []


def test_bubble_outline_not_covered(zh_font):
    """气泡轮廓应被过滤，检测框只围住文字本身。"""
    img = Image.new("RGB", (600, 800), "white")
    d = ImageDraw.Draw(img)
    d.ellipse([150, 100, 450, 500], outline="black", width=5)
    from mlc.fonts import load_font

    font = load_font(zh_font, 30)
    d.text((250, 270), "你好世界", font=font, fill="black")
    regions = detect_regions(img, "ja")
    assert len(regions) == 1
    b = regions[0].box
    assert b.w < 250 and b.h < 150  # 只框文字，不含整个气泡


def test_merge_boxes_groups_nearby():
    boxes = [Box(0, 0, 10, 10), Box(15, 0, 10, 10), Box(200, 200, 10, 10)]
    merged = merge_boxes(boxes, gap=8)
    assert len(merged) == 2
    big = max(merged, key=lambda b: b.area)
    assert (big.x, big.x2) == (0, 25)


def test_merge_text_lines_joins_bubble_lines():
    lines = [
        TextRegion(box=Box(100, 10, 120, 24), text="第一行"),
        TextRegion(box=Box(100, 40, 120, 24), text="第二行"),
        TextRegion(box=Box(400, 300, 80, 24), text="另一个气泡"),
    ]
    merged = merge_text_lines(lines)
    assert len(merged) == 2
    joined = next(r for r in merged if "\n" in r.text)
    assert joined.text == "第一行\n第二行"


def test_merge_text_lines_respects_bubble_outline():
    """两组行之间隔着气泡边框（横穿的连续线条）→ 属于不同气泡，禁止合并。"""
    a = TextRegion(box=Box(60, 40, 140, 22), text="第一个气泡")
    b = TextRegion(box=Box(60, 76, 140, 22), text="第二个气泡")
    assert len(merge_text_lines([a, b])) == 1  # 无阻隔信息：按几何合并
    ink = np.zeros((200, 300), dtype=bool)
    ink[66:70, 40:220] = True  # 两框之间一条横穿的"边框线"
    assert len(merge_text_lines([a, b], ink=ink)) == 2
    clean = np.zeros((200, 300), dtype=bool)  # 有掩码但走廊干净 → 照常合并
    assert len(merge_text_lines([a, b], ink=clean)) == 1


def test_pitch_split_rescues_padded_boxes():
    """OCR 框带余量时框间隙失真、几何规则误合——行距节奏切分必须能救回。

    模拟：框高 40、行距节拍 36（相邻框重叠），跨气泡节拍 70。
    """
    lines = [
        TextRegion(box=Box(60, 100 + i * 36, 160, 40), text=f"A{i}") for i in range(2)
    ] + [
        TextRegion(box=Box(60, 206 + i * 36, 300, 40), text=f"B{i}") for i in range(5)
    ]
    out = merge_text_lines(lines)
    assert sorted(r.text.count("\n") + 1 for r in out) == [2, 5]


def test_pitch_split_keeps_uniform_paragraph():
    """节奏均匀的整段不许被切。"""
    lines = [
        TextRegion(box=Box(60, 100 + i * 36, 300, 40), text=str(i)) for i in range(6)
    ]
    assert len(merge_text_lines(lines)) == 1


def test_merge_blocked_by_diagonal_arc():
    """复合气泡的分界常是斜穿的弧线——逐行找直线探不到（每行只占
    几个像素），连通性判定必须能识别它切断了走廊。"""
    a = TextRegion(box=Box(60, 40, 140, 22), text="上泡")
    b = TextRegion(box=Box(60, 76, 140, 22), text="下泡")
    ink = np.zeros((200, 300), dtype=bool)
    for i in range(140):  # 从左下缓升到右上的斜弧
        y = 75 - i // 12
        ink[y : y + 3, 60 + i] = True
    assert len(merge_text_lines([a, b], ink=ink)) == 2


def test_merge_ignores_degenerate_flood_mask():
    """极性不适用时（深色页面上白气泡内部整片是"亮墨"）不能当阻隔。"""
    a = TextRegion(box=Box(60, 40, 140, 22), text="第一行")
    b = TextRegion(box=Box(60, 76, 140, 22), text="第二行")
    flood = np.ones((200, 300), dtype=bool)
    assert len(merge_text_lines([a, b], ink=flood)) == 1


def test_merge_accepts_dual_polarity_masks():
    """深/亮两张掩码同时传入：只要有一张探到细线贯穿就判定分属两泡。"""
    a = TextRegion(box=Box(60, 40, 140, 22), text="第一泡")
    b = TextRegion(box=Box(60, 76, 140, 22), text="第二泡")
    dark = np.zeros((200, 300), dtype=bool)
    dark[66:70, 40:220] = True  # 深色边框线
    flood = np.ones((200, 300), dtype=bool)  # 亮色掩码退化
    assert len(merge_text_lines([a, b], ink=(dark, flood))) == 2


def test_merge_text_lines_axis_rules():
    """斜对角相邻（横向不重叠、纵向也不重叠）不能合并。"""
    left = TextRegion(box=Box(20, 50, 80, 24), text="左")
    diagonal = TextRegion(box=Box(110, 90, 80, 24), text="右下")
    assert len(merge_text_lines([left, diagonal])) == 2


def test_reading_order_rtl_for_ja():
    left = TextRegion(box=Box(50, 50, 40, 40))
    right = TextRegion(box=Box(500, 50, 40, 40))
    bottom = TextRegion(box=Box(300, 700, 40, 40))
    ordered = sort_reading_order([left, bottom, right], 600, 800, "ja")
    assert ordered[0] is right  # 日漫从右往左读
    assert ordered[1] is left
    assert ordered[2] is bottom
    ordered_en = sort_reading_order([right, bottom, left], 600, 800, "en")
    assert ordered_en[0] is left


def test_detect_params_tunable(zh_font):
    img = draw_text_page(zh_font, vertical=True)
    params = DetectParams(min_side=500)  # 阈值调到极端：什么都不该检出
    assert detect_regions(img, "ja", params) == []


def _naive_merge_boxes(boxes, gap):
    """优化前的全量两两比较实现，用作等价性对照。"""
    if not boxes:
        return []
    parent = list(range(len(boxes)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            if boxes[i].intersects(boxes[j], gap):
                parent[find(i)] = find(j)
    groups = {}
    for i, b in enumerate(boxes):
        r = find(i)
        groups[r] = groups[r].union(b) if r in groups else b
    return list(groups.values())


def test_merge_boxes_scanline_equivalent_to_naive():
    """扫描线剪枝版必须与朴素 O(B²) 版结果完全一致（S1-06 回归）。"""
    import random

    rng = random.Random(42)
    boxes = [
        Box(rng.randrange(0, 900), rng.randrange(0, 900),
            rng.randrange(4, 60), rng.randrange(4, 60))
        for _ in range(300)
    ]
    fast = merge_boxes(boxes, gap=10)
    naive = _naive_merge_boxes(boxes, gap=10)
    key = lambda b: (b.x, b.y, b.w, b.h)  # noqa: E731
    assert sorted(fast, key=key) == sorted(naive, key=key)


def test_merge_scales_to_thousands_of_lines():
    """1500 个 OCR 行框的合并要在亚秒级完成（旧实现约 0.5s+ 且平方增长）。"""
    import time

    lines = [
        TextRegion(box=Box(50 + (i % 5) * 260, 40 + (i // 5) * 90, 200, 24), text=str(i))
        for i in range(1500)
    ]
    t0 = time.perf_counter()
    merged = merge_text_lines(lines)
    elapsed = time.perf_counter() - t0
    assert elapsed < 1.5  # 本机实测应远低于此，只挡住平方级回归
    assert len(merged) == 1500  # 行距 90 远大于行高 24：谁都不该被合并


def test_detect_downsamples_tall_narrow_pages():
    """窄而极长的长条漫画必须触发降采样（旧逻辑只看宽度，长图全尺寸硬算）。"""
    img = Image.new("RGB", (900, 9000), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([100, 100, 300, 200], fill="black")
    import time

    t0 = time.perf_counter()
    detect_regions(img, "ja")
    assert time.perf_counter() - t0 < 5.0  # 全尺寸连通域在此页上会显著超时
