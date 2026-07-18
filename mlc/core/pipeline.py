"""流水线：检测 → OCR → 翻译 → 覆盖 → 渲染，并处理文件 / 文件夹 / PDF。"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from PIL import Image

from .. import fsutil, pageio
from ..config import AppConfig, LLMConfig
from ..fonts import FontError
from ..i18n import t
from ..langs import normalize_lang
from ..log import get_logger
from ..ocr import OcrError, resolve_engine
from ..translate import TranslateCancelled, TranslateError, Translator, create_translator
from .detect import DetectParams, detect_regions
from .inpaint import cover_regions
from .render import TextStyle, render_page
from .types import PageResult, TextRegion

log = get_logger(__name__)

# 进度回调：(阶段, 当前, 总数, 说明)
ProgressFn = Callable[[str, int, int, str], None]

# 判断文本里是否有"真正的文字"（排除纯数字、纯标点的区域，如页码）
_WORD_RE = re.compile(r"[^\W\d_]")

_MIN_OCR_SIDE = 12  # 小于该边长的区域不值得送 OCR


class MlcCancelled(Exception):
    """用户主动取消任务。"""


class BatchPartialFailure(RuntimeError):
    """批量任务部分文件失败（其余文件已成功输出）。

    outputs 是已生成的输出，failures 是 "相对路径: 原因" 列表。
    调用方（CLI/GUI）据此汇报失败并返回非零退出码，绝不把失败当成功。
    """

    def __init__(self, outputs: list[Path], failures: list[str]) -> None:
        super().__init__(
            f"有 {len(failures)} 个文件处理失败（成功 {len(outputs)} 个）:\n  "
            + "\n  ".join(failures)
        )
        self.outputs = outputs
        self.failures = failures


@dataclass(frozen=True)
class PipelineOptions:
    source_lang: str = "ja"
    target_lang: str = "zh"
    translator: str = "free"
    ocr: str = "auto"
    text_direction: str = "auto"   # auto | horizontal | vertical
    inpaint: str = "auto"          # auto | fill | inpaint
    out_format: str = "keep"       # keep | png | jpg
    pdf_dpi: int = 200
    font_path: str = ""
    save_json: bool = False
    detect: DetectParams = field(default_factory=DetectParams)
    style: TextStyle = field(default_factory=TextStyle)
    llm: LLMConfig = field(default_factory=LLMConfig)

    @classmethod
    def from_config(cls, cfg: AppConfig, **overrides) -> "PipelineOptions":
        base = dict(
            source_lang=cfg.source_lang,
            target_lang=cfg.target_lang,
            translator=cfg.translator,
            ocr=cfg.ocr,
            text_direction=cfg.text_direction,
            inpaint=cfg.inpaint,
            out_format=cfg.out_format,
            pdf_dpi=cfg.pdf_dpi,
            font_path=cfg.font_path,
            style=TextStyle(font_scale=cfg.font_scale),
            llm=cfg.llm,
        )
        base.update(overrides)
        return cls(**base)


class Pipeline:
    """一次翻译任务的执行器。翻译器 / OCR 引擎按需延迟创建。"""

    def __init__(
        self,
        options: PipelineOptions,
        translator: Optional[Translator] = None,
        ocr_engine=None,
        progress: Optional[ProgressFn] = None,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        source = normalize_lang(options.source_lang)
        target = normalize_lang(options.target_lang)
        self.opt = options
        self.source = source
        self.target = target
        self._translator = translator
        self._ocr = ocr_engine
        self._progress = progress or (lambda *_: None)
        self._cancel = cancel_check or (lambda: False)

    # ---- 懒加载：模型和网络连接只在真正用到时初始化 ----

    @property
    def translator(self) -> Translator:
        if self._translator is None:
            self._translator = create_translator(self.opt.translator, self.opt.llm)
        return self._translator

    @property
    def ocr(self):
        if self._ocr is None:
            self._ocr = resolve_engine(self.opt.ocr, self.source)
        return self._ocr

    def _check_cancel(self) -> None:
        if self._cancel():
            raise MlcCancelled("任务已取消")

    def _tick(self, stage: str, current: int, total: int, message: str = "") -> None:
        self._check_cancel()
        self._progress(stage, current, total, message)

    # ---- 单页处理 ----

    def process_image(self, img: Image.Image) -> tuple[Image.Image, PageResult]:
        """处理一页：返回 (翻译后的新图, 结果详情)。不修改传入的图。"""
        img = img.convert("RGB")
        self._tick("detect", 0, 1, t("p_detect"))
        regions = self._recognize(img)
        regions = [r for r in regions if r.text and _WORD_RE.search(r.text)]
        regions = self._apply_direction(regions)

        if regions:
            self._tick(
                "translate", 0, 1,
                t("p_translate", n=len(regions), name=self.opt.translator),
            )
            texts = [r.text for r in regions]
            translations = self._translate_cancellable(texts)
            regions = [
                r.with_(translation=tr) for r, tr in zip(regions, translations)
            ]
            self._tick("render", 0, 1, t("p_render"))
            covered = cover_regions(img, regions, mode=self.opt.inpaint)
            out = render_page(
                covered, regions, self.target, self.opt.style, self.opt.font_path
            )
        else:
            out = img.copy()

        result = PageResult(
            width=img.width,
            height=img.height,
            source_lang=self.source,
            target_lang=self.target,
            regions=tuple(regions),
        )
        return out, result

    def _translate_cancellable(self, texts: list[str]) -> list[str]:
        """把取消信号接进翻译器：网络请求 / 重试等待中也能即时停止。"""
        translator = self.translator
        translator.cancel_check = self._cancel
        try:
            return translator.translate(texts, self.source, self.target)
        except TranslateCancelled as e:
            raise MlcCancelled("任务已取消") from e

    def _recognize(self, img: Image.Image) -> list[TextRegion]:
        if self.ocr.detects:
            self._tick("ocr", 0, 1, t("p_ocr_full", engine=self.ocr.name))
            return self.ocr.ocr_page(img, self.source)
        found = detect_regions(img, self.source, self.opt.detect)
        found = [
            r for r in found
            if min(r.box.w, r.box.h) >= _MIN_OCR_SIDE
        ]
        regions = []
        total = len(found)
        for i, region in enumerate(found):
            self._tick("ocr", i, total, t("p_ocr_region", i=i + 1, n=total))
            crop_box = region.box.expand(3, img.width, img.height)
            crop = img.crop((crop_box.x, crop_box.y, crop_box.x2, crop_box.y2))
            text = self.ocr.recognize(crop, self.source, region.vertical)
            regions.append(region.with_(text=(text or "").strip()))
        return regions

    def _apply_direction(self, regions: list[TextRegion]) -> list[TextRegion]:
        """决定译文排版方向。

        auto 规则：目标是日语 → 竖排（但宽扁框例外，见下）；目标是中文 →
        跟随原文方向（竖排气泡保持竖排，符合中文漫画惯例）；英文/韩文 → 横排。
        """
        if self.opt.text_direction == "vertical":
            return [r.with_(render_vertical=True) for r in regions]
        if self.opt.text_direction == "horizontal":
            return [r.with_(render_vertical=False) for r in regions]
        if self.target == "ja":
            # 宽扁框里竖排会退化成"每列一个字"，读起来像倒着写的横排；
            # 框高不足时改横排（日漫里宽横条本来也用横排）
            return [
                r.with_(render_vertical=r.box.h >= r.box.w * 0.75)
                for r in regions
            ]
        if self.target == "zh":
            return [r.with_(render_vertical=r.vertical) for r in regions]
        return [r.with_(render_vertical=False) for r in regions]

    # ---- 文件 / 文件夹处理 ----

    @staticmethod
    def _same_file(a: Path, b: Path) -> bool:
        """两个路径是否指向同一文件（含大小写差异、符号链接、硬链接）。"""
        try:
            if a.exists() and a.samefile(b):
                return True
        except OSError:
            pass
        return fsutil.path_key(a) == fsutil.path_key(b)

    def process_file(self, in_path, out_path=None) -> list[Path]:
        """处理单个文件（图片或 PDF），返回生成的输出文件列表。"""
        in_path = Path(in_path)
        # 安全护栏：输出路径与输入相同会把原图覆盖掉，自动改名避让
        if out_path is not None and self._same_file(Path(out_path), in_path):
            out_path = self.default_output(in_path)
            log.warning(
                "输出路径与输入相同，已自动改名避免覆盖原图: %s", Path(out_path).name
            )
        if pageio.is_pdf(in_path):
            return [self._process_pdf(in_path, Path(out_path) if out_path else None)]
        img = pageio.load_image(in_path)
        out_img, result = self.process_image(img)
        dst = Path(out_path) if out_path else self.default_output(in_path)
        self._check_cancel()  # 渲染完成到写盘之间的最后一道闸门
        pageio.save_image(out_img, dst)
        if self.opt.save_json:
            self._save_sidecar(dst, [result])
        log.info("完成: %s -> %s（%d 处文本）", in_path.name, dst, len(result.regions))
        return [dst]

    def _process_pdf(self, in_path: Path, out_path: Optional[Path]) -> Path:
        total = pageio.pdf_page_count(in_path)
        dst = out_path or in_path.with_name(f"{in_path.stem}.{self.target}.pdf")
        results: list[PageResult] = []
        # 流式写出：每页处理完立即编码进 PDF，不在内存里囤整本的位图
        writer = pageio.PdfWriter(dst, self.opt.pdf_dpi)
        ok = False
        try:
            for i, img in pageio.iter_pdf_pages(in_path, self.opt.pdf_dpi):
                self._tick("page", i, total, t("p_page", name=in_path.name, i=i + 1, n=total))
                out_img, result = self.process_image(img)
                self._check_cancel()
                writer.add_page(out_img)
                results.append(result)
            self._check_cancel()
            ok = True
        finally:
            writer.close(commit=ok)  # 取消/异常时丢弃，不碰旧文件
        if self.opt.save_json:
            self._save_sidecar(dst, results)
        log.info("完成 PDF: %s -> %s（%d 页）", in_path.name, dst, total)
        return dst

    def process_folder(self, folder, out_dir=None, recursive: bool = True) -> list[Path]:
        """翻译整个文件夹，目录结构原样映射到输出目录。

        开工前先规划全部输出：任何输出都不会覆盖任何输入（含同名不同
        后缀经 --format 统一后的碰撞），输出之间也不会互相覆盖。
        全部处理完后若有失败，抛 BatchPartialFailure 让调用方如实汇报。
        """
        folder = Path(folder)
        out_root = Path(out_dir) if out_dir else folder.parent / (
            f"{folder.name}_MLC_{self.target}"
        )
        files = pageio.collect_inputs(folder, recursive)
        if out_dir is not None and fsutil.path_key(out_root) != fsutil.path_key(folder):
            # 输出目录在输入树内时，把旧输出子树从输入中剔掉，
            # 否则第二次运行会把上次的译图再翻一遍（book/out/out/… 无限加深）
            files = [f for f in files if not fsutil.is_within(f, out_root)]
        if not files:
            raise FileNotFoundError(f"文件夹里没有可处理的图片或 PDF：{folder}")
        planner = fsutil.OutputPlanner(files)
        outputs: list[Path] = []
        failures: list[str] = []
        total = len(files)
        for i, src in enumerate(files):
            self._tick("file", i, total, src.name)
            rel = src.relative_to(folder)
            if pageio.is_pdf(src):
                dst = out_root / rel.with_name(f"{src.stem}.{self.target}.pdf")
            else:
                dst = out_root / pageio.apply_format(rel, self.opt.out_format)
            dst = planner.claim(dst, self.target)
            try:
                outputs.extend(self.process_file(src, dst))
            except MlcCancelled:
                raise
            except (OcrError, TranslateError, FontError, MemoryError):
                raise  # 引擎/字体/内存级故障：继续下去每个文件都会失败，直接中止
            except pageio.ImageLoadError as e:  # 单个文件损坏：记录并继续
                log.error("处理失败 %s: %s", src, e)
                failures.append(f"{rel}: {e}")
            except OSError:
                raise  # 磁盘满、权限、路径过长等系统性 IO 错误：立即终止
            except Exception as e:  # 单页处理意外：记录并继续，不祸及整批
                log.error("处理失败 %s: %s", src, e)
                failures.append(f"{rel}: {e}")
        self._tick("file", total, total, t("p_done"))
        if failures:
            raise BatchPartialFailure(outputs, failures)
        return outputs

    def default_output(self, in_path: Path) -> Path:
        if pageio.is_pdf(in_path):
            return in_path.with_name(f"{in_path.stem}.{self.target}.pdf")
        suffix = {"png": ".png", "jpg": ".jpg"}.get(
            self.opt.out_format, in_path.suffix
        )
        return in_path.with_name(f"{in_path.stem}.{self.target}{suffix}")

    @staticmethod
    def _save_sidecar(dst: Path, results: list[PageResult]) -> None:
        data = [r.to_dict() for r in results]
        sidecar = dst.with_name(dst.stem + ".mlc.json")
        fsutil.write_text_atomic(
            sidecar,
            json.dumps(data if len(data) > 1 else data[0], ensure_ascii=False, indent=2),
        )
