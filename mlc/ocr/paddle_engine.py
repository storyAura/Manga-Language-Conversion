"""PaddleOCR：中 / 英 / 韩 / 日 通用引擎，自带文字检测（detects=True）。

- 兼容 2.x / 3.x 两代 API 和返回结构
- 管线全局缓存：同一（语言, 档位）只初始化一次，切换语言/窗口不会反复加载
- 静默初始化：吞掉 PaddleX 的 "Creating model / Model files already exist" 刷屏
- profile="server" 时用 PP-OCRv5 server 高精度模型（更准、更慢），失败自动回退
"""
from __future__ import annotations

import contextlib
import logging
import os
import sys
import threading

import numpy as np
from PIL import Image

from ..core.detect import merge_text_lines, otsu_threshold
from ..core.types import Box, TextRegion
from ..langs import PADDLE_CODES
from ..log import get_logger
from .base import OcrEngine, OcrError

log = get_logger(__name__)

# 进程级管线缓存：key = (语言代码, 档位)。多个引擎实例共享，避免重复初始化。
_PIPELINES: dict[tuple[str, str], object] = {}
# 初始化锁（single-flight）：GUI 预热线程与正式任务可能同时首次使用同一
# 语言的管线，无锁的 check-then-act 会把大模型加载两遍（内存翻倍），
# 还会让两个 _silence_output 的 fd 重定向交错、可能把 stdout 永久吞掉。
# 持锁构建也顺带把 fd 静音串行化了。
_PIPELINES_LOCK = threading.Lock()
# 推理锁：Paddle 的推理对象不保证线程安全，预热与正式任务并发时串行执行。
_INFER_LOCK = threading.Lock()

# 超过该像素数先降采样再识别（长条漫画动辄上千万像素，全分辨率推理极慢，
# 而漫画文字够大，降采样几乎不影响识别率）。坐标随后按比例放回原图。
_MAX_OCR_PIXELS = 3_500_000


class PaddleEngine(OcrEngine):
    name = "paddle"
    detects = True
    langs = frozenset({"ja", "zh", "en", "ko"})

    def __init__(self, profile: str = "mobile") -> None:
        self.profile = profile  # mobile=默认 | server=高精度

    def _get(self, lang: str):
        code = PADDLE_CODES[lang]
        key = (code, self.profile)
        inst = _PIPELINES.get(key)
        if inst is not None:
            return inst
        with _PIPELINES_LOCK:
            inst = _PIPELINES.get(key)  # double-check：等锁期间别的线程可能已建好
            if inst is not None:
                return inst
            try:
                from paddleocr import PaddleOCR
            except ImportError as e:
                raise OcrError(
                    "未安装 PaddleOCR。安装：python -m mlc install paddle"
                ) from e
            log.info(
                "正在加载 PaddleOCR（语言 %s%s，首次运行会下载模型）...",
                code, "，高精度档" if self.profile == "server" else "",
            )
            inst, fell_back = _build_pipeline(PaddleOCR, code, self.profile)
            _PIPELINES[key] = inst
            if fell_back:
                # server 档回退到了默认模型：同时登记 mobile key，
                # 之后切回默认档直接复用，不再重复加载一份相同模型
                _PIPELINES.setdefault((code, "mobile"), inst)
            return inst

    def ocr_page(self, image, lang):
        inst = self._get(lang)
        work = image.convert("RGB")
        factor = 1.0
        if work.width * work.height > _MAX_OCR_PIXELS:
            factor = (_MAX_OCR_PIXELS / (work.width * work.height)) ** 0.5
            work = work.resize(
                (max(1, int(work.width * factor)), max(1, int(work.height * factor))),
                Image.BILINEAR,
            )
            log.debug("OCR 降采样 %.0f%%（%dx%d）", factor * 100, work.width, work.height)
        arr = np.array(work)[:, :, ::-1]  # PaddleOCR 期望 BGR
        try:
            with _INFER_LOCK:
                if hasattr(inst, "predict"):  # 3.x 推荐入口
                    raw = inst.predict(arr)
                else:
                    try:
                        raw = inst.ocr(arr, cls=True)
                    except TypeError:
                        raw = inst.ocr(arr)
        except Exception as e:
            raise OcrError(f"PaddleOCR 识别失败：{e}") from e
        regions = parse_paddle_result(raw)
        # 行合并在工作尺度完成：几何阈值随框尺寸等比缩放、判定等价，
        # 而轮廓阻隔掩码只需对降采样图构建——避免在原图分辨率上生成
        # 两张整页布尔掩码（长条漫画上是白白多出几十 MB 的峰值）。
        regions = merge_text_lines(regions, ink=_stroke_masks(work))
        if factor < 1.0:
            regions = rescale_regions(regions, 1.0 / factor, image.width, image.height)
        return regions


def _stroke_masks(image) -> tuple[np.ndarray, np.ndarray]:
    """整页深/亮两种极性的笔画掩码，供行合并检查气泡轮廓阻隔。

    不做全页极性猜测（混合明暗的页面会猜错），两种都给，
    由 merge_text_lines 的"细线贯穿"判据自动忽略不适用的那张。
    """
    gray = np.asarray(image.convert("L"))
    t = otsu_threshold(gray)
    return (gray < min(t, 160), gray > max(t, 96))


