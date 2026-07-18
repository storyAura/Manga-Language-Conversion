import pytest
from PIL import Image

from mlc.core.pipeline import MlcCancelled, Pipeline, PipelineOptions
from mlc.core.types import Box, TextRegion
from mlc.translate.free import EchoTranslator
from tests.conftest import draw_text_page


class FakeOcr:
    """测试用 OCR：不需要模型，固定返回一段日文。"""

    name = "fake"
    detects = False
    langs = frozenset({"ja", "zh", "en", "ko"})

    def __init__(self, text="こんにちは"):
        self.text = text
        self.calls = 0

    def supports(self, lang):
        return True

    def recognize(self, image, lang, vertical=False):
        self.calls += 1
        return self.text


def make_pipeline(**overrides):
    defaults = dict(source_lang="ja", target_lang="zh", translator="echo")
    defaults.update(overrides)
    options = PipelineOptions(**defaults)
    return Pipeline(options, translator=EchoTranslator(), ocr_engine=FakeOcr())


def test_process_image_end_to_end(zh_font):
    img = draw_text_page(zh_font, vertical=True)
    pipeline = make_pipeline()
    out, result = pipeline.process_image(img)
    assert len(result.regions) == 1
    region = result.regions[0]
    assert region.text == "こんにちは"
    assert region.translation == "[zh] こんにちは"
    assert out.tobytes() != img.tobytes()  # 页面确实被改写


def test_pure_number_regions_skipped(zh_font):
    img = draw_text_page(zh_font, vertical=True)
    options = PipelineOptions(source_lang="ja", target_lang="zh", translator="echo")
    pipeline = Pipeline(
        options, translator=EchoTranslator(), ocr_engine=FakeOcr(text="123")
    )
    out, result = pipeline.process_image(img)
    assert result.regions == ()  # 页码之类的纯数字不翻译
    assert out.tobytes() == img.tobytes()


def test_direction_rules():
    vertical_region = TextRegion(box=Box(0, 0, 10, 40), vertical=True, text="あ")
    horizontal_region = TextRegion(box=Box(0, 0, 40, 10), vertical=False, text="あ")

    p = make_pipeline(target_lang="zh")
    out = p._apply_direction([vertical_region, horizontal_region])
    assert [r.render_vertical for r in out] == [True, False]  # 中文跟随原文

    p = make_pipeline(target_lang="en")
    out = p._apply_direction([vertical_region])
    assert out[0].render_vertical is False  # 英文永远横排

    p = make_pipeline(source_lang="en", target_lang="ja")
    tall = TextRegion(box=Box(0, 0, 100, 300), text="hi")
    wide = TextRegion(box=Box(0, 0, 300, 60), text="hi")
    out = p._apply_direction([tall, wide])
    assert out[0].render_vertical is True   # 高框竖排
    assert out[1].render_vertical is False  # 宽扁框竖排会退化成一列一字，改横排

    p = make_pipeline(text_direction="horizontal", target_lang="ja")
    out = p._apply_direction([vertical_region])
    assert out[0].render_vertical is False  # 手动指定优先

    p = make_pipeline(text_direction="vertical", target_lang="en")
    out = p._apply_direction([wide])
    assert out[0].render_vertical is True   # 手动竖排不受形状守卫影响


def test_cancel_raises(zh_font):
    img = draw_text_page(zh_font)
    options = PipelineOptions(source_lang="ja", target_lang="zh")
    pipeline = Pipeline(
        options,
        translator=EchoTranslator(),
        ocr_engine=FakeOcr(),
        cancel_check=lambda: True,
    )
    with pytest.raises(MlcCancelled):
        pipeline.process_image(img)


def test_process_file_writes_output(zh_font, tmp_path):
    img = draw_text_page(zh_font)
    src = tmp_path / "page01.png"
    img.save(src)
    pipeline = make_pipeline(save_json=True)
    outputs = pipeline.process_file(src)
    assert outputs == [tmp_path / "page01.zh.png"]
    assert outputs[0].exists()
    assert (tmp_path / "page01.zh.mlc.json").exists()


def test_process_folder_maps_structure(zh_font, tmp_path):
    img = draw_text_page(zh_font)
    (tmp_path / "book" / "vol1").mkdir(parents=True)
    img.save(tmp_path / "book" / "p1.png")
    img.save(tmp_path / "book" / "vol1" / "p2.png")
    pipeline = make_pipeline()
    outputs = pipeline.process_folder(tmp_path / "book")
    out_root = tmp_path / "book_MLC_zh"
    assert (out_root / "p1.png") in outputs
    assert (out_root / "vol1" / "p2.png") in outputs


