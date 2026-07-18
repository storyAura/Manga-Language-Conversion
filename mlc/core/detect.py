"""文字区域检测：不依赖深度学习模型的经典图像处理方案。

思路：把"深色笔画"二值化 → 剔除边框 / 线条 / 大色块等非文字成分 →
膨胀让相邻文字连成块 → 连通域分析取包围盒 → 合并相邻框。
优先使用 OpenCV；没有 OpenCV 时退化为基于网格的粗略检测。
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from ..log import get_logger
from .types import Box, TextRegion

log = get_logger(__name__)

try:
    import cv2
except ImportError:  # pragma: no cover - 环境相关
    cv2 = None


@dataclass(frozen=True)
class DetectParams:
    work_width: int = 1400        # 检测时缩放到的最大宽度（大图缩小提速）
    max_work_pixels: int = 4_000_000  # 工作图总像素上限（窄而极长的长条漫画靠它降采样）
    min_side: int = 10            # 文字块最小边长（工作尺度像素）
    max_area_ratio: float = 0.35  # 单个文字块最大面积占比（防止整页被框住）
    min_density: float = 0.05     # 框内深色像素密度下限（太稀疏不是文字）
    merge_gap: int = 12           # 相邻框合并的间距阈值
    dilate_size: int = 9          # 膨胀核大小：决定"多近的字连成一块"


def detect_regions(
    img: Image.Image, source_lang: str = "ja", params: DetectParams = DetectParams()
) -> list[TextRegion]:
    """检测一页图片上的候选文字区域，按阅读顺序返回。"""
    gray_img = img.convert("L")
    total_px = max(1, gray_img.width * gray_img.height)
    scale = min(
        1.0,
        params.work_width / max(1, gray_img.width),
        (params.max_work_pixels / total_px) ** 0.5,
    )
    if scale < 1.0:
        work = gray_img.resize(
            (max(1, int(gray_img.width * scale)), max(1, int(gray_img.height * scale))),
            Image.BILINEAR,
        )
    else:
        work = gray_img
    gray = np.asarray(work)

    if cv2 is not None:
        boxes = _detect_cv2(gray, params)
    else:
        boxes = _detect_grid(gray, params)

    # 排除"大半是深色"的区域（实心涂黑的画面）：
    # 自适应二值化对大实心块只保留边缘，上面的过滤器拦不住，这里用原图兜底。
    # 正常文字区的深色像素占比很少超过 45%，实心色块（含椭圆）通常 >55%。
    dark = gray < min(otsu_threshold(gray), 200)
    boxes = [
        b for b in boxes
        if float(dark[b.y : b.y2, b.x : b.x2].mean()) <= 0.55
    ]

    inv = 1.0 / scale
    regions = []
    for b in boxes:
        bb = b.scale(inv).expand(2, img.width, img.height)
        vertical = bb.h > bb.w * 1.35 and source_lang in ("ja", "zh")
        regions.append(TextRegion(box=bb, vertical=vertical))
    return sort_reading_order(regions, img.width, img.height, source_lang)


def _detect_cv2(gray: np.ndarray, p: DetectParams) -> list[Box]:
    h, w = gray.shape
    binary = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 15
    )
    # 第一遍连通域：剔除长线条、气泡轮廓、大块涂黑等"非文字笔画"。
    # 过滤判定只看 stats（每成分一行数字），通过者登记进查找表 keep，
    # 最后用一次 LUT 花式索引生成 clean——旧写法 clean[labels == i]
    # 会为每个成分整页扫描一遍标签图，噪声页上是 O(像素 × 成分数) 的灾难。
    n, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    keep = np.zeros(n, dtype=np.uint8)
    long_page = max(w, h)
    for i in range(1, n):
        x, y, cw, ch, area = stats[i]
        if cw <= 2 and ch <= 2:
            continue  # 噪点
        if cw > 0.9 * w or ch > 0.9 * h:
            continue  # 贯穿整页的线 / 外框
        fill = area / max(1, cw * ch)
        long_side = max(cw, ch)
        if long_side > 0.18 * long_page and fill < 0.10:
            continue  # 大而空心：气泡轮廓、对话框边框
        if long_side > 0.25 * long_page and fill < 0.2:
            continue  # 较大且稀疏：面板边框等
        if fill < 0.05 and long_side > 30:
            continue  # 稀疏线条美术：速度线、斜线（文字笔画的填充率远高于此）
        if fill > 0.65 and cw > 80 and ch > 80:
            continue  # 大块实心：涂黑的美术区域（没有这么大的实心文字）
        if long_side > 0.35 * long_page and fill > 0.85:
            continue  # 特大实心块
        if (cw > 0.5 * w and ch <= 4) or (ch > 0.5 * h and cw <= 4):
            continue  # 细长直线
        keep[i] = 255
    clean = keep[labels]

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (p.dilate_size, p.dilate_size))
    merged = cv2.dilate(clean, kernel, iterations=2)
    n2, _, stats2, _ = cv2.connectedComponentsWithStats(merged, connectivity=8)
    boxes = []
    for i in range(1, n2):
        x, y, cw, ch, _ = stats2[i]
        if cw < p.min_side or ch < p.min_side:
            continue
        if cw * ch > p.max_area_ratio * w * h:
            continue
        density = float(np.count_nonzero(clean[y : y + ch, x : x + cw])) / (cw * ch)
        if density < p.min_density:
            continue
        boxes.append(Box(int(x), int(y), int(cw), int(ch)))
    return merge_boxes(boxes, p.merge_gap)


def _detect_grid(gray: np.ndarray, p: DetectParams) -> list[Box]:
    """无 OpenCV 的退化方案：按 8px 网格统计深色像素密度后做连通域。"""
    t = min(otsu_threshold(gray), 170)
    mask = gray < t
    cell = 8
    h, w = mask.shape
    gh, gw = h // cell, w // cell
    if gh == 0 or gw == 0:
        return []
    dens = mask[: gh * cell, : gw * cell].reshape(gh, cell, gw, cell).mean(axis=(1, 3))
    grid = dens > 0.08
    visited = np.zeros_like(grid, dtype=bool)
    boxes = []
    for gy in range(gh):
        for gx in range(gw):
            if not grid[gy, gx] or visited[gy, gx]:
                continue
            stack = [(gy, gx)]
            visited[gy, gx] = True
            miny = maxy = gy
            minx = maxx = gx
            while stack:
                cy, cx = stack.pop()
                miny, maxy = min(miny, cy), max(maxy, cy)
                minx, maxx = min(minx, cx), max(maxx, cx)
                for ny in (cy - 1, cy, cy + 1):
                    for nx in (cx - 1, cx, cx + 1):
                        if 0 <= ny < gh and 0 <= nx < gw and grid[ny, nx] and not visited[ny, nx]:
                            visited[ny, nx] = True
                            stack.append((ny, nx))
            b = Box(minx * cell, miny * cell, (maxx - minx + 1) * cell, (maxy - miny + 1) * cell)
            if b.w >= p.min_side and b.h >= p.min_side and b.area <= p.max_area_ratio * w * h:
                boxes.append(b)
    return merge_boxes(boxes, p.merge_gap + cell)


def otsu_threshold(gray: np.ndarray) -> int:
    """大津法：自动找一个把"深色前景 / 浅色背景"分开的灰度阈值。"""
    hist = np.bincount(gray.ravel(), minlength=256).astype(np.float64)
    total = float(gray.size)
    sum_all = float(np.dot(np.arange(256), hist))
    sum_b = w_b = 0.0
    best_t, best_var = 127, -1.0
    for t in range(256):
        w_b += hist[t]
        if w_b == 0:
            continue
        w_f = total - w_b
        if w_f == 0:
            break
        sum_b += t * hist[t]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        var = w_b * w_f * (m_b - m_f) ** 2
        if var > best_var:
            best_var, best_t = var, t
    return best_t


def merge_boxes(boxes: list[Box], gap: int) -> list[Box]:
    """把相交或间距小于 gap 的框合并成一个（并查集分组后取并集）。

    按 x 排序后做扫描线剪枝：候选的 x 起点一旦超过当前框右缘 + gap，
    后面的更不可能相邻，直接跳出内层——密集页面从全量两两比较的
    O(B²) 降到接近 O(B × 邻居数)。连通闭包与比较顺序无关，结果不变。
    """
    if not boxes:
        return []
    parent = list(range(len(boxes)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    order = sorted(range(len(boxes)), key=lambda k: boxes[k].x)
    for oi, i in enumerate(order):
        reach = boxes[i].x2 + gap
        for oj in range(oi + 1, len(order)):  # 索引遍历，不做 O(n) 切片拷贝
            j = order[oj]
            if boxes[j].x > reach:
                break  # x 已排序，后面的只会更远
            if boxes[i].intersects(boxes[j], gap):
                parent[find(i)] = find(j)

    groups: dict[int, Box] = {}
    for i, b in enumerate(boxes):
        r = find(i)
        groups[r] = groups[r].union(b) if r in groups else b
    return list(groups.values())


def merge_text_lines(
    regions: list[TextRegion], ink=None
) -> list[TextRegion]:
    """把 OCR 逐行结果合并成文本块（同一气泡的多行合成一个区域）。

    合并按轴向判定：竖直堆叠要求横向投影实质重叠且行距小；水平接续
    要求纵向大幅重叠。ink 传入笔画掩码（单个或深/亮两个极性的元组）时，
    还会检查两行之间有没有"贯穿的细线"——那是气泡轮廓，说明分属
    两个相邻气泡，禁止合并。
    """
    if not regions:
        return []
    sides = sorted(min(r.box.w, r.box.h) for r in regions)
    unit = max(4, sides[len(sides) // 2])
    v_gap = unit * 0.8   # 同一气泡的行距一般在 0.8 行高以内
    h_gap = unit * 1.0   # 同一行的分段 / 竖排相邻列

    masks = ()
    if ink is not None:
        masks = tuple(ink) if isinstance(ink, (tuple, list)) else (ink,)

    def _blocked(band: np.ndarray, vertical_stack: bool) -> bool:
        """走廊是否被墨迹"切断"（存在任意形状的贯穿分界线）。

        用连通性判定而不是找直线：把非墨像素做连通域，看走廊的
        两个边缘是否仍互相连通——直线、斜线、弧形边框都切得断连通，
        而零散的装饰墨迹切不断。整片都是"墨"说明掩码极性不适用
        （深色页面上白气泡内部在亮色掩码里全是"墨"），直接忽略。
        """
        if band.size == 0 or band.shape[0] < 2 or band.shape[1] < 2:
            return False
        if float(band.mean()) >= 0.5:
            return False  # 极性不适用
        if cv2 is None:  # 无 OpenCV 退化为找横平竖直的线
            axis = 1 if vertical_stack else 0
            return bool((band.mean(axis=axis) > 0.6).any())
        passable = (~band).astype(np.uint8)
        _n, labels = cv2.connectedComponents(passable, connectivity=8)
        if vertical_stack:
            first, last = labels[0], labels[-1]
            first_ok, last_ok = passable[0] > 0, passable[-1] > 0
        else:
            first, last = labels[:, 0], labels[:, -1]
            first_ok, last_ok = passable[:, 0] > 0, passable[:, -1] > 0
        near_ids = set(first[first_ok].tolist())
        far_ids = set(last[last_ok].tolist())
        return not (near_ids & far_ids)

    def separated(a: Box, b: Box, vertical_stack: bool) -> bool:
        """两框之间的走廊被分界线切断 → 判定为不同气泡。"""
        if vertical_stack:
            x1, x2 = max(a.x, b.x), min(a.x2, b.x2)
            y1, y2 = min(a.y2, b.y2), max(a.y, b.y)
            if y2 - y1 < 2 or x2 - x1 < 4:
                return False
            return any(_blocked(m[y1:y2, x1:x2], True) for m in masks)
        y1, y2 = max(a.y, b.y), min(a.y2, b.y2)
        x1, x2 = min(a.x2, b.x2), max(a.x, b.x)
        if x2 - x1 < 2 or y2 - y1 < 4:
            return False
        return any(_blocked(m[y1:y2, x1:x2], False) for m in masks)

    def same_block(a: Box, b: Box) -> bool:
        x_overlap = min(a.x2, b.x2) - max(a.x, b.x)
        y_overlap = min(a.y2, b.y2) - max(a.y, b.y)
        # 竖直堆叠（横排文字的上下行）
        if x_overlap >= 0.4 * min(a.w, b.w) and -y_overlap <= v_gap:
            return not separated(a, b, vertical_stack=True)
        # 水平接续（同一行的分段 / 竖排文字的相邻列）
        if y_overlap >= 0.6 * min(a.h, b.h) and -x_overlap <= h_gap:
            return not separated(a, b, vertical_stack=False)
        return False

    parent = list(range(len(regions)))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    # 按 y 排序做扫描线剪枝：same_block 成立的必要条件是候选行的顶边
    # 不超过当前行底边 + v_gap（竖直堆叠、水平接续两种关系都要求 y 邻近），
    # 超出即可跳出内层。same_block 对称，比较顺序不影响连通闭包。
    order = sorted(range(len(regions)), key=lambda k: regions[k].box.y)
    for oi, i in enumerate(order):
        reach = regions[i].box.y2 + v_gap
        for oj in range(oi + 1, len(order)):  # 索引遍历，不做 O(n) 切片拷贝
            j = order[oj]
            if regions[j].box.y > reach:
                break  # y 已排序，后面的只会更远
            if same_block(regions[i].box, regions[j].box):
                parent[find(i)] = find(j)

    groups: dict[int, list[TextRegion]] = {}
    for i, r in enumerate(regions):
        groups.setdefault(find(i), []).append(r)

    merged = []
    for grp in groups.values():
        vertical = sum(1 for r in grp if r.vertical) * 2 > len(grp)
        ordered = sorted(grp, key=(lambda r: -r.box.x) if vertical else (lambda r: r.box.y))
        for part in _split_by_pitch(ordered, vertical, unit):
            box = part[0].box
            for r in part[1:]:
                box = box.union(r.box)
            text = "\n".join(r.text for r in part if r.text.strip())
            conf = sum(r.confidence for r in part) / len(part)
            merged.append(
                TextRegion(box=box, vertical=vertical, text=text, confidence=conf)
            )
    return merged


def _split_by_pitch(
    lines: list[TextRegion], vertical: bool, unit: float
) -> list[list[TextRegion]]:
    """按"行距节奏"把误合的块切开。

    OCR 检测框自带余量（框比字高），框与框的间隙会被余量吃掉，
    几何间距在真实页面上失真；而"行顶到行顶"的节拍（pitch）不受余量
    影响——段落内部节拍稳定，跨气泡处节拍突跳。检测到突跳
    （>1.6×基准节拍，且超过 1.2 个字高的绝对下限）就在那里切开。
    """
    if len(lines) < 3:
        return [lines]
    if vertical:  # 竖排列从右往左，节拍取相邻列左缘的距离
        pitches = [lines[i - 1].box.x - lines[i].box.x for i in range(1, len(lines))]
    else:
        pitches = [lines[i].box.y - lines[i - 1].box.y for i in range(1, len(lines))]
    positive = [p for p in pitches if p > 0]
    if not positive:
        return [lines]
    base = max(min(positive), unit * 0.6)
    threshold = max(1.6 * base, unit * 1.2)
    parts: list[list[TextRegion]] = [[lines[0]]]
    for i in range(1, len(lines)):
        if pitches[i - 1] > threshold:
            parts.append([lines[i]])
        else:
            parts[-1].append(lines[i])
    return parts


def sort_reading_order(
    regions: list[TextRegion], width: int, height: int, source_lang: str
) -> list[TextRegion]:
    """按阅读顺序排序：日漫从右到左，其余从左到右；都是先上后下。"""
    band = max(1, int(height * 0.12))
    rtl = source_lang == "ja"

    def key(r: TextRegion):
        cx, cy = r.box.center
        return (int(cy) // band, -cx if rtl else cx, cy)

    return sorted(regions, key=key)
