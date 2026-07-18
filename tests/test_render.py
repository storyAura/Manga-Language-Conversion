from PIL import Image

from mlc.core.render import (
    TextStyle,
    layout_horizontal,
    layout_vertical,
    render_page,
    tokenize,
    wrap_tokens,
)
from mlc.core.types import Box, TextRegion
from mlc.fonts import load_font


def test_tokenize_keeps_latin_words_whole():
    tokens = tokenize("Hello世界ab3")
    assert "Hello" in tokens
    assert "世" in tokens and "界" in tokens
    assert "ab3" in tokens


def test_wrap_tokens_respects_width():
    measure = len  # 每字符宽度 1 的假测量函数
    lines = wrap_tokens(tokenize("aaa bbb ccc"), measure, max_w=7)
    assert lines == ["aaa bbb", "ccc"]


def test_wrap_tokens_hard_breaks_long_word():
    lines = wrap_tokens(tokenize("abcdefghij"), len, max_w=4)
    assert all(len(line) <= 4 for line in lines)
    assert "".join(lines) == "abcdefghij"


def test_wrap_handles_newline():
    lines = wrap_tokens(tokenize("你好\n世界"), len, max_w=10)
    assert lines == ["你好", "世界"]


def test_layout_horizontal_fits_box(zh_font):
    inner = Box(0, 0, 300, 120)
    style = TextStyle()
    size, lines = layout_horizontal("这是一段用来测试排版的比较长的中文台词", zh_font, inner, style)
    assert style.min_font <= size <= style.max_font
    font = load_font(zh_font, size)
    assert all(font.getlength(line) <= inner.w for line in lines)


def test_layout_vertical_columns_fit(zh_font):
    inner = Box(0, 0, 200, 300)
    style = TextStyle()
    size, cols = layout_vertical("你好！今天天气真不错啊", zh_font, inner, style)
    step = int(size * style.line_spacing)
    assert all(len(col) * step <= inner.h + step for col in cols)
    assert int(size * style.col_spacing) * len(cols) <= inner.w


def test_layout_vertical_reflows_newlines(zh_font):
    """换行是 OCR 合行的痕迹，按软分隔合并后由高度自然分列。"""
    inner = Box(0, 0, 400, 400)
    _, cols = layout_vertical("你好\n世界", zh_font, inner, TextStyle())
    assert "".join(cols) == "你好世界"


def test_merge_soft_breaks():
    from mlc.core.render import merge_soft_breaks

    assert merge_soft_breaks("请快出来，\n水温很低！") == "请快出来，水温很低！"
    assert merge_soft_breaks("Hello,\nworld") == "Hello, world"  # 拉丁接缝补空格
    assert merge_soft_breaks("  \n \n ") == ""


def test_hard_newlines_reflow_to_bigger_font(zh_font):
    """OCR 合行带来的换行不能把字号卡小：整段重排后字号应显著变大。"""
    inner = Box(0, 0, 360, 150)
    text = "请快从水里出来，\n冬天的水温很低，\n很容易感冒的！"
    size, lines = layout_horizontal(text, zh_font, inner, TextStyle())
    # 若三个换行都当硬换行，高度限制会把字号压到 ~26 以下；重排后应更大
    assert size >= 32, f"字号仍被换行卡住: {size}"
    font = load_font(zh_font, size)
    assert all(font.getlength(line) <= inner.w for line in lines)


def test_render_page_draws_translation(zh_font):
    img = Image.new("RGB", (400, 300), "white")
    region = TextRegion(box=Box(50, 50, 300, 200), translation="你好，世界！")
    out = render_page(img, [region], "zh", font_override=zh_font)
    assert out is not img  # 不改原图
    assert img.tobytes() != out.tobytes()  # 新图上真的画了字
    # 框外区域不受影响
    assert out.getpixel((10, 10)) == (255, 255, 255)


def test_render_page_skips_empty_translation(zh_font):
    img = Image.new("RGB", (200, 200), "white")
    region = TextRegion(box=Box(10, 10, 100, 100), text="", translation="  ")
    out = render_page(img, [region], "zh", font_override=zh_font)
    assert img.tobytes() == out.tobytes()


def test_font_for_text_falls_back_by_script(zh_font):
    from mlc.core.render import font_for_text
    from mlc.fonts import find_font

    assert font_for_text("en", "Hello world!") == str(find_font("en"))
    # 英文字体不含汉字/假名：按文本实际文字系统回退
    assert font_for_text("en", '[en] "向日葵舞会"') == str(find_font("zh"))
    assert font_for_text("en", "サンフラワー dance") == str(find_font("ja"))
    # 中日字体不含谚文：谚文回退韩文字体
    assert font_for_text("zh", "他说：안녕") == str(find_font("ko"))
    assert font_for_text("zh", "你好 hello") == str(find_font("zh"))
    assert font_for_text("en", "向日葵", override=zh_font) == zh_font  # 手动指定优先


