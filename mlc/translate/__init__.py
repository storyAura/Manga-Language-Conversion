"""翻译服务注册表：按名字创建翻译器实例。"""
from __future__ import annotations

from ..config import LLMConfig
from .base import TranslateCancelled, TranslateError, Translator
from .free import (
    BingFreeTranslator,
    EchoTranslator,
    FreeChainTranslator,
    GoogleFreeTranslator,
    MyMemoryTranslator,
)

TRANSLATOR_CHOICES = ["free", "bing", "google", "mymemory", "llm", "echo"]


def create_translator(name: str, llm_cfg: LLMConfig | None = None) -> Translator:
    key = (name or "free").lower()
    if key == "free":
        return FreeChainTranslator()
    if key == "bing":
        return BingFreeTranslator()
    if key == "google":
        return GoogleFreeTranslator()
    if key == "mymemory":
        return MyMemoryTranslator()
    if key == "echo":
        return EchoTranslator()
    if key == "llm":
        from .llm import LLMTranslator

        return LLMTranslator(llm_cfg or LLMConfig())
    raise TranslateError(
        f"未知翻译服务: {name!r}（可选 {' / '.join(TRANSLATOR_CHOICES)}）"
    )
