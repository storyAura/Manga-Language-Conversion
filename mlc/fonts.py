"""按目标语言查找系统字体。渲染中日韩文字必须用对应的 CJK 字体。"""
from __future__ import annotations

import os
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont


class FontError(RuntimeError):
    """找不到可用字体。"""


def _font_dirs() -> list[Path]:
    if sys.platform == "win32":
        system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or "C:/Windows"
        dirs = [
            Path(system_root) / "Fonts",
            Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
        ]
    elif sys.platform == "darwin":
        dirs = [
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path.home() / "Library/Fonts",
        ]
    else:
        dirs = [
            Path("/usr/share/fonts"),
            Path.home() / ".fonts",
            Path.home() / ".local/share/fonts",
        ]
    return [d for d in dirs if d.is_dir()]


# 每种目标语言的候选字体文件名（按优先级；漫画对话偏好粗一点的字重）
CANDIDATES: dict[str, tuple[str, ...]] = {
    "zh": ("msyhbd.ttc", "msyh.ttc", "simhei.ttf", "Deng.ttf", "simsun.ttc",
           "NotoSansCJK-Regular.ttc", "NotoSansCJKsc-Regular.otf"),
    "ja": ("YuGothB.ttc", "YuGothM.ttc", "msgothic.ttc", "meiryo.ttc", "msyh.ttc",
           "NotoSansCJK-Regular.ttc", "NotoSansCJKjp-Regular.otf"),
    "ko": ("malgunbd.ttf", "malgun.ttf", "gulim.ttc", "msyh.ttc",
           "NotoSansCJK-Regular.ttc", "NotoSansCJKkr-Regular.otf"),
    "en": ("comicbd.ttf", "comic.ttf", "arialbd.ttf", "arial.ttf", "segoeui.ttf",
           "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"),
}


def find_font(lang: str, override: str = "") -> Path:
    """返回适合 lang 的字体文件路径；override 指定时优先使用。"""
    if override:
        p = Path(override)
        if p.is_file():
            return p
        raise FontError(f"指定的字体文件不存在: {override}")
    names = CANDIDATES.get(lang) or tuple(n for v in CANDIDATES.values() for n in v)
    dirs = _font_dirs()
    for name in names:
        for d in dirs:
            p = d / name
            if p.is_file():
                return p
    # Linux 的字体常在子目录里，退而求其次递归找一遍
    if sys.platform not in ("win32", "darwin"):
        for name in names:
            for d in dirs:
                hits = list(d.rglob(name))
                if hits:
                    return hits[0]
    raise FontError(
        f"找不到适用于 {lang!r} 的字体，请在设置中指定一个字体文件（.ttf/.ttc/.otf）"
    )


@lru_cache(maxsize=256)
def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    """字体对象缓存：同一字体同一字号只加载一次（排版时会反复用到）。"""
    return ImageFont.truetype(path, size)
