from dataclasses import replace

import mlc.config as config_mod
from mlc.config import AppConfig, LLMConfig, load_config, resolve_llm_api_key, save_config


def _redirect(tmp_path, monkeypatch):
    monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(
        config_mod, "LEGACY_CONFIG_PATH", tmp_path / "legacy" / "config.json"
    )


def test_defaults_when_missing(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    cfg = load_config()
    assert cfg == AppConfig()


def test_round_trip(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    cfg = replace(
        AppConfig(),
        target_lang="en",
        translator="llm",
        llm=LLMConfig(
            base_url="https://api.deepseek.com", model="deepseek-v4-flash"
        ),
    )
    save_config(cfg)
    loaded = load_config()
    assert loaded == cfg


def test_corrupt_file_falls_back(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text("{not json!!", encoding="utf-8")
    assert load_config() == AppConfig()


def test_unknown_fields_ignored(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text(
        '{"target_lang": "ko", "future_field": 1, "llm": {"model": "m", "future": 2}}',
        encoding="utf-8",
    )
    cfg = load_config()
    assert cfg.target_lang == "ko"
    assert cfg.llm.model == "m"


def test_llm_wrong_structure_falls_back(tmp_path, monkeypatch):
    """合法 JSON 但 llm 不是对象：不允许崩溃，llm 回退默认、其余字段照常。"""
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text(
        '{"llm": "not-an-object", "target_lang": "en"}', encoding="utf-8"
    )
    cfg = load_config()
    assert cfg.llm == LLMConfig()
    assert cfg.target_lang == "en"


def test_wrong_field_types_fall_back_per_field(tmp_path, monkeypatch):
    """坏一个字段只回退那一个字段，好字段保留（S2-04 回归）。"""
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text(
        '{"source_lang": 1, "pdf_dpi": "200", "target_lang": "ko",'
        ' "llm": {"temperature": "hot", "model": "m"}}',
        encoding="utf-8",
    )
    cfg = load_config()
    assert cfg.source_lang == "ja"      # 类型错误 → 默认
    assert cfg.pdf_dpi == 200           # 字符串 DPI → 默认
    assert cfg.target_lang == "ko"      # 正常字段保留
    assert cfg.llm.temperature == 0.3   # 类型错误 → 默认
    assert cfg.llm.model == "m"         # 正常字段保留


def test_out_of_range_dpi_clamped(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text('{"pdf_dpi": 100000}', encoding="utf-8")
    assert load_config().pdf_dpi == 200
    (tmp_path / "config.json").write_text('{"pdf_dpi": 0}', encoding="utf-8")
    assert load_config().pdf_dpi == 200


def test_legacy_config_migrates_to_documents(tmp_path, monkeypatch):
    """旧版 ~/.mlc 配置在新位置为空时自动迁移过来，设置一个都不丢。"""
    _redirect(tmp_path, monkeypatch)
    legacy = tmp_path / "legacy" / "config.json"
    legacy.parent.mkdir(parents=True)
    legacy.write_text('{"target_lang": "en", "llm": {"api_key": "sk-old"}}', "utf-8")

    cfg = load_config()
    assert cfg.target_lang == "en"
    assert cfg.llm.api_key == "sk-old"
    assert (tmp_path / "config.json").exists()  # 已搬到新家
    assert load_config().target_lang == "en"    # 之后直接读新位置


def test_font_scale_validated(tmp_path, monkeypatch):
    _redirect(tmp_path, monkeypatch)
    (tmp_path / "config.json").write_text('{"font_scale": 1.2}', "utf-8")
    assert load_config().font_scale == 1.2
    (tmp_path / "config.json").write_text('{"font_scale": 99}', "utf-8")
    assert load_config().font_scale == 1.0  # 超范围回退默认


def test_resolve_api_key_env_first(monkeypatch):
    monkeypatch.setenv("MY_KEY", "from-env")
    llm = LLMConfig(api_key_env="MY_KEY", api_key="from-file")
    assert resolve_llm_api_key(llm) == "from-env"
    monkeypatch.delenv("MY_KEY")
    monkeypatch.delenv("MLC_LLM_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert resolve_llm_api_key(llm) == "from-file"
