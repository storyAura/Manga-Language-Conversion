"""共享测试工具。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mlc.fonts import FontError, find_font, load_font  # noqa: E402


@pytest.fixture(scope="session")
def zh_font() -> str:
    """找一个可用的中文字体；找不到就跳过相关测试。"""
    try:
        return str(find_font("zh"))
    except FontError:
        pytest.skip("系统没有可用的中文字体")


def draw_text_page(font_path: str, vertical: bool = True) -> Image.Image:
    """画一页带真实文字的合成图（600x800，白底）。"""
    img = Image.new("RGB", (600, 800), "white")
    d = ImageDraw.Draw(img)
    font = load_font(font_path, 32)
    if vertical:
        for i, ch in enumerate("漫画翻译测试"):
            d.text((300, 100 + i * 40), ch, font=font, fill="black")
    else:
        d.text((150, 300), "漫画翻译测试", font=font, fill="black")
    return img
