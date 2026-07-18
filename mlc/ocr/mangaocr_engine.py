"""manga-ocr：专为日语漫画训练的识别模型，竖排 / 拟声词效果最好。

它只负责"认字"（detects=False），文字位置由 MLC 的检测模块提供。
首次运行会从 HuggingFace 下载约 450MB 模型；下载失败时自动
切换到国内镜像 hf-mirror.com 重试。
"""
from __future__ import annotations

import os
import threading

from ..log import get_logger
from .base import OcrEngine, OcrError

log = get_logger(__name__)


class MangaOcrEngine(OcrEngine):
    name = "mangaocr"
    detects = False
    langs = frozenset({"ja"})

    def __init__(self) -> None:
        self._model = None
        # 加载与推理都持锁：预热线程与正式任务并发时，模型只加载一份
        # （PyTorch 模型加载两遍 = 瞬时内存翻倍），推理对象也不被并发调用
        self._lock = threading.Lock()

    def _ensure(self) -> None:
        if self._model is not None:
            return
        try:
            from manga_ocr import MangaOcr
        except ImportError as e:
            raise OcrError(
                "未安装 manga-ocr。安装：pip install manga-ocr（依赖 PyTorch，体积较大）"
            ) from e
        try:
            log.info("正在加载 manga-ocr 模型（首次运行需下载约 450MB）...")
            self._model = MangaOcr()
        except Exception as e:  # 模型下载/加载失败
            if "HF_ENDPOINT" not in os.environ:
                log.warning("模型下载失败，尝试国内镜像 hf-mirror.com ...")
                os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"
                try:
                    self._model = MangaOcr()
                    return
                except Exception as e2:
                    raise OcrError(
                        f"manga-ocr 模型下载失败：{e2}\n"
                        "可先设置环境变量 HF_ENDPOINT=https://hf-mirror.com 再重新运行"
                    ) from e2
            raise OcrError(f"manga-ocr 初始化失败：{e}") from e

    def recognize(self, image, lang, vertical=False):
        with self._lock:
            self._ensure()
            return (self._model(image.convert("RGB")) or "").strip()