def test_folder_without_images_raises(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(FileNotFoundError):
        make_pipeline().process_folder(tmp_path / "empty")


def test_output_equal_to_input_never_overwrites(zh_font, tmp_path):
    """输出路径 == 输入路径时必须自动改名，绝不能覆盖原图。"""
    img = draw_text_page(zh_font)
    src = tmp_path / "page.png"
    img.save(src)
    original_bytes = src.read_bytes()
    outputs = make_pipeline().process_file(src, src)  # 故意指定同一路径
    assert src.read_bytes() == original_bytes  # 原图毫发无损
    assert outputs == [tmp_path / "page.zh.png"]
    assert outputs[0].exists()


def test_folder_output_into_itself_never_overwrites(zh_font, tmp_path):
    img = draw_text_page(zh_font)
    folder = tmp_path / "book"
    folder.mkdir()
    img.save(folder / "p1.png")
    original_bytes = (folder / "p1.png").read_bytes()
    make_pipeline().process_folder(folder, out_dir=folder)  # 输出目录选了输入目录
    assert (folder / "p1.png").read_bytes() == original_bytes
    assert (folder / "p1.zh.png").exists()


def test_invalid_lang_rejected():
    with pytest.raises(ValueError):
        Pipeline(PipelineOptions(source_lang="xx"))


def test_sibling_input_never_overwritten(zh_font, tmp_path):
    """同批输入 page.png + page.zh.png、输出目录=输入目录：
    任何一份原始输入都不允许被另一份的输出覆盖（S0-01 回归）。"""
    img = draw_text_page(zh_font)
    folder = tmp_path / "book"
    folder.mkdir()
    img.save(folder / "page.png")
    Image.new("RGB", (64, 64), (0, 0, 255)).save(folder / "page.zh.png")
    bytes_a = (folder / "page.png").read_bytes()
    bytes_b = (folder / "page.zh.png").read_bytes()

    outputs = make_pipeline().process_folder(folder, out_dir=folder)

    assert (folder / "page.png").read_bytes() == bytes_a
    assert (folder / "page.zh.png").read_bytes() == bytes_b
    assert len(outputs) == 2
    assert len(set(outputs)) == 2  # 输出之间也不重名


def test_format_unification_collision_deduped(zh_font, tmp_path):
    """a.jpg 与 a.png 用 --format png 都映射为 a.png：输出必须互不覆盖。"""
    img = draw_text_page(zh_font)
    folder = tmp_path / "book"
    folder.mkdir()
    img.convert("RGB").save(folder / "same.jpg")
    img.save(folder / "same.png")

    pipeline = make_pipeline(out_format="png")
    outputs = pipeline.process_folder(folder)

    assert len(outputs) == 2
    assert len(set(outputs)) == 2
    for out in outputs:
        assert out.exists()


def test_output_subtree_not_reprocessed(zh_font, tmp_path):
    """输出目录位于输入树内：上一轮的输出不能被当成新输入反复翻译。"""
    img = draw_text_page(zh_font)
    folder = tmp_path / "book"
    out = folder / "out"
    out.mkdir(parents=True)
    img.save(folder / "p1.png")
    img.save(out / "stale_output.png")  # 模拟上一轮留下的旧输出

    outputs = make_pipeline().process_folder(folder, out_dir=out)

    names = {p.name for p in outputs}
    assert "p1.png" in names
    assert not any("stale_output" in n for n in names)  # 旧输出没有被再翻一遍
    assert not (out / "out").exists()  # 不产生 out/out/ 嵌套


def test_cancel_during_render_never_saves(zh_font, tmp_path):
    """render 阶段之后才收到取消：保存前的最后闸门必须拦住写盘（S1-02 回归）。"""
    img = draw_text_page(zh_font)
    src = tmp_path / "page.png"
    img.save(src)
    flag = {"cancel": False}

    def progress(stage, current, total, message):
        if stage == "render":  # 进度回调发出时取消检查已经过了——最迟的取消时机
            flag["cancel"] = True

    pipeline = Pipeline(
        PipelineOptions(source_lang="ja", target_lang="zh"),
        translator=EchoTranslator(),
        ocr_engine=FakeOcr(),
        progress=progress,
        cancel_check=lambda: flag["cancel"],
    )
    dst = tmp_path / "out.png"
    with pytest.raises(MlcCancelled):
        pipeline.process_file(src, dst)
    assert not dst.exists()


def test_partial_failure_reports_and_continues(zh_font, tmp_path):
    """坏文件跳过继续、好文件正常输出，最终以 BatchPartialFailure 如实上报。"""
    from mlc.core.pipeline import BatchPartialFailure

    img = draw_text_page(zh_font)
    folder = tmp_path / "book"
    folder.mkdir()
    img.save(folder / "good.png")
    (folder / "bad.png").write_bytes(b"broken")

    with pytest.raises(BatchPartialFailure) as exc_info:
        make_pipeline().process_folder(folder)
    err = exc_info.value
    assert len(err.outputs) == 1
    assert len(err.failures) == 1
    assert "bad.png" in err.failures[0]
    assert err.outputs[0].exists()
