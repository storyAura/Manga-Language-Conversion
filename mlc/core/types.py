"""核心数据结构。全部是不可变对象：任何"修改"都返回新对象。"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class Box:
    """矩形区域（像素坐标，x/y 为左上角）。"""

    x: int
    y: int
    w: int
    h: int

    @property
    def x2(self) -> int:
        return self.x + self.w

    @property
    def y2(self) -> int:
        return self.y + self.h

    @property
    def area(self) -> int:
        return self.w * self.h

    @property
    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2, self.y + self.h / 2)

    def expand(self, px: int, bound_w: int | None = None, bound_h: int | None = None) -> "Box":
        """四周向外扩 px 像素，并裁剪到图像边界内。"""
        x1, y1 = self.x - px, self.y - px
        x2, y2 = self.x2 + px, self.y2 + px
        x1, y1 = max(0, x1), max(0, y1)
        if bound_w is not None:
            x2 = min(bound_w, x2)
        if bound_h is not None:
            y2 = min(bound_h, y2)
        return Box(int(x1), int(y1), int(max(1, x2 - x1)), int(max(1, y2 - y1)))

    def union(self, other: "Box") -> "Box":
        x1, y1 = min(self.x, other.x), min(self.y, other.y)
        x2, y2 = max(self.x2, other.x2), max(self.y2, other.y2)
        return Box(x1, y1, x2 - x1, y2 - y1)

    def intersects(self, other: "Box", gap: int = 0) -> bool:
        """两个框是否相交（gap>0 时：间距小于 gap 也算相邻）。"""
        return not (
            self.x2 + gap < other.x
            or other.x2 + gap < self.x
            or self.y2 + gap < other.y
            or other.y2 + gap < self.y
        )

    def scale(self, factor: float) -> "Box":
        return Box(
            int(round(self.x * factor)),
            int(round(self.y * factor)),
            max(1, int(round(self.w * factor))),
            max(1, int(round(self.h * factor))),
        )

    def to_dict(self) -> dict[str, int]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}


@dataclass(frozen=True)
class TextRegion:
    """页面上的一块文字：位置 + 原文 + 译文 + 排版方向。"""

    box: Box
    vertical: bool = False          # 原文是否竖排（检测阶段推断）
    text: str = ""                  # OCR 识别出的原文
    translation: str | None = None  # 翻译结果；None=尚未翻译，""=服务返回了空译文
    render_vertical: bool = False   # 译文以竖排渲染
    confidence: float = 1.0

    def with_(self, **changes: Any) -> "TextRegion":
        """返回替换了部分字段的新对象（不改动自身）。"""
        return replace(self, **changes)

    def to_dict(self) -> dict[str, Any]:
        return {
            "box": self.box.to_dict(),
            "vertical": self.vertical,
            "text": self.text,
            "translation": self.translation,
            "render_vertical": self.render_vertical,
            "confidence": round(self.confidence, 3),
        }


@dataclass(frozen=True)
class PageResult:
    """一页的处理结果汇总，可导出为 JSON 便于校对。"""

    width: int
    height: int
    source_lang: str
    target_lang: str
    regions: tuple[TextRegion, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "width": self.width,
            "height": self.height,
            "source_lang": self.source_lang,
            "target_lang": self.target_lang,
            "regions": [r.to_dict() for r in self.regions],
        }
