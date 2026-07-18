"""命令行入口：mlc translate / gui / doctor / langs。"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__, pageio
from .config import LLMConfig, load_config
from .fonts import FontError, find_font
from .langs import LANGS, normalize_lang
from .log import get_logger, set_verbose
from .ocr import INSTALL_HINTS, OCR_CHOICES, OcrError, engine_available
from .translate import TRANSLATOR_CHOICES, TranslateError, create_translator

log = get_logger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mlc",
        description="Manga Language Conversion (MLC) —— 漫画多语言翻译工具",
        epilog="示例：mlc translate ./漫画目录 -s ja -t zh",
    )
    parser.add_argument("-V", "--version", action="version", version=f"MLC {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_tr = sub.add_parser("translate", help="翻译图片 / PDF / 文件夹")
    p_tr.add_argument("inputs", nargs="+", help="输入文件或文件夹（可多个）")
    p_tr.add_argument("-s", "--source", default=None, help="源语言 (ja/zh/en/ko，默认取配置)")
    p_tr.add_argument("-t", "--target", default=None, help="目标语言 (ja/zh/en/ko，默认取配置)")
    p_tr.add_argument("-o", "--output", default=None, help="输出文件或目录")
    p_tr.add_argument(
        "--translator", default=None, choices=TRANSLATOR_CHOICES,
        help="翻译服务（默认 free：免费服务自动切换）",
    )
    p_tr.add_argument("--ocr", default=None, choices=OCR_CHOICES, help="OCR 引擎（默认 auto）")
    p_tr.add_argument(
        "--direction", default=None, choices=["auto", "horizontal", "vertical"],
        help="译文排版方向（auto：目标为日语时竖排）",
    )
    p_tr.add_argument(
        "--inpaint", default=None, choices=["auto", "fill", "inpaint"],
        help="覆盖原文方式（auto：气泡纯色填充，复杂背景修复）",
    )
    p_tr.add_argument(
        "--format", default=None, choices=["keep", "png", "jpg"], help="输出图片格式",
    )
    p_tr.add_argument("--pdf-dpi", type=int, default=None, help="PDF 渲染精度（默认 200）")
    p_tr.add_argument("--font", default=None, help="指定译文字体文件路径")
    p_tr.add_argument("--no-recursive", action="store_true", help="不递归处理子文件夹")
    p_tr.add_argument("--save-json", action="store_true", help="同时导出识别/翻译结果 JSON")
    p_tr.add_argument("--llm-base-url", default=None, help="LLM 接口地址（OpenAI 兼容或 Anthropic）")
    p_tr.add_argument("--llm-model", default=None, help="LLM 模型名")
    p_tr.add_argument("--llm-api-key-env", default=None, help="存放 LLM 密钥的环境变量名")
    p_tr.add_argument(
        "--llm-style", default=None, choices=["auto", "openai", "anthropic"],
        help="LLM 接口风格（默认 auto 自动判断）",
    )
    p_tr.add_argument("-v", "--verbose", action="store_true", help="输出调试日志")

    sub.add_parser("gui", help="启动图形界面")
    sub.add_parser("doctor", help="检查运行环境（依赖 / OCR 引擎 / 翻译服务 / 字体）")
    sub.add_parser("langs", help="列出支持的语言")

    p_install = sub.add_parser("install", help="自动安装 OCR 引擎")
    p_install.add_argument(
        "engine", choices=["mangaocr", "paddle"],
        help="mangaocr=日语漫画专用（约2GB）；paddle=中/英/韩/日通用（约700MB）",
    )
    return parser


def main(argv=None) -> int:
    # Windows 控制台默认 GBK，打印日/韩文会崩溃；统一切到 UTF-8
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        return cmd_gui()  # 双击/裸运行时直接进图形界面
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "translate":
        return cmd_translate(args)
    if args.command == "gui":
        return cmd_gui()
    if args.command == "doctor":
        return cmd_doctor()
    if args.command == "langs":
        return cmd_langs()
    if args.command == "install":
        return cmd_install(args)
    parser.print_help()
    return 0


# ---- translate ----

def cmd_translate(args) -> int:
    from .core.pipeline import BatchPartialFailure, MlcCancelled, Pipeline, PipelineOptions

    if args.verbose:
        set_verbose(True)
    if args.pdf_dpi is not None and not (
        pageio.MIN_PDF_DPI <= args.pdf_dpi <= pageio.MAX_PDF_DPI
    ):
        print(
            f"参数错误: --pdf-dpi 需在 {pageio.MIN_PDF_DPI}–{pageio.MAX_PDF_DPI} 之间"
            f"（收到 {args.pdf_dpi}）",
            file=sys.stderr,
        )
        return 2
    cfg = load_config()
    llm = cfg.llm
    if any([args.llm_base_url, args.llm_model, args.llm_api_key_env, args.llm_style]):
        llm = LLMConfig(
            api_style=args.llm_style or llm.api_style,
            base_url=args.llm_base_url or llm.base_url,
            model=args.llm_model or llm.model,
            api_key_env=args.llm_api_key_env or llm.api_key_env,
            api_key=llm.api_key,
            temperature=llm.temperature,
        )
    try:
        options = PipelineOptions.from_config(
            cfg,
            source_lang=normalize_lang(args.source or cfg.source_lang),
            target_lang=normalize_lang(args.target or cfg.target_lang),
            translator=args.translator or cfg.translator,
            ocr=args.ocr or cfg.ocr,
            text_direction=args.direction or cfg.text_direction,
            inpaint=args.inpaint or cfg.inpaint,
            out_format=args.format or cfg.out_format,
            pdf_dpi=args.pdf_dpi or cfg.pdf_dpi,
            font_path=args.font or cfg.font_path,
            save_json=bool(args.save_json),
            llm=llm,
        )
    except ValueError as e:
        print(f"参数错误: {e}", file=sys.stderr)
        return 2

    state = {"stage": "", "t0": time.time()}

    def progress(stage: str, current: int, total: int, message: str) -> None:
        if stage in ("file", "page"):
            print(f"[{current + 1 if current < total else total}/{total}] {message}", flush=True)
        elif message and stage != state["stage"]:
            print(f"  · {message}", flush=True)
        state["stage"] = stage

    pipeline = Pipeline(options, progress=progress)
    inputs = [Path(p) for p in args.inputs]
    for p in inputs:
        if not p.exists():
            print(f"输入不存在: {p}", file=sys.stderr)
            return 2

    outputs: list[Path] = []
    failures: list[str] = []
    # 多个文件输入时预先登记"保护名单"：输出绝不覆盖任何输入，也互不覆盖
    from . import fsutil

    planner = fsutil.OutputPlanner([p for p in inputs if p.is_file()])
    try:
        for src in inputs:
            if src.is_dir():
                out_dir = Path(args.output) if args.output else None
                try:
                    outputs.extend(
                        pipeline.process_folder(src, out_dir, recursive=not args.no_recursive)
                    )
                except BatchPartialFailure as e:  # 记下失败，继续处理其余输入
                    outputs.extend(e.outputs)
                    failures.extend(e.failures)
            else:
                if args.output:
                    out = Path(args.output)
                    # 已存在的目录、多个输入、或"无后缀且不是现有文件"都按目录处理
                    as_dir = (
                        out.is_dir()
                        or len(inputs) > 1
                        or (not out.suffix and not out.is_file())
                    )
                    out_path = (out / src.name) if as_dir else out
                else:
                    out_path = pipeline.default_output(src)
                out_path = planner.claim(out_path, pipeline.target)
                outputs.extend(pipeline.process_file(src, out_path))
    except MlcCancelled:
        print("已取消")
        return 130
    except (OcrError, TranslateError, FontError, OSError, RuntimeError) as e:
        print(f"\n错误: {e}", file=sys.stderr)
        return 1

    elapsed = time.time() - state["t0"]
    if failures:
        print(f"\n{len(failures)} 个文件处理失败:", file=sys.stderr)
        for line in failures:
            print(f"  {line}", file=sys.stderr)
    print(f"\n完成，共输出 {len(outputs)} 个文件，用时 {elapsed:.1f} 秒")
    for out in outputs[:20]:
        print(f"  {out}")
    if len(outputs) > 20:
        print(f"  ... 等 {len(outputs)} 个文件")
    return 1 if failures else 0


# ---- gui ----

def cmd_gui() -> int:
    try:
        from .gui.app import run
    except ImportError as e:
        print(f"无法启动图形界面: {e}", file=sys.stderr)
        return 1
    run()
    return 0


# ---- doctor ----

def _ok(flag: bool) -> str:
    return "[OK]  " if flag else "[缺失]"


def cmd_doctor() -> int:
    print(f"MLC {__version__} 环境自检\n")

    print("== 基础依赖 ==")
    for mod, hint in [
        ("PIL", "pip install pillow"),
        ("numpy", "pip install numpy"),
        ("cv2", "pip install opencv-python-headless（可选，提升检测/修复质量）"),
        ("fitz", "pip install pymupdf（PDF 支持）"),
        ("requests", "pip install requests"),
        ("tkinter", "GUI 需要（python.org 安装包自带）"),
    ]:
        try:
            __import__(mod)
            print(f"  {_ok(True)} {mod}")
        except ImportError:
            print(f"  {_ok(False)} {mod}  ->  {hint}")

    print("\n== OCR 引擎 ==")
    for engine in ("mangaocr", "paddle", "tesseract"):
        available = engine_available(engine)
        line = f"  {_ok(available)} {engine}"
        if not available:
            line += f"  ->  {INSTALL_HINTS[engine]}"
        print(line)

    print("\n== 翻译服务（联网实测）==")
    for name in ("bing", "google", "mymemory"):
        try:
            translator = create_translator(name)
            result = translator.translate(["hello"], "en", "zh")
            print(f"  {_ok(True)} {name}: hello -> {result[0]}")
        except TranslateError as e:
            print(f"  {_ok(False)} {name}: {e}")

    print("\n== 目标语言字体 ==")
    for lang, label in LANGS.items():
        try:
            font = find_font(lang)
            print(f"  {_ok(True)} {label}: {font.name}")
        except FontError:
            print(f"  {_ok(False)} {label}: 未找到，可在设置中指定字体文件")

    from .config import CONFIG_PATH
    print(f"\n配置文件: {CONFIG_PATH}（{'已存在' if CONFIG_PATH.exists() else '首次运行后生成'}）")
    return 0


# ---- install ----

def cmd_install(args) -> int:
    from .installer import InstallError, install_engine

    try:
        install_engine(args.engine, print)
    except InstallError as e:
        print(f"\n错误: {e}", file=sys.stderr)
        return 1
    return 0


# ---- langs ----

def cmd_langs() -> int:
    print("支持的语言（-s / -t 参数）:")
    for code, label in LANGS.items():
        print(f"  {code}  {label}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
