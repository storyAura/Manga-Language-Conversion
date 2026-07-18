"""统一语言代码，以及到各家服务的映射表。

内部统一用 ja / zh / en / ko 四个代码。用户输入的其他写法
（jp、zh-CN、kor、"日语"...）先经 normalize_lang() 归一化，
再在各引擎/服务内部换算成它们各自认识的代码。
"""
from __future__ import annotations

# 内部代码 -> 界面显示名
LANGS: dict[str, str] = {
    "ja": "日语 (日本語)",
    "zh": "简体中文",
    "en": "英语 (English)",
    "ko": "韩语 (한국어)",
}

_ALIASES = {
    "jp": "ja", "jpn": "ja", "japanese": "ja", "ja-jp": "ja", "日语": "ja", "日文": "ja",
    "cn": "zh", "zh-cn": "zh", "zh_cn": "zh", "zh-hans": "zh", "chs": "zh",
    "chinese": "zh", "中文": "zh", "简体中文": "zh", "简中": "zh",
    "eng": "en", "english": "en", "en-us": "en", "英语": "en", "英文": "en",
    "kr": "ko", "kor": "ko", "korean": "ko", "韩语": "ko", "韩文": "ko",
}


def normalize_lang(code: str) -> str:
    """把任意写法的语言代码归一化为内部代码，不认识就报错并给出提示。"""
    c = (code or "").strip().lower()
    c = _ALIASES.get(c, c)
    if c not in LANGS:
        raise ValueError(
            f"不支持的语言: {code!r}。可用: ja=日语 zh=简体中文 en=英语 ko=韩语"
        )
    return c


# 各服务的语言代码映射（key 为内部代码）
GOOGLE_CODES = {"ja": "ja", "zh": "zh-CN", "en": "en", "ko": "ko"}
BING_CODES = {"ja": "ja", "zh": "zh-Hans", "en": "en", "ko": "ko"}
MYMEMORY_CODES = {"ja": "ja", "zh": "zh-CN", "en": "en", "ko": "ko"}
PADDLE_CODES = {"ja": "japan", "zh": "ch", "en": "en", "ko": "korean"}
TESSERACT_CODES = {"ja": "jpn", "zh": "chi_sim", "en": "eng", "ko": "kor"}
# 给 LLM 提示词用的自然语言名称
LLM_NAMES = {"ja": "日语", "zh": "简体中文", "en": "英语", "ko": "韩语"}
