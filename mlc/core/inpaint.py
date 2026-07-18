"""覆盖原文：把文字笔画"涂掉"，为植入译文腾出干净的底。

核心思路（有 OpenCV 时）：对整页深色像素做连通域分析，
把"与 OCR 框内笔画同属一个连通成分"的墨迹整体作为覆盖掩码——
文字的出头笔画会被完整盖掉（OCR 框贴字太紧也不怕），
而气泡轮廓、对话框边框因为是独立成分且明显大于文字框，被识别为
"容器"排除在外，一个像素都不会伤到。

填充方式：
- fill    掩码像素涂成周边中位数色（气泡纯色底）
- inpaint 用修复算法（Telea）从周围"长"出背景（文字压在画面上）
auto 按周边像素波动自动二选一。无 OpenCV 时退化为矩形覆盖。
"""
from __future__ import annotations

import numpy as np
from PIL import Image

from ..log import get_logger
from .detect import otsu_threshold
from .types import Box, TextRegion

log = get_logger(__name__)

try:
    import cv2
except ImportError:  # pragma: no cover - 环境相关
    cv2 = None

UNIFORM_STD = 22.0   # 周边像素标准差低于该值 → 认为是纯色底（典型气泡）
CONTAINER_RATIO = 1.2  # 成分两个维度都比文字框大这个倍数 → 判定为容器轮廓


