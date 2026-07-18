"""页面读写：图片文件与 PDF 的加载、保存。

所有保存都是原子的（见 fsutil.atomic_replace）：写失败或进程中断
只会留下无害的临时文件，绝不会破坏已有的输出。
"""
from __future__ import annotations

import io
import os
import re
from pathlib import Path
from typing import Iterator

from PIL import Image

from . import fsutil
from .log import get_logger

log = get_logger(__name__)

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

# PDF 渲染精度的合法范围；超范围的值（含配置文件手改、命令行误填）一律钳制
MIN_PDF_DPI, MAX_PDF_DPI = 36, 600
# 单页渲染像素上限（约 115MB 的 RGB 位图）。恶意/异常 MediaBox 配上高 DPI
# 会在 OCR 降采样之前就分配出几 GB 的位图，这里先一步拦住。
_MAX_PDF_PIXELS = 40_000_000


class ImageLoadError(OSError):
    """输入图片无法读取或解码（单文件问题，批量任务可跳过继续）。"""


def is_pdf(path) -> bool:
    return Path(path).suffix.lower() == ".pdf"


def is_image(path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def load_image(path) -> Image.Image:
    try:
        img = Image.open(path)
        img.load()
        return img.convert("RGB")
    except Exception as e:
        raise ImageLoadError(f"无法读取图片 {path}: {e}") from e


def _image_format(path: Path) -> str:
    """按后缀确定 Pillow 保存格式；无后缀 / 未知后缀给出用户级错误。"""
    ext = path.suffix.lower()
    if not ext:
        raise OSError(
            f"输出文件没有后缀，无法确定图片格式: {path}（可加 .png / .jpg 等后缀）"
        )
    fmt = Image.registered_extensions().get(ext)
    if fmt is None:
        raise OSError(f"不支持的图片输出格式 {ext}: {path}")
    return fmt


def save_image(img: Image.Image, path, quality: int = 92) -> None:
    path = Path(path)
    fmt = _image_format(path)

    def _write(tmp: Path) -> None:
        with open(tmp, "wb") as f:
            if fmt == "JPEG":
                img.convert("RGB").save(f, format=fmt, quality=quality)
            else:
                img.save(f, format=fmt)
            f.flush()
            os.fsync(f.fileno())

    fsutil.atomic_replace(path, _write)


def apply_format(path: Path, out_format: str) -> Path:
    """按输出格式选项调整文件后缀（keep=保持原样）。"""
    if out_format == "png":
        return path.with_suffix(".png")
    if out_format == "jpg":
        return path.with_suffix(".jpg")
    return path


def clamp_dpi(dpi) -> int:
    """把 DPI 钳制到安全范围；完全非法的值退回默认 200。"""
    try:
        value = int(dpi)
    except (TypeError, ValueError):
        return 200
    return max(MIN_PDF_DPI, min(MAX_PDF_DPI, value))


def _fitz():
    try:
        import fitz  # PyMuPDF
        return fitz
    except ImportError as e:
        raise RuntimeError("处理 PDF 需要 PyMuPDF，请安装：pip install pymupdf") from e


def _page_matrix(fitz, page, dpi: int):
    """页面渲染矩阵：按 DPI 换算缩放，并对异常大页面自动降精度防 OOM。"""
    zoom = dpi / 72.0
    rect = page.rect
    pixels = max(1.0, rect.width * zoom) * max(1.0, rect.height * zoom)
    if pixels > _MAX_PDF_PIXELS:
        zoom *= (_MAX_PDF_PIXELS / pixels) ** 0.5
        log.warning(
            "PDF 页面按 %d DPI 渲染需要 %.0f 万像素，已自动降低渲染精度",
            dpi, pixels / 1e4,
        )
    return fitz.Matrix(zoom, zoom)


def pdf_page_count(path) -> int:
    fitz = _fitz()
    with fitz.open(str(path)) as doc:
        return doc.page_count


def iter_pdf_pages(path, dpi: int = 200) -> Iterator[tuple[int, Image.Image]]:
    """逐页把 PDF 渲染成图片。dpi 越高越清晰，OCR 更准但更慢。"""
    fitz = _fitz()
    dpi = clamp_dpi(dpi)
    with fitz.open(str(path)) as doc:
        for i, page in enumerate(doc):
            pix = page.get_pixmap(matrix=_page_matrix(fitz, page, dpi), alpha=False)
            img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            yield i, img


def load_pdf_page(path, page_index: int, dpi: int = 200) -> Image.Image:
    """只加载 PDF 的某一页（GUI 预览用，避免整本渲染）。"""
    fitz = _fitz()
    dpi = clamp_dpi(dpi)
    with fitz.open(str(path)) as doc:
        page = doc.load_page(page_index)
        pix = page.get_pixmap(matrix=_page_matrix(fitz, page, dpi), alpha=False)
        return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


class PdfWriter:
    """流式 PDF 写出器：逐页编码插入，内存里永远只有当前页。

    close(commit=True) 时才把整本 PDF 原子写到磁盘；
    commit=False（任务取消 / 失败）直接丢弃，不碰旧文件。
    """

    def __init__(self, out_path, dpi: int = 200, quality: int = 90) -> None:
        self._fitz = _fitz()
        self._path = Path(out_path)
        self._dpi = clamp_dpi(dpi)
        self._quality = quality
        self._doc = self._fitz.open()

    def add_page(self, img: Image.Image) -> None:
        if self._doc is None:
            raise RuntimeError("PdfWriter 已关闭")
        w_pt = img.width * 72.0 / self._dpi
        h_pt = img.height * 72.0 / self._dpi
        page = self._doc.new_page(width=w_pt, height=h_pt)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=self._quality)
        page.insert_image(self._fitz.Rect(0, 0, w_pt, h_pt), stream=buf.getvalue())

    def close(self, commit: bool = True) -> None:
        doc, self._doc = self._doc, None
        if doc is None:
            return
        try:
            if commit:
                def _write(tmp: Path) -> None:
                    doc.save(str(tmp), deflate=True)
                    fsutil.fsync_file(tmp)

                fsutil.atomic_replace(self._path, _write)
        finally:
            doc.close()


def save_pdf(images, out_path, dpi: int = 200, quality: int = 90) -> None:
    """把处理后的页面图片合成 PDF（PdfWriter 的整列表便捷封装）。"""
    writer = PdfWriter(out_path, dpi, quality)
    ok = False
    try:
        for img in images:
            writer.add_page(img)
        ok = True
    finally:
        writer.close(commit=ok)


def natural_key(path: Path):
    """自然排序：让 page2 排在 page10 前面（按数字大小而不是字典序）。"""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", path.name)
    ]


def collect_inputs(folder: Path, recursive: bool = True) -> list[Path]:
    """收集文件夹里所有可处理的图片和 PDF，按自然顺序排列。

    跳过本工具的临时写入残留（fsutil.TMP_MARK），
    异常中断留下的半成品不会在下次批量时被当成输入。
    """
    folder = Path(folder)
    it = folder.rglob("*") if recursive else folder.glob("*")
    files = [
        p for p in it
        if p.is_file() and (is_image(p) or is_pdf(p)) and fsutil.TMP_MARK not in p.name
    ]
    return sorted(files, key=lambda p: (str(p.parent).lower(), natural_key(p)))
