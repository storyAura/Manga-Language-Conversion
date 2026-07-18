import base64
import json
import time

import pytest

from mlc.translate.base import TranslateError, Translator, chunk_texts
from mlc.translate.free import (
    BingFreeTranslator,
    EchoTranslator,
    FreeChainTranslator,
    GoogleFreeTranslator,
)
from mlc.translate.llm import _extract_json_array


class FakeResponse:
    def __init__(self, payload=None, text="", status=200, headers=None):
        self._payload = payload
        self.text = text
        self.status_code = status
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """按 (method, url 片段) 匹配返回预设响应。"""

    def __init__(self, routes):
        self.routes = routes
        self.headers = {}
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        for (m, part), resp in self.routes.items():
            if m == method and part in url:
                return resp() if callable(resp) else resp
        raise AssertionError(f"未预期的请求: {method} {url}")


def _fake_jwt(exp_offset=600):
    payload = base64.urlsafe_b64encode(
        json.dumps({"exp": time.time() + exp_offset}).encode()
    ).decode().rstrip("=")
    return f"head.{payload}.sig"


def test_echo_translator_marks_target():
    t = EchoTranslator()
    assert t.translate(["abc"], "ja", "zh") == ["[zh] abc"]


def test_same_language_passthrough():
    t = EchoTranslator()
    assert t.translate(["abc"], "zh", "zh") == ["abc"]


def test_cache_prevents_second_call():
    calls = []

    class Counting(Translator):
        name = "counting"

        def _translate_batch(self, texts, source, target):
            calls.append(list(texts))
            return [t.upper() for t in texts]

    t = Counting()
    assert t.translate(["a", "b"], "en", "zh") == ["A", "B"]
    assert t.translate(["a", "c"], "en", "zh") == ["A", "C"]
    assert calls == [["a", "b"], ["c"]]  # 第二次只翻缓存里没有的 c


def test_empty_strings_skip_translation():
    t = EchoTranslator()
    assert t.translate(["", "a"], "ja", "zh") == ["", "[zh] a"]


def test_duplicates_coalesced_within_one_call():
    calls = []

    class Counting(Translator):
        name = "counting"

        def _translate_batch(self, texts, source, target):
            calls.append(list(texts))
            return [t.upper() for t in texts]

    t = Counting()
    assert t.translate(["a", "b", "a"], "en", "zh") == ["A", "B", "A"]
    assert calls == [["a", "b"]]  # 重复的 a 只发一次


def test_batch_length_mismatch_raises():
    class Bad(Translator):
        name = "bad"

        def _translate_batch(self, texts, source, target):
            return ["only-one"]

    with pytest.raises(TranslateError):
        Bad().translate(["a", "b"], "ja", "zh")


def test_google_parses_segments():
    t = GoogleFreeTranslator()
    t._session = FakeSession({
        ("GET", "translate_a/single"): FakeResponse(
            payload=[[["你好", "hello", None], ["世界", "world", None]], None, "en"]
        )
    })
    assert t.translate(["hello world"], "en", "zh") == ["你好世界"]


def test_bing_batches_and_parses():
    t = BingFreeTranslator()
    t._session = FakeSession({
        ("GET", "edge.microsoft.com"): FakeResponse(text=_fake_jwt()),
        ("POST", "cognitive.microsofttranslator.com"): FakeResponse(
            payload=[
                {"translations": [{"text": "你好"}]},
                {"translations": [{"text": "再见"}]},
            ]
        ),
    })
    assert t.translate(["hello", "bye"], "en", "zh") == ["你好", "再见"]
    posts = [c for c in t._session.calls if c[0] == "POST"]
    assert len(posts) == 1  # 两条文本合并成一次请求


def test_chain_fails_over(monkeypatch):
    chain = FreeChainTranslator()

    class Dead(Translator):
        name = "dead"

        def _translate_batch(self, texts, source, target):
            raise TranslateError("dead")

    class Alive(Translator):
        name = "alive"

        def _translate_batch(self, texts, source, target):
            return [f"OK:{t}" for t in texts]

    chain._providers = [Dead(), Alive()]
    assert chain.translate(["x"], "ja", "zh") == ["OK:x"]
    assert chain._active == 1  # 记住可用的服务
    with_all_dead = FreeChainTranslator()
    with_all_dead._providers = [Dead(), Dead()]
    with pytest.raises(TranslateError):
        with_all_dead.translate(["x"], "ja", "zh")


