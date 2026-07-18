"""应用配置：读写 ~/.mlc/config.json，GUI 和 CLI 共用。

加载做逐字段校验：某个字段类型不对只回退那一个字段的默认值，
不会因为一处手改失误丢掉整份配置，更不会让程序启动崩溃。
保存是原子的（写临时文件后 os.replace），两个实例同时保存或
中途断电都不会留下半截 JSON。
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from . import fsutil
from .log import get_logger

log = get_logger(__name__)


def _documents_dir() -> Path:
    """用户的"文档"文件夹（Windows 尊重系统重定向，如 OneDrive）。"""
    if sys.platform == "win32":
        try:
            import ctypes.wintypes

            buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 → "我的文档"
            ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)
            if buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


# 配置保存在用户文档文件夹（用户可见、易备份）；旧版位置保留做一次性迁移
CONFIG_DIR = _documents_dir() / "MLC"
CONFIG_PATH = CONFIG_DIR / "config.json"
LEGACY_CONFIG_PATH = Path.home() / ".mlc" / "config.json"


@dataclass(frozen=True)
class LLMConfig:
    """LLM 辅助翻译的连接配置。密钥优先从环境变量读取，避免明文落盘。"""

    api_style: str = "auto"      # auto | openai | anthropic
    base_url: str = ""           # OpenAI 兼容地址，如 https://api.deepseek.com/v1
    model: str = ""
    api_key_env: str = "MLC_LLM_API_KEY"  # 存放密钥的环境变量名（推荐方式）
    api_key: str = ""            # 直接保存在本机配置里（仅自用机器）
    temperature: float = 0.3
    mode: str = "manga"          # 内容类型：manga | illustration | game | document


@dataclass(frozen=True)
class AppConfig:
    ui_lang: str = "zh"          # 界面语言 zh | en | ja
    source_lang: str = "ja"
    target_lang: str = "zh"
    translator: str = "free"     # free | google | bing | mymemory | llm | echo
    ocr: str = "auto"            # auto | mangaocr | paddle | tesseract
    text_direction: str = "auto"  # auto(按目标语言) | horizontal | vertical
    inpaint: str = "auto"        # auto | fill | inpaint
    out_format: str = "keep"     # keep | png | jpg
    pdf_dpi: int = 200
    font_path: str = ""
    font_scale: float = 1.0      # 译文字号整体缩放（0.5–2.0；1.0 = 自动最大）
    llm: LLMConfig = field(default_factory=LLMConfig)


def _coerced(value, default):
    """字段级校验：类型对得上就用，对不上回退默认值。

    bool 是 int 的子类，必须先单独判掉，否则 true/false 会混进整数字段。
    """
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, int):
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return default
    if isinstance(default, float):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        return default
    if isinstance(default, str):
        return value if isinstance(value, str) else default
    return value if isinstance(value, type(default)) else default


def _config_from_dict(raw: dict) -> AppConfig:
    llm_raw = raw.get("llm")
    if not isinstance(llm_raw, dict):  # "llm": "xxx" 之类的结构错误直接整体回退
        llm_raw = {}
    llm_defaults = LLMConfig()
    llm = LLMConfig(**{
        k: _coerced(v, getattr(llm_defaults, k))
        for k, v in llm_raw.items()
        if k in LLMConfig.__dataclass_fields__
    })
    defaults = AppConfig()
    fields = {
        k: _coerced(raw[k], getattr(defaults, k))
        for k in AppConfig.__dataclass_fields__
        if k != "llm" and k in raw
    }
    cfg = AppConfig(llm=llm, **fields)
    if not (36 <= cfg.pdf_dpi <= 600):  # 超范围 DPI 是 OOM/除零的源头，钳回默认
        log.warning("配置 pdf_dpi=%s 超出合法范围，已回退为 %d", cfg.pdf_dpi, defaults.pdf_dpi)
        cfg = replace(cfg, pdf_dpi=defaults.pdf_dpi)
    if not (0.5 <= cfg.font_scale <= 2.0):
        cfg = replace(cfg, font_scale=defaults.font_scale)
    return cfg


def _read_config_file(path: Path) -> AppConfig | None:
    """读一个配置文件；不存在返回 None，损坏返回默认配置。"""
    try:
        raw = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as e:
        log.warning("配置文件无法读取，已使用默认配置: %s", e)
        return AppConfig()
    if not isinstance(raw, dict):
        return AppConfig()
    try:
        return _config_from_dict(raw)
    except Exception as e:  # 任何结构异常都不允许拖垮启动
        log.warning("配置文件结构异常，已使用默认配置: %s", e)
        return AppConfig()


def load_config() -> AppConfig:
    """读配置；新位置没有时自动从旧版 ~/.mlc 迁移一次，都没有用默认值。"""
    cfg = _read_config_file(CONFIG_PATH)
    if cfg is not None:
        return cfg
    legacy = _read_config_file(LEGACY_CONFIG_PATH)
    if legacy is not None:  # 老用户升级：把旧配置搬到文档文件夹的新家
        try:
            save_config(legacy)
            log.info("配置已从 %s 迁移到 %s", LEGACY_CONFIG_PATH, CONFIG_PATH)
        except OSError as e:
            log.warning("配置迁移失败（本次使用旧配置继续）: %s", e)
        return legacy
    return AppConfig()


def save_config(cfg: AppConfig) -> None:
    fsutil.write_text_atomic(
        CONFIG_PATH, json.dumps(asdict(cfg), ensure_ascii=False, indent=2)
    )


def app_root() -> Path:
    """软件所在目录（源码目录布局时），否则退回当前工作目录。"""
    root = Path(__file__).resolve().parents[1]
    if (root / "mlc").is_dir() and os.access(str(root), os.W_OK):
        return root
    return Path.cwd()


def default_export_dir(date_str: str | None = None) -> Path:
    """批量导出的默认目录：软件目录/导出/日期。"""
    import time

    date_str = date_str or time.strftime("%Y-%m-%d")
    return app_root() / "导出" / date_str


def resolve_llm_api_key(llm: LLMConfig) -> str:
    """按顺序找 LLM 密钥：指定环境变量 → 常见环境变量 → 配置文件。"""
    for env in (llm.api_key_env, "MLC_LLM_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        if env and os.environ.get(env):
            return os.environ[env]
    return llm.api_key or ""
