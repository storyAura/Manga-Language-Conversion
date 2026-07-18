"""OCR 引擎的统一接口。

两类引擎：
- detects=False：只会"认字"（如 manga-ocr），需要 MLC 先框出文字位置再喂给它。
- detects=True ：自带"找字 + 认字"（如 PaddleOCR），整页丢进去直接出结果。
"""
from __future__ import annotations

from abc import ABC

from PIL import Image

from ..core.types import TextRegion


class OcrError(RuntimeError):
    """OCR 引擎不可用或识别失败。"""


class OcrEngine(ABC):
    name: str = ""
    detects: bool = False
    langs: frozenset = frozenset()

    def supports(self, lang: str) -> bool:
        return lang in self.langs

    def recognize(self, image: Image.Image, lang: str, vertical: bool = False) -> str:
        """识别一小块裁剪图里的文字（detects=False 的引擎实现这个）。"""
        raise NotImplementedError

    def ocr_page(self, image: Image.Image, lang: str) -> list[TextRegion]:
        """整页识别，返回带位置的文字区域（detects=True 的引擎实现这个）。"""
        raise NotImplementedError