def cover_regions(
    img: Image.Image,
    regions: list[TextRegion] | tuple[TextRegion, ...],
    mode: str = "auto",
    pad_ratio: float = 0.14,
) -> Image.Image:
    """返回覆盖了所有文字区域的新图，不修改原图。"""
    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]
    gray = np.asarray(img.convert("L"))

    # 文字有两种极性：浅底深字（普通漫画）和深底亮字（终端风、夜景页）。
    # 墨迹掩码与连通域按需构建并缓存。
    ink_cache: dict[str, np.ndarray] = {}
    comp_cache: dict[str, object] = {}

    def ink_of(polarity: str) -> np.ndarray:
        if polarity not in ink_cache:
            ink_cache[polarity] = _ink_mask(gray, polarity)
        return ink_cache[polarity]

    def comps_of(polarity: str):
        if polarity not in comp_cache:
            comp_cache[polarity] = _component_stats(ink_of(polarity))
        return comp_cache[polarity]

    bg_cache: dict[str, object] = {}

    def bg_comps_of(polarity: str):
        """背景（非墨迹）像素的连通域：气泡内部被轮廓线圈成独立成分。"""
        if polarity not in bg_cache:
            bg_cache[polarity] = _component_stats(~ink_of(polarity))
        return bg_cache[polarity]

    # 先为全部区域算好几何与极性：得知每种极性最后一次被用到的位置，
    # 用完立即释放它的整页掩码 / 连通域缓存。混合明暗的大页上，
    # 两种极性各一套 bool 掩码 + 两张 int32 标签图同时常驻可达数百 MB，
    # 提前释放能把峰值内存砍掉约一半（处理顺序与结果完全不变）。
    prepared = []
    for r in regions:
        pad = max(3, int(min(r.box.w, r.box.h) * pad_ratio))
        padded = r.box.expand(pad, w, h)
        grow = max(12, min(60, int(min(r.box.w, r.box.h) * 0.9)))
        thickness = max(3, pad // 2)
        window = padded.expand(grow, w, h)
        polarity = _pick_polarity(gray, (padded, window))
        prepared.append((r, pad, padded, grow, thickness, polarity))
    last_use = {item[5]: idx for idx, item in enumerate(prepared)}

    for idx, (r, pad, padded, grow, thickness, polarity) in enumerate(prepared):
        ink, components = ink_of(polarity), comps_of(polarity)

        if components is None:  # 无 OpenCV：矩形覆盖兜底
            box = expand_to_clean_edges(ink, padded)
            ring = _ring_pixels(arr, box, thickness)
            med = np.median(ring, axis=0) if ring.size else np.array([255.0] * 3)
            arr[box.y : box.y2, box.x : box.x2] = med.astype(np.uint8)
            if last_use[polarity] == idx:
                for cache in (ink_cache, comp_cache, bg_cache):
                    cache.pop(polarity, None)
            continue

        cap, text_mask, cont_mask = _region_masks(
            components, r.box, padded, w, h, pad, grow
        )
        # 背景色取样：贴着文字的环、但剔除墨迹像素——既不会被压在环上的
        # 笔画染成"字色"，也不会因为跑太远采到气泡外的页面底色。
        ring = _ring_pixels(arr, padded, thickness, exclude=ink)
        if ring.shape[0] < 40:  # 环几乎全是墨迹：往外扩一圈再试
            ring = _ring_pixels(arr, cap, thickness, exclude=ink)
        if ring.size:
            med = np.median(ring, axis=0)
            std = float(ring.std(axis=0).mean())
        else:
            med, std = np.array([255.0, 255.0, 255.0]), 0.0
        use_fill = mode == "fill" or (mode == "auto" and std <= UNIFORM_STD)

        crop = arr[cap.y : cap.y2, cap.x : cap.x2]
        if use_fill:
            # 纯色底（典型气泡）：整个检测框垫上周围颜色——水密覆盖，
            # 不依赖阈值抠字，抗锯齿/压缩噪声都不可能留下残迹；
            # 只有"容器轮廓"的像素被豁免，气泡边框穿过框角也不受伤。
            rect = np.zeros(crop.shape[:2], dtype=bool)
            rect[
                padded.y - cap.y : padded.y2 - cap.y,
                padded.x - cap.x : padded.x2 - cap.x,
            ] = True
            # 几何约束：只涂"与文字同属一个背景连通域"的像素。
            # 气泡内部被轮廓线圈成独立连通域，检测框的角戳出气泡时，
            # 外面的画面属于别的连通域，不会被误涂。
            bg = bg_comps_of(polarity)
            if bg is not None:
                bg_labels, _ = bg
                tight_bg = bg_labels[r.box.y : r.box.y2, r.box.x : r.box.x2]
                vals = tight_bg[tight_bg != 0]  # 0 = 墨迹像素
                if vals.size:
                    ids, counts = np.unique(vals, return_counts=True)
                    dominant = ids[int(np.argmax(counts))]  # 文字所在的那个背景域
                    sub_bg = bg_labels[cap.y : cap.y2, cap.x : cap.x2]
                    rect &= sub_bg == dominant
            cover = (rect | text_mask) & ~cont_mask
            crop[cover] = med.astype(np.uint8)
        else:
            # 复杂背景（文字压画面）：只修复笔画像素，尽量保住画面
            _telea(crop, text_mask & ~cont_mask)
        if last_use[polarity] == idx:  # 该极性不再被用到：立即释放整页缓存
            for cache in (ink_cache, comp_cache, bg_cache):
                cache.pop(polarity, None)
    return Image.fromarray(arr)


def _pick_polarity(gray: np.ndarray, boxes) -> str:
    """判断区域是"浅底深字"（dark）还是"深底亮字"（bright）。

    原理：背景总是包围文字。对窗口做局部大津分割后看窗口边框——
    边框大多在阈值下方 → 背景是深色 → 墨迹是亮的，反之亦然。
    第一层窗口（贴文字）边框可能压在字上分不清（五五开），
    就升级到更大的窗口再判；都判不出来按最常见的浅底深字处理。
    """
    for b in boxes:
        win = gray[b.y : b.y2, b.x : b.x2]
        if win.size < 16 or win.shape[0] < 5 or win.shape[1] < 5:
            continue
        t = otsu_threshold(win)
        border = np.concatenate([
            win[:2].ravel(), win[-2:].ravel(),
            win[:, :2].ravel(), win[:, -2:].ravel(),
        ])
        frac_low = float((border < t).mean())
        if frac_low <= 0.35:
            return "dark"    # 边框以浅色为主 → 浅底深字
        if frac_low >= 0.65:
            return "bright"  # 边框以深色为主 → 深底亮字
    return "dark"


def _ink_mask(gray: np.ndarray, polarity: str) -> np.ndarray:
    """"墨迹"像素判定。

    自适应阈值（相对局部均值）能抓住抗锯齿的灰色笔画边缘，
    全局阈值补上粗笔画的实心内部，两者取并集召回最全。
    """
    t = otsu_threshold(gray)
    if cv2 is None:
        if polarity == "dark":
            return gray < min(t, 160)
        return gray > max(t, 96)
    if polarity == "dark":
        adaptive = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 31, 12
        ).astype(bool)
        global_mask = gray < min(t, 160)
    else:
        adaptive = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 31, -12
        ).astype(bool)
        global_mask = gray > max(t, 96)
    return adaptive | global_mask


def _component_stats(dark: np.ndarray):
    """整页深色像素的连通域标注（无 OpenCV 时返回 None，走退化方案）。"""
    if cv2 is None:
        return None
    _n, labels, stats, _ = cv2.connectedComponentsWithStats(
        dark.astype(np.uint8), connectivity=8
    )
    return labels, stats


