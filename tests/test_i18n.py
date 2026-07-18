import pytest

from mlc import i18n
from mlc.i18n import TRANSLATIONS, UI_LANGS, get_language, set_language, t


@pytest.fixture(autouse=True)
def _restore_language():
    yield
    set_language("zh")  # 别让语言状态泄漏到其他测试


def test_default_is_chinese():
    assert get_language() == "zh"
    assert t("clear") == "清空"


def test_switch_language():
    set_language("en")
    assert t("clear") == "Clear"
    set_language("ja")
    assert t("clear") == "クリア"


def test_unknown_language_falls_back_to_zh():
    set_language("fr")
    assert get_language() == "zh"


def test_unknown_key_returns_key():
    assert t("no_such_key_xyz") == "no_such_key_xyz"


def test_formatting():
    set_language("en")
    assert t("status_added", n=2, total=5) == "Added 2 page(s), 5 in total."


def test_every_entry_has_all_three_languages():
    missing = [
        (key, lang)
        for key, entry in TRANSLATIONS.items()
        for lang in UI_LANGS
        if not entry.get(lang)
    ]
    assert not missing, f"缺翻译: {missing}"
