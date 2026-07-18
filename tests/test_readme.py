from pathlib import Path

import pytest

from mlc.translate.llm import LLM_PRESETS


ROOT = Path(__file__).resolve().parents[1]
README_FILES = ("README.md", "README.en.md", "README.ja.md")
EXPECTED_LLM_PRESETS = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-v4-flash",
    },
    "Qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen3.7-plus",
    },
    "Kimi": {
        "base_url": "https://api.moonshot.cn/v1",
        "model": "kimi-k3",
    },
    "OpenAI": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
    },
    "Anthropic Claude": {
        "base_url": "https://api.anthropic.com",
        "model": "claude-opus-4-8",
    },
}


def test_llm_presets_use_current_official_names_and_models():
    assert LLM_PRESETS == EXPECTED_LLM_PRESETS


@pytest.mark.parametrize("filename", README_FILES)
def test_readme_protects_official_llm_names_and_models(filename):
    text = (ROOT / filename).read_text(encoding="utf-8")

    for name, preset in EXPECTED_LLM_PRESETS.items():
        assert f"`{name}`" in text
        assert f"`{preset['base_url']}`" in text
        assert f"`{preset['model']}`" in text

    for obsolete in ("deepseek-chat", "qwen-plus", "moonshot-v1-8k"):
        assert obsolete not in text