def _build_pipeline(PaddleOCR, code: str, profile: str) -> tuple[object, bool]:
    """按参数组从新到旧依次尝试初始化，全部失败才报错。

    返回 (管线实例, 是否从 server 档回退到了默认模型)。

    - enable_mkldnn=False：绕开 paddlepaddle 3.x Windows CPU 的
      PIR/oneDNN 崩溃（ConvertPirAttribute2RuntimeAttribute）
    - use_doc_* / use_textline_orientation=False：漫画页不需要文档矫正，
      少加载 3 个模型（UVDoc / doc_ori / textline_ori），更快更安静
    """
    base = {
        "lang": code,
        "enable_mkldnn": False,
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": False,
    }
    attempts: list[dict] = []
    if profile == "server":
        attempts.append({
            **base,
            "text_detection_model_name": "PP-OCRv5_server_det",
            "text_recognition_model_name": "PP-OCRv5_server_rec",
        })
    attempts.append(base)
    attempts.append({"lang": code, "enable_mkldnn": False})
    attempts.append({"lang": code})

    last: Exception | None = None
    for i, kwargs in enumerate(attempts):
        try:
            inst = _quiet_init(PaddleOCR, kwargs)
            fell_back = i > 0 and profile == "server"
            if fell_back:
                log.warning("高精度模型不可用，已回退到默认 PaddleOCR 模型")
            return inst, fell_back
        except Exception as e:
            last = e
    raise OcrError(f"PaddleOCR 初始化失败：{last}") from last


def _quiet_init(PaddleOCR, kwargs: dict):
    """初始化时压掉 PaddleX 的模型加载刷屏和子进程探测噪音。"""
    for name in ("paddle", "paddlex", "paddleocr", "ppocr"):
        logging.getLogger(name).setLevel(logging.ERROR)
    with _silence_output():
        return PaddleOCR(**kwargs)


@contextlib.contextmanager
def _silence_output():
    """把操作系统级 stdout/stderr 临时重定向到空设备。

    Paddle 初始化会开子进程探测 CUDA 工具链（Windows 下执行 `where nvcc`，
    CPU 机器上 where 每次都向控制台喊"信息: 用提供的模式无法找到文件。"）。
    子进程继承的是真实控制台句柄，Python 层的 redirect_stdout 拦不住，
    必须替换文件描述符本身。没有控制台（pythonw）时跳过静音。
    """
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except (OSError, ValueError, AttributeError):
        pass
    try:
        saved_out, saved_err = os.dup(1), os.dup(2)
        devnull = os.open(os.devnull, os.O_WRONLY)
    except OSError:
        yield
        return
    try:
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        yield
    finally:
        os.dup2(saved_out, 1)
        os.dup2(saved_err, 2)
        for fd in (devnull, saved_out, saved_err):
            os.close(fd)


def rescale_regions(
    regions: list[TextRegion], inv: float, width: int, height: int
) -> list[TextRegion]:
    """把降采样图上的坐标放大回原图尺度，并裁剪到图像边界。"""
    return [
        r.with_(box=r.box.scale(inv).expand(0, width, height)) for r in regions
    ]


def parse_paddle_result(raw) -> list[TextRegion]:
    """把 PaddleOCR 各版本的返回结构统一转成 TextRegion 列表。"""
    regions: list[TextRegion] = []
    for page in raw or []:
        if page is None:
            continue
        if isinstance(page, dict) or hasattr(page, "get"):
            regions.extend(_parse_v3_page(page))
        elif isinstance(page, (list, tuple)):
            if _is_line(page):
                _append_line(regions, page)
            else:
                for item in page:
                    _append_line(regions, item)
    return regions


def _parse_v3_page(page) -> list[TextRegion]:
    """3.x：字典式结果。坐标优先取 rec_polys（四点），退回 rec_boxes / dt_polys。"""
    texts = page.get("rec_texts") or []
    scores = page.get("rec_scores")
    if scores is None or len(scores) != len(texts):
        scores = [1.0] * len(texts)
    polys = None
    for key in ("rec_polys", "rec_boxes", "dt_polys"):
        cand = page.get(key)
        if cand is not None and len(cand) == len(texts):
            polys = cand
            break
    if polys is None:
        return []
    out = []
    for text, score, poly in zip(texts, scores, polys):
        box = _poly_to_box(poly)
        text = str(text).strip()
        if box and text:
            out.append(
                TextRegion(
                    box=box, text=text, confidence=float(score),
                    vertical=box.h > box.w * 1.35,
                )
            )
    return out


def _poly_to_box(poly) -> Box | None:
    """四点坐标或 [x1,y1,x2,y2] 都转成 Box。"""
    try:
        pts = list(poly)
        if len(pts) == 4 and not hasattr(pts[0], "__len__"):
            x1, y1, x2, y2 = (float(v) for v in pts)
        else:
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    except (TypeError, ValueError, IndexError):
        return None
    if x2 <= x1 or y2 <= y1:
        return None
    return Box(int(x1), int(y1), max(1, int(x2 - x1)), max(1, int(y2 - y1)))


def _is_line(item) -> bool:
    """判断 item 是否是 2.x 的一条识别结果（[四点坐标, (文本, 置信度)]）。"""
    return (
        isinstance(item, (list, tuple))
        and len(item) == 2
        and isinstance(item[1], (list, tuple))
        and len(item[1]) >= 1
        and isinstance(item[1][0], str)
    )


def _append_line(regions: list[TextRegion], item) -> None:
    if not _is_line(item):
        return
    pts, payload = item
    box = _poly_to_box(pts)
    text = str(payload[0]).strip()
    conf = float(payload[1]) if len(payload) > 1 else 1.0
    if box and text:
        regions.append(
            TextRegion(box=box, text=text, confidence=conf,
                       vertical=box.h > box.w * 1.35)
        )
