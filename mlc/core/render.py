"""把译文按气泡大小自动排版并画回图片。

- 横排（中 / 英 / 韩）：拉丁词保持完整、CJK 逐字换行，逐行居中。
- 竖排（日）：从右往左排列，每列从上往下；长音符、括号等字符旋转 90°，
  句读点移到格子的右上角，符合日文竖排习惯。
字号用二分搜索找"能塞进框里的最大值"。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..fonts import find_font, load_font
from ..log import get_logger
from .types import Box, TextRegion

log = get_logger(__name__)


@dataclass(frozen=True)
class TextStyle:
    fill: str = "auto"          # 文字颜色；auto = 按底色亮度选黑 / 白
    stroke: str = "auto"        # 描边颜色；auto = 与文字颜色相反
    stroke_width: int = -1      # 描边宽度；-1 = 底色干净时不描边，否则描 2px
    line_spacing: float = 1.15  # 行距（竖排时是字距）
    col_spacing: float = 1.16   # 竖排列距
    padding_ratio: float = 0.05  # 文字与框边缘的留白比例
    min_font: int = 9
    max_font: int = 72
    font_scale: float = 1.0     # 用户整体缩放：在自动最大字号上再乘系数
                                # （>1 允许溢出气泡，由用户自行取舍）


# 各文字系统的判定（用于字体回退：字体缺字形会渲染成"豆腐块"）
_HANGUL_RE = re.compile(r"[가-힯ᄀ-ᇿ㄰-㆏]")
_KANA_RE = re.compile(r"[぀-ヿㇰ-ㇿ]")
_HAN_RE = re.compile(r"[一-鿿㐀-䶿]")

# 竖排时需要旋转 90° 的字符（横线类、括号类）
_ROTATE_IN_VERTICAL = set("ー―‐-−–—〜~…‥（）()［］[]｛｝{}「」『』〈〉《》＜＞<>≪≫=＝：；・")
# 竖排时移到格子右上角的句读点
_SHIFT_IN_VERTICAL = set("、。，．,.")

_TOKEN_RE = re.compile(r"[A-Za-z0-9]+[''’]?[A-Za-z0-9]*|\s+|.", re.DOTALL)

# 行首禁则：这些标点不能出现在行首，宁可让上一行稍微超宽
_NO_LINE_START = set(".,!?;:)]}»’”，。！？；：、…』」）】》")


def tokenize(text: str) -> list[str]:
    """把文本拆成换行单元：拉丁词 / 数字保持完整，CJK 逐字。"""
    return _TOKEN_RE.findall(text)


def wrap_tokens(tokens: list[str], measure, max_w: float, break_words: bool = True) -> list[str]:
    """按可用宽度换行。measure(s) 返回字符串 s 的渲染宽度。

    break_words=False 时超宽的完整单词不硬切，整词独占一行（超宽）——
    字号二分搜索用这个模式，让"拆词才能塞下"的大字号判为不合格，
    自然选到能保持整词的字号；只有兜底排版才允许硬切。
    """
    lines: list[str] = []

    def hard_break(text: str) -> str:
        """超宽文本硬切：二分找能放进宽度的最长前缀（前缀宽度随长度
        单调递增），切出满行、返回余量。逐字符回退在几百字符的
        无空格文本上会退化到秒级，必须二分。"""
        while measure(text) > max_w and len(text) > 1:
            lo, hi, k = 1, len(text) - 1, 1
            while lo <= hi:
                mid = (lo + hi) // 2
                if measure(text[:mid]) <= max_w:
                    k = mid
                    lo = mid + 1
                else:
                    hi = mid - 1
            lines.append(text[:k])
            text = text[k:]
        return text

    cur = ""
    for tok in tokens:
        if "\n" in tok:
            if cur.strip():
                lines.append(cur.rstrip())
            cur = ""
            continue
        if not cur and not tok.strip():
            continue  # 行首空白丢弃
        if cur and tok in _NO_LINE_START:
            # 行首禁则：标点不能开新行。放得下就直接跟上；
            # 前一个字符也是禁则标点时允许悬挂超宽。
            if measure(cur + tok) <= max_w or len(cur) <= 1 or cur[-1] in _NO_LINE_START:
                cur += tok
                continue
            # 禁则下移：把标点连同前面的"一个字"移到下一行。
            # 对拉丁文本，"一个字"必须是整个单词——只移最后一个字母
            # 会把 weather. 拆成 weathe / r.（实测 bug）；
            # CJK 单字自成换行单位，仍只移一个字。
            cut = len(cur) - 1
            while (
                cut > 0
                and cur[cut].isascii() and cur[cut].isalnum()
                and cur[cut - 1].isascii() and cur[cut - 1].isalnum()
            ):
                cut -= 1
            if cut <= 0:
                cur += tok  # 整行就是一个词：悬挂超宽，交给字号搜索淘汰
            else:
                lines.append(cur[:cut].rstrip())
                cur = cur[cut:] + tok
                if break_words:
                    cur = hard_break(cur)
            continue
        if not cur or measure(cur + tok) <= max_w:
            cur += tok
            # 单个 token 本身就超宽（超长英文词 / URL / 序列号）：硬切兜底
            if break_words:
                cur = hard_break(cur)
        else:
            lines.append(cur.rstrip())
            cur = tok if tok.strip() else ""
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def _line_height(font: ImageFont.FreeTypeFont, spacing: float) -> int:
    ascent, descent = font.getmetrics()
    return max(1, int((ascent + descent) * spacing))


def _fit_width(font: ImageFont.FreeTypeFont, line: str) -> float:
    """行宽判定：允许一个行尾禁则标点悬挂在框外（传统排版的悬挂式禁则）。"""
    if len(line) > 1 and line[-1] in _NO_LINE_START:
        return float(font.getlength(line[:-1]))
    return float(font.getlength(line))


def merge_soft_breaks(text: str) -> str:
    """把文本里的换行当"软分隔"合并成一个段落。

    气泡里的多行原文被 OCR 按行合并（\\n 连接），翻译服务会把换行原样
    带回来；若当硬换行排版，会得到几行很短的句子、字号被行数卡得很小。
    合并后交给排版器整段重新折行，字号能吃满整个框。
    相邻两段的接缝处：任一侧是 CJK 就直接相连，纯拉丁之间补一个空格。
    """
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    merged = lines[0]
    for line in lines[1:]:
        if not merged[-1].isascii() or not line[0].isascii():
            merged += line
        else:
            merged += " " + line
    return merged


def layout_horizontal(
    text: str, font_path: str, inner: Box, style: TextStyle
) -> tuple[int, list[str]]:
    """二分搜索能放进框里的最大字号。返回 (字号, 行列表)。

    搜索阶段禁止拆分完整单词（break_words=False）：否则"26 号字拆开
    weather 也能塞下"会骗过 fits 判定，压过"20 号字整词正好放下"，
    英文单词被莫名切成两行。只有连最小字号都放不下（超长 URL /
    序列号），兜底分支才启用硬切。
    """
    tokens = tokenize(merge_soft_breaks(text))
    lo, hi = style.min_font, max(style.min_font, min(style.max_font, inner.h))
    best: tuple[int, list[str]] | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        font = load_font(font_path, mid)
        lines = wrap_tokens(tokens, font.getlength, inner.w, break_words=False)
        line_h = _line_height(font, style.line_spacing)
        max_line_w = max((_fit_width(font, ln) for ln in lines), default=0.0)
        if line_h * len(lines) <= inner.h and max_line_w <= inner.w:
            best = (mid, lines)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:  # 连最小字号也放不下：允许硬切拆词 / 溢出，尽量排
        font = load_font(font_path, style.min_font)
        lines = wrap_tokens(tokens, font.getlength, max(inner.w, style.min_font * 2))
        best = (style.min_font, lines)
    if style.font_scale != 1.0:
        # 用户缩放：在自动求得的最大字号上乘系数，按新字号重新折行。
        # 放大可能竖向溢出气泡（用户自选）；宽度仍按框宽折行不横向出界。
        size = max(style.min_font, round(best[0] * style.font_scale))
        font = load_font(font_path, size)
        best = (size, wrap_tokens(tokens, font.getlength, inner.w))
    return best


def _break_columns(chars: list[str], size: int, max_h: int, style: TextStyle) -> list[str]:
    """把字符流切成竖排的列；\\n 表示强制换列。"""
    step = max(1, int(size * style.line_spacing))
    per_col = max(1, max_h // step)
    cols: list[str] = []
    cur = ""
    for c in chars:
        if c == "\n":
            if cur:
                cols.append(cur)
            cur = ""
            continue
        cur += c
        if len(cur) >= per_col:
            cols.append(cur)
            cur = ""
    if cur:
        cols.append(cur)
    return cols or [""]


def layout_vertical(
    text: str, font_path: str, inner: Box, style: TextStyle
) -> tuple[int, list[str]]:
    """竖排版面：二分搜索最大字号。返回 (字号, 列列表)，列序为从右到左。"""
    chars = [c for c in merge_soft_breaks(text) if not c.isspace()]
    lo, hi = style.min_font, max(style.min_font, min(style.max_font, inner.w))
    best: tuple[int, list[str]] | None = None
    while lo <= hi:
        mid = (lo + hi) // 2
        cols = _break_columns(chars, mid, inner.h, style)
        col_w = max(1, int(mid * style.col_spacing))
        if col_w * len(cols) <= inner.w:
            best = (mid, cols)
            lo = mid + 1
        else:
            hi = mid - 1
    if best is None:
        best = (style.min_font, _break_columns(chars, style.min_font, inner.h, style))
    if style.font_scale != 1.0:
        size = max(style.min_font, round(best[0] * style.font_scale))
        best = (size, _break_columns(chars, size, inner.h, style))
    return best


def font_for_text(target_lang: str, text: str, override: str = "") -> str:
    """按文本实际包含的文字系统选字体，避免"豆腐块"。

    英文字体不含 CJK 字形；译文里混着汉字/假名/谚文时（人名、翻译服务
    保留原文等），按检测到的文字系统回退到能覆盖它的 CJK 字体。
    中日字体覆盖拉丁+汉字+假名，但都不含谚文，谚文一律回退韩文字体。
    """
    if override:
        return str(find_font(target_lang, override))
    if target_lang != "ko" and _HANGUL_RE.search(text):
        return str(find_font("ko"))
    if target_lang in ("en", "ko"):
        if _KANA_RE.search(text):
            return str(find_font("ja"))
        if _HAN_RE.search(text):
            return str(find_font("zh"))
    return str(find_font(target_lang))


def render_page(
    img: Image.Image,
    regions: list[TextRegion] | tuple[TextRegion, ...],
    target_lang: str,
    style: TextStyle = TextStyle(),
    font_override: str = "",
) -> Image.Image:
    """把每个区域的译文画到（已覆盖原文的）图上，返回新图。"""
    out = img.copy()
    for region in regions:
        _render_one(out, region, target_lang, style, font_override)
    return out


def _render_one(
    img: Image.Image,
    region: TextRegion,
    target_lang: str,
    style: TextStyle,
    font_override: str,
) -> None:
    if region.translation is None:
        text = region.text.strip()  # 尚未翻译：按原文渲染（预览/测试场景）
    else:
        text = region.translation.strip()
        if not text and region.text.strip():
            # 翻译服务明确返回了空译文：绝不能把原文写回去冒充译文，
            # 保留已覆盖的干净底并留警告供校对
            log.warning("区域译文为空，已跳过渲染（原文: %.20s…）", region.text)
            return
    if not text:
        return
    font_path = font_for_text(target_lang, text, font_override)
    pad = max(2, int(min(region.box.w, region.box.h) * style.padding_ratio))
    inner = Box(
        region.box.x + pad,
        region.box.y + pad,
        max(4, region.box.w - 2 * pad),
        max(4, region.box.h - 2 * pad),
    )
    fill, stroke_fill, stroke_w = _pick_colors(img, region.box, style)
    draw = ImageDraw.Draw(img)
    if region.render_vertical:
        size, cols = layout_vertical(text, font_path, inner, style)
        _draw_vertical(draw, img, cols, size, inner, font_path, style, fill, stroke_fill, stroke_w)
    else:
        size, lines = layout_horizontal(text, font_path, inner, style)
        _draw_horizontal(draw, lines, size, inner, font_path, style, fill, stroke_fill, stroke_w)


def _pick_colors(img: Image.Image, box: Box, style: TextStyle) -> tuple[str, str, int]:
    """根据（已覆盖的）底色决定文字黑白、是否描边。"""
    crop = img.crop((box.x, box.y, box.x2, box.y2)).convert("L")
    arr = np.asarray(crop, dtype=np.float32)
    lum = float(arr.mean()) if arr.size else 255.0
    std = float(arr.std()) if arr.size else 0.0
    fill = style.fill if style.fill != "auto" else ("black" if lum >= 128 else "white")
    stroke_w = style.stroke_width if style.stroke_width >= 0 else (0 if std < 25 else 2)
    if style.stroke != "auto":
        stroke_fill = style.stroke
    else:
        stroke_fill = "white" if fill == "black" else "black"
    return fill, stroke_fill, stroke_w


def _draw_horizontal(draw, lines, size, inner, font_path, style, fill, stroke_fill, stroke_w):
    font = load_font(font_path, size)
    line_h = _line_height(font, style.line_spacing)
    total_h = line_h * len(lines)
    y = inner.y + max(0, (inner.h - total_h) // 2) + line_h // 2
    cx = inner.x + inner.w // 2
    for ln in lines:
        draw.text(
            (cx, y), ln, font=font, fill=fill, anchor="mm",
            stroke_width=stroke_w, stroke_fill=stroke_fill,
        )
        y += line_h


def _draw_vertical(draw, img, cols, size, inner, font_path, style, fill, stroke_fill, stroke_w):
    font = load_font(font_path, size)
    step = max(1, int(size * style.line_spacing))
    col_w = max(1, int(size * style.col_spacing))
    total_w = col_w * len(cols)
    # 整块在框内水平居中；第一列贴最右
    x_right = inner.x + inner.w - max(0, (inner.w - total_w) // 2)
    # 竖排惯例：所有列顶部对齐（整块按最长列垂直居中）
    block_h = step * max((len(c) for c in cols), default=1)
    y_top = inner.y + max(0, (inner.h - block_h) // 2) + step // 2
    for ci, col in enumerate(cols):
        cx = x_right - ci * col_w - col_w // 2
        y = y_top
        for ch in col:
            if ch in _SHIFT_IN_VERTICAL:
                draw.text(
                    (cx + int(size * 0.28), y - int(size * 0.28)), ch, font=font,
                    fill=fill, anchor="mm", stroke_width=stroke_w, stroke_fill=stroke_fill,
                )
            elif ch in _ROTATE_IN_VERTICAL or (ch.isascii() and not ch.isspace()):
                _paste_rotated(img, ch, font, size, (cx, y), fill, stroke_fill, stroke_w)
            else:
                draw.text(
                    (cx, y), ch, font=font, fill=fill, anchor="mm",
                    stroke_width=stroke_w, stroke_fill=stroke_fill,
                )
            y += step


def _paste_rotated(img, ch, font, size, center, fill, stroke_fill, stroke_w):
    """把单个字符画在透明小图上旋转 90° 再贴回，用于竖排里的横线 / 西文。"""
    side = size * 2 + (stroke_w + 2) * 2
    tile = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    td = ImageDraw.Draw(tile)
    td.text(
        (side // 2, side // 2), ch, font=font, fill=fill, anchor="mm",
        stroke_width=stroke_w, stroke_fill=stroke_fill,
    )
    tile = tile.rotate(-90, resample=Image.BICUBIC)
    img.paste(tile, (int(center[0]) - side // 2, int(center[1]) - side // 2), tile)
