"""OCR 引擎注册表：按名字创建引擎，auto 模式按语言挑最合适且已安装的。"""
from __future__ import annotations

import importlib.util

from ..log import get_logger
from .base import OcrEngine, OcrError

log = get_logger(__name__)

# auto 模式下各语言的引擎优先级
ENGINE_PRIORITY: dict[str, tuple[str, ...]] = {
    "ja": ("mangaocr", "paddle", "tesseract"),
    "zh": ("paddle", "tesseract"),
    "en": ("paddle", "tesseract"),
    "ko": ("paddle", "tesseract"),
}

INSTALL_HINTS = {
    "mangaocr": "pip install manga-ocr              （日语漫画专用，效果最佳）",
    "paddle": "pip install paddlepaddle paddleocr  （中/英/韩/日通用）",
    "paddle-server": "pip install paddlepaddle paddleocr  （高精度档，模型更大更慢）",
    "tesseract": "pip install pytesseract 并安装 Tesseract-OCR 程序",
}

OCR_CHOICES = ["auto", "mangaocr", "paddle", "paddle-server", "tesseract"]

# 可以由 MLC 自动 pip 安装的引擎（tesseract 需要装系统程序，无法全自动）
AUTO_INSTALLABLE = ("mangaocr", "paddle")
# 引擎名 -> 自动安装时实际要装的目标（paddle-server 与 paddle 是同一套包）
INSTALL_TARGET = {"mangaocr": "mangaocr", "paddle": "paddle", "paddle-server": "paddle"}


class OcrEngineMissing(OcrError):
    """需要的 OCR 引擎未安装。candidates 是可自动安装的引擎名（按优先级）。"""

    def __init__(self, message: str, lang: str, candidates: list[str]):
        super().__init__(message)
        self.lang = lang
        self.candidates = candidates


def engine_available(name: str) -> bool:
    """只查"装没装"，不真正加载（加载模型很慢，留到用时再做）。"""
    if name == "mangaocr":
        return importlib.util.find_spec("manga_ocr") is not None
    if name in ("paddle", "paddle-server"):
        return importlib.util.find_spec("paddleocr") is not None
    if name == "tesseract":
        return importlib.util.find_spec("pytesseract") is not None
    return False


def create_engine(name: str) -> OcrEngine:
    if name == "mangaocr":
        from .mangaocr_engine import MangaOcrEngine
        return MangaOcrEngine()
    if name == "paddle":
        from .paddle_engine import PaddleEngine
        return PaddleEngine()
    if name == "paddle-server":
        from .paddle_engine import PaddleEngine
        return PaddleEngine(profile="server")
    if name == "tesseract":
        from .tesseract_engine import TesseractEngine
        return TesseractEngine()
    raise OcrError(
        f"未知 OCR 引擎: {name!r}（可选 {' / '.join(OCR_CHOICES)}）"
    )


def resolve_engine_name(name: str, source_lang: str) -> str:
    """把用户选择（可能是 auto）解析成实际引擎名，不创建实例、不加载模型。

    GUI 用它做引擎缓存 key：auto/ja 与 mangaocr/ja 解析后是同一个名字，
    不会把同一个模型加载两份。没有可用引擎时原样返回，让 resolve_engine
    在真正创建时给出完整报错。
    """
    if name and name != "auto":
        return name
    for cand in ENGINE_PRIORITY.get(source_lang, ()):
        if engine_available(cand):
            return cand
    return name or "auto"


def resolve_engine(name: str, source_lang: str) -> OcrEngine:
    """把用户选择（可能是 auto）解析成一个具体引擎实例。"""
    if name and name != "auto":
        if name in INSTALL_HINTS and not engine_available(name):
            target = INSTALL_TARGET.get(name)
            candidates = [target] if target else []
            raise OcrEngineMissing(
                f"OCR 引擎 {name} 尚未安装。\n  {INSTALL_HINTS[name]}"
                + _auto_hint(candidates),
                source_lang,
                candidates,
            )
        engine = create_engine(name)
        if not engine.supports(source_lang):
            raise OcrError(f"OCR 引擎 {name} 不支持源语言 {source_lang}")
        return engine
    missing = []
    for cand in ENGINE_PRIORITY.get(source_lang, ()):
        if engine_available(cand):
            log.debug("auto 选择 OCR 引擎: %s", cand)
            return create_engine(cand)
        missing.append(cand)
    candidates = [m for m in missing if m in AUTO_INSTALLABLE]
    hints = "\n  ".join(INSTALL_HINTS[m] for m in missing)
    raise OcrEngineMissing(
        f"没有可用的 OCR 引擎（源语言 {source_lang}）。请安装其中之一：\n  {hints}"
        + _auto_hint(candidates),
        source_lang,
        candidates,
    )


def _auto_hint(candidates: list[str]) -> str:
    if not candidates:
        return ""
    return f"\n  也可以自动安装：python -m mlc install {candidates[0]}"