def test_render_mixed_cjk_in_english_target(zh_font):
    """echo/漏翻场景：目标英文但译文含汉字，必须能渲染（不豆腐、不崩溃）。"""
    img = Image.new("RGB", (400, 200), "white")
    region = TextRegion(box=Box(20, 20, 360, 160), translation='[en] "捡到信的朋友"')
    out = render_page(img, [region], "en")
    assert img.tobytes() != out.tobytes()


def test_render_vertical_region(zh_font):
    img = Image.new("RGB", (300, 400), "white")
    region = TextRegion(
        box=Box(80, 40, 140, 320), translation="竖排文字测试", render_vertical=True
    )
    out = render_page(img, [region], "zh", font_override=zh_font)
    assert img.tobytes() != out.tobytes()


def test_empty_translation_never_rewrites_source(zh_font):
    """翻译服务返回空字符串：不允许把 OCR 原文重新画回去冒充译文（S2-06 回归）。"""
    img = Image.new("RGB", (300, 200), "white")
    region = TextRegion(box=Box(20, 20, 260, 160), text="ORIGINAL", translation="")
    out = render_page(img, [region], "zh", font_override=zh_font)
    assert img.tobytes() == out.tobytes()  # 底图保持已覆盖状态，不画任何字


def test_translation_none_renders_source_text(zh_font):
    """尚未翻译（translation=None）：按原文渲染，预览/测试场景的兼容行为。"""
    img = Image.new("RGB", (300, 200), "white")
    region = TextRegion(box=Box(20, 20, 260, 160), text="原文预览")
    out = render_page(img, [region], "zh", font_override=zh_font)
    assert img.tobytes() != out.tobytes()


def test_narrow_box_keeps_english_words_whole():
    """窄而高的气泡里，普通英文单词必须保持完整（UX-03 回归）。

    旧行为：字号二分发现"26 号拆开 weather 也塞得下"，选了大字号拆词；
    正确行为：降到能整词容纳的字号。"""
    from mlc.fonts import find_font

    font = str(find_font("en"))
    inner = Box(0, 0, 90, 235)
    size, lines = layout_horizontal("Hello! It's nice weather.", font, inner, TextStyle())
    for word in ("Hello!", "It's", "nice", "weather."):
        assert any(word in line for line in lines), f"{word!r} 被拆开了: {lines}"


def test_hard_break_fallback_still_works_for_hopeless_tokens():
    """真正塞不下的超长无空格 token（URL/序列号）仍走最小字号硬切兜底。"""
    from mlc.fonts import find_font

    font = str(find_font("en"))
    inner = Box(0, 0, 60, 120)
    size, lines = layout_horizontal("Wwwwwwwwwwwwwwwwwwwwwwwwwwwww", font, inner, TextStyle())
    assert size == TextStyle().min_font
    assert len(lines) > 1  # 兜底硬切生效，没有整词悬在一行溢出
    assert "".join(lines) == "Wwwwwwwwwwwwwwwwwwwwwwwwwwwww"


def test_font_scale_shrinks_and_grows(zh_font):
    """字号缩放：0.8 比自动小、1.2 比自动大，且不低于最小字号。"""
    inner = Box(0, 0, 300, 200)
    auto_size, _ = layout_horizontal("你好世界", zh_font, inner, TextStyle())
    small, _ = layout_horizontal("你好世界", zh_font, inner, TextStyle(font_scale=0.8))
    big, _ = layout_horizontal("你好世界", zh_font, inner, TextStyle(font_scale=1.2))
    assert small < auto_size < big
    assert small == max(TextStyle().min_font, round(auto_size * 0.8))
    v_auto, _ = layout_vertical("你好世界", zh_font, inner, TextStyle())
    v_small, _ = layout_vertical("你好世界", zh_font, inner, TextStyle(font_scale=0.8))
    assert v_small < v_auto


def test_llm_mode_prompts_differ():
    """不同内容类型产生不同系统词；未知模式回退漫画。"""
    from mlc.translate.llm import LLM_MODES, system_prompt

    prompts = {m: system_prompt(m, "日语", "中文") for m in LLM_MODES}
    assert len(set(prompts.values())) == len(LLM_MODES)  # 各模式互不相同
    assert "漫画" in prompts["manga"] and "口语化" in prompts["manga"]
    assert "游戏" in prompts["game"]
    assert all("JSON" in p for p in prompts.values())  # 协议部分共享
    assert system_prompt("unknown", "日语", "中文") == prompts["manga"]


def test_wrap_long_unbroken_token_stays_cheap():
    """400 字符无空格 token 的硬切：测量次数必须是 O(L·logL) 级别（S1-08 回归）。

    旧的逐字符回退实现约要 8 万次测量（实测秒级卡顿）；
    二分实现应在几百次以内。"""
    calls = {"n": 0}

    def measure(s: str) -> float:
        calls["n"] += 1
        return len(s) * 10.0

    lines = wrap_tokens(tokenize("A" * 400), measure, max_w=100.0)
    assert "".join(lines) == "A" * 400  # 一个字都不能丢
    assert all(len(line) <= 10 for line in lines)
    assert calls["n"] < 2000