def test_chunk_texts_limits():
    chunks = list(chunk_texts(["aa", "bb", "cc"], max_items=2, max_chars=100))
    assert chunks == [["aa", "bb"], ["cc"]]
    chunks = list(chunk_texts(["aaaa", "bbbb"], max_items=10, max_chars=5))
    assert chunks == [["aaaa"], ["bbbb"]]


def test_mymemory_splits_long_text_instead_of_truncating():
    """超过 500 字符的单条文本：拆段翻译再拼接，绝不静默丢内容（S2-07 回归）。"""
    from mlc.translate.free import MyMemoryTranslator

    long_text = ("这是一段很长的旁白。" * 80)[:700]  # 700 字符
    sent: list[str] = []

    def responder():
        sent.append(None)
        return FakeResponse(payload={
            "responseStatus": 200,
            "responseData": {"translatedText": f"seg{len(sent)}"},
        })

    t = MyMemoryTranslator()
    t._session = FakeSession({("GET", "mymemory"): responder})
    out = t.translate([long_text], "zh", "en")
    queries = [c[2]["params"]["q"] for c in t._session.calls]
    assert len(queries) >= 2                      # 拆成了多段
    assert all(len(q) <= 500 for q in queries)    # 每段都在接口上限内
    assert "".join(queries) == long_text          # 内容一个字符都没丢
    assert out == ["".join(f"seg{i+1}" for i in range(len(queries)))]


def test_split_for_limit_never_exceeds_limit():
    """边界回归：标点恰好落在第 limit 位时，段长绝不能是 limit+1。"""
    from mlc.translate.free import _split_for_limit

    tricky = "x" * 500 + "。" + "y" * 100  # 标点在 index 500（第 501 个字符）
    parts = _split_for_limit(tricky, 500)
    assert all(len(p) <= 500 for p in parts)
    assert "".join(parts) == tricky
    # 常规路径：标点在范围内按句切，无标点硬切
    parts2 = _split_for_limit("啊。" * 400, 500)
    assert all(len(p) <= 500 for p in parts2)
    assert "".join(parts2) == "啊。" * 400
    parts3 = _split_for_limit("z" * 1234, 500)
    assert [len(p) for p in parts3] == [500, 500, 234]


def test_no_retry_on_client_error():
    """400/401 这类参数、鉴权错误重试也不会好：只请求一次立即报错。"""
    t = GoogleFreeTranslator()
    t._session = FakeSession({
        ("GET", "translate_a/single"): FakeResponse(status=400),
    })
    with pytest.raises(TranslateError):
        t.translate(["hi"], "en", "zh")
    assert len(t._session.calls) == 1


def test_retry_on_server_error_then_succeed():
    """503 是暂时性故障：重试后成功。"""
    state = {"n": 0}

    def responder():
        state["n"] += 1
        if state["n"] == 1:
            return FakeResponse(status=503)
        return FakeResponse(payload=[[["你好", "hello", None]], None, "en"])

    t = GoogleFreeTranslator()
    t._session = FakeSession({("GET", "translate_a/single"): responder})
    t._sleep_interruptible = lambda s: None  # 测试不真等退避
    assert t.translate(["hello"], "en", "zh") == ["你好"]
    assert state["n"] == 2


def test_cancel_interrupts_translation():
    """取消信号在请求前被检查：停止按钮能中断长串网络往返（S1-09 回归）。"""
    from mlc.translate.base import TranslateCancelled

    t = GoogleFreeTranslator()
    t._session = FakeSession({})  # 真发请求会 AssertionError——预期到不了那一步
    t.cancel_check = lambda: True
    with pytest.raises(TranslateCancelled):
        t.translate(["hello"], "en", "zh")


def test_chain_propagates_cancel_to_providers():
    chain = FreeChainTranslator()
    seen = {}

    class Probe(Translator):
        name = "probe"

        def _translate_batch(self, texts, source, target):
            seen["cancel"] = self.cancel_check
            return list(texts)

    chain._providers = [Probe()]
    flag = lambda: False  # noqa: E731
    chain.cancel_check = flag
    chain.translate(["x"], "ja", "zh")
    assert seen["cancel"] is flag


def test_extract_json_array_variants():
    assert _extract_json_array('["a", "b"]') == ["a", "b"]
    assert _extract_json_array('好的，译文如下：\n["a", "b"] 完毕') == ["a", "b"]
    assert _extract_json_array('```json\n["x[y]", "b"]\n```') == ["x[y]", "b"]
    assert _extract_json_array('["带\\"引号\\"和]括号"]') == ['带"引号"和]括号']
    assert _extract_json_array("这里没有数组") is None
    assert _extract_json_array('{"a": 1}') is None
    assert _extract_json_array("[1, 2") is None  # 不完整