def _region_masks(
    components, tight: Box, padded: Box, w: int, h: int, pad: int, grow: int
):
    """构造该文字区域的两张掩码。

    返回 (cap, text_mask, cont_mask)：cap 是工作窗口（带生长上限）；
    text_mask 是"文字笔画"像素（含 OCR 框外的出头笔画）；
    cont_mask 是"容器轮廓"像素（气泡边框等，覆盖时要豁免）。
    """
    labels, stats = components
    cap = padded.expand(grow, w, h)

    def is_container(i: int) -> bool:
        sw, sh = int(stats[i][2]), int(stats[i][3])
        return sw >= tight.w * CONTAINER_RATIO and sh >= tight.h * CONTAINER_RATIO

    def collect(seed: Box) -> set[int]:
        ids = np.unique(labels[seed.y : seed.y2, seed.x : seed.x2])
        return {int(i) for i in ids if i != 0 and not is_container(int(i))}

    # 迭代收集文字成分：有些字的顶部小笔画与主体不连通、又完全在
    # OCR 框外（框贴字太紧时）。用已收集笔画的外接范围作新种子再扫。
    keep: set[int] = set()
    seed = tight
    for _ in range(3):
        found = collect(seed)
        if found <= keep:
            break
        keep |= found
        x1 = max(cap.x, min(int(stats[i][0]) for i in keep))
        y1 = max(cap.y, min(int(stats[i][1]) for i in keep))
        x2 = min(cap.x2, max(int(stats[i][0] + stats[i][2]) for i in keep))
        y2 = min(cap.y2, max(int(stats[i][1] + stats[i][3]) for i in keep))
        if x2 <= x1 or y2 <= y1:
            break
        seed = Box(x1, y1, x2 - x1, y2 - y1)

    # 容器成分：出现在 padded 范围内、且明显大于文字框的（气泡轮廓穿过框角）
    ids_padded = np.unique(labels[padded.y : padded.y2, padded.x : padded.x2])
    containers = {int(i) for i in ids_padded if i != 0 and is_container(int(i))}

    sub = labels[cap.y : cap.y2, cap.x : cap.x2]
    text_mask = (
        np.isin(sub, np.asarray(sorted(keep)))
        if keep
        else np.zeros(sub.shape, dtype=bool)
    )
    if text_mask.any():
        k = max(3, pad // 2) * 2 + 1  # 膨胀盖掉笔画的抗锯齿灰边
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
        text_mask = cv2.dilate(text_mask.astype(np.uint8), kernel).astype(bool)
    cont_mask = (
        np.isin(sub, np.asarray(sorted(containers)))
        if containers
        else np.zeros(sub.shape, dtype=bool)
    )
    if cont_mask.any():
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
        cont_mask = cv2.dilate(cont_mask.astype(np.uint8), kernel).astype(bool)
    return cap, text_mask, cont_mask


def _telea(crop: np.ndarray, mask: np.ndarray) -> None:
    """用修复算法把掩码区域从周围背景"长"回来（就地修改 crop）。"""
    if crop.shape[0] < 8 or crop.shape[1] < 8:
        crop[mask] = np.median(crop.reshape(-1, 3), axis=0).astype(np.uint8)
        return
    repaired = cv2.inpaint(crop, mask.astype(np.uint8) * 255, 3, cv2.INPAINT_TELEA)
    crop[:] = repaired


def expand_to_clean_edges(dark: np.ndarray, box: Box, max_grow: int = 0) -> Box:
    """矩形兜底方案：把 box 四条边分别向外扩，直到边缘不再压着深色笔画。

    每条边有独立的生长预算（默认约为短边的 90%，最多 60px）。
    """
    h, w = dark.shape
    if max_grow <= 0:
        max_grow = max(12, min(60, int(min(box.w, box.h) * 0.9)))
    x1, y1 = box.x, box.y
    x2, y2 = min(box.x2, w), min(box.y2, h)
    if x2 <= x1 or y2 <= y1:
        return box

    budget = max_grow
    while budget > 0 and y1 > 0 and dark[y1, x1:x2].any():
        y1 -= 1
        budget -= 1
    budget = max_grow
    while budget > 0 and y2 < h and dark[y2 - 1, x1:x2].any():
        y2 += 1
        budget -= 1
    y2 = min(y2, h)
    budget = max_grow
    while budget > 0 and x1 > 0 and dark[y1:y2, x1].any():
        x1 -= 1
        budget -= 1
    budget = max_grow
    while budget > 0 and x2 < w and dark[y1:y2, x2 - 1].any():
        x2 += 1
        budget -= 1
    x2 = min(x2, w)
    return Box(x1, y1, x2 - x1, y2 - y1)


def _ring_pixels(
    arr: np.ndarray, box: Box, thickness: int, exclude: np.ndarray | None = None
) -> np.ndarray:
    """取 box 外侧一圈像素（用来判断背景色和均匀程度）。

    exclude 给定时剔除其中为 True 的像素（如墨迹掩码），
    保证采到的是真正的背景。
    """
    h, w = arr.shape[:2]
    outer = box.expand(thickness, w, h)
    bands = [
        ((outer.y, box.y), (outer.x, outer.x2)),   # 上
        ((box.y2, outer.y2), (outer.x, outer.x2)),  # 下
        ((box.y, box.y2), (outer.x, box.x)),        # 左
        ((box.y, box.y2), (box.x2, outer.x2)),      # 右
    ]
    flat = []
    for (y1, y2), (x1, x2) in bands:
        if y2 <= y1 or x2 <= x1:
            continue
        pixels = arr[y1:y2, x1:x2].reshape(-1, 3)
        if exclude is not None:
            keep = ~exclude[y1:y2, x1:x2].reshape(-1)
            pixels = pixels[keep]
        if pixels.size:
            flat.append(pixels)
    if not flat:
        return np.empty((0, 3), dtype=np.float64)
    return np.concatenate(flat).astype(np.float64)
