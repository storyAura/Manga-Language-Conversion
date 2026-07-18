import pytest

from mlc.langs import LANGS, normalize_lang


def test_normalize_basic():
    assert normalize_lang("ja") == "ja"
    assert normalize_lang("ZH") == "zh"


def test_normalize_aliases():
    assert normalize_lang("jp") == "ja"
    assert normalize_lang("zh-CN") == "zh"
    assert normalize_lang("kr") == "ko"
    assert normalize_lang("日语") == "ja"
    assert normalize_lang("English") == "en"


def test_normalize_rejects_unknown():
    with pytest.raises(ValueError):
        normalize_lang("fr")
    with pytest.raises(ValueError):
        normalize_lang("")


def test_all_langs_have_service_codes():
    from mlc.langs import BING_CODES, GOOGLE_CODES, LLM_NAMES, MYMEMORY_CODES

    for code in LANGS:
        assert code in GOOGLE_CODES
        assert code in BING_CODES
        assert code in MYMEMORY_CODES
        assert code in LLM_NAMES
