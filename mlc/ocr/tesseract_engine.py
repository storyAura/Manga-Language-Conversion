"""Tesseract：老牌开源 OCR，作为兜底选项（需单独安装系统程序 + 语言包）。"""
from __future__ import annotations

import shutil
from pathlib import Path

from ..langs import TESSERACT_CODES
from ..log import get_logger
from .base import OcrEngine, OcrError

log = get_logger(__name__)

_WIN_DEFAULT = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")


class TesseractEngine(OcrEngine):
    name = "tesseract"
    detects = False
    langs = frozenset({"ja", "zh", "en", "ko"})

    def __init__(self) -> None:
        self._pt = None

    def _ensure(self):
        if self._pt is not None:
            return
        try:
            import pytesseract
        except ImportError as e:
            raise OcrError(
                "未安装 pytesseract。安装：pip install pytesseract，"
                "并安装 Tesseract-OCR 程序（含所需语言包）"
            ) from e
        if shutil.which("tesseract") is None:
            if _WIN_DEFAULT.is_file():
                pytesseract.pytesseract.tesseract_cmd = str(_WIN_DEFAULT)
            else:
                raise OcrError(
                    "找不到 tesseract 程序。请安装 Tesseract-OCR 并把它加入 PATH，"
                    "下载：https://github.com/UB-Mannheim/tesseract/wiki"
                )
        self._pt = pytesseract

    def recognize(self, image, lang, vertical=False):
        self._ensure()
        if lang == "ja" and vertical:
            code, psm = "jpn_vert", 5  # psm 5: 假定竖排文本块
        else:
            code, psm = TESSERACT_CODES[lang], 6  # psm 6: 假定单个文本块
        try:
            text = self._pt.image_to_string(image, lang=code, config=f"--psm {psm}")
        except Exception as e:
            raise OcrError(
                f"Tesseract 识别失败：{e}（请确认已安装语言包 {code}）"
            ) from e
        # 英/韩靠空格分词要保留空格；中/日把 OCR 塞进来的空格去掉
        if lang in ("en", "ko"):
            return " ".join(text.split())
        return "".join(text.split())
