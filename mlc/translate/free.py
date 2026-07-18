"""免费翻译服务：Bing（Edge 接口）、Google、MyMemory，以及自动故障转移链。

这些都是各家浏览器 / 网页在用的公开接口，无需密钥。接口可能变动，
所以默认用 FreeChainTranslator：一个挂了自动换下一个。
"""
from __future__ import annotations

import base64
import json
import time

from ..langs import BING_CODES, GOOGLE_CODES, MYMEMORY_CODES
from ..log import get_logger
from .base import TranslateError, Translator, chunk_texts

log = get_logger(__name__)


class GoogleFreeTranslator(Translator):
    name = "google"
    URL = "https://translate.googleapis.com/translate_a/single"

    def _translate_batch(self, texts, source, target):
        sl, tl = GOOGLE_CODES[source], GOOGLE_CODES[target]
        out = []
        for text in texts:
            resp = self._get(
                self.URL,
                params={"client": "gtx", "sl": sl, "tl": tl, "dt": "t", "q": text},
                timeout=10,
            )
            try:
                data = resp.json()
                out.append("".join(seg[0] for seg in data[0] if seg and seg[0]))
            except (ValueError, TypeError, IndexError, KeyError) as e:
                raise TranslateError(f"google: 响应解析失败 - {e}") from e
        return out


class BingFreeTranslator(Translator):
    """微软 Edge 浏览器的翻译接口，支持批量，国内可直连。"""

    name = "bing"
    AUTH_URL = "https://edge.microsoft.com/translate/auth"
    API_URL = "https://api-edge.cognitive.microsofttranslator.com/translate"

    def __init__(self) -> None:
        super().__init__()
        self._token = ""
        self._token_exp = 0.0

    def _get_token(self, force: bool = False) -> str:
        if not force and self._token and time.time() < self._token_exp - 60:
            return self._token
        resp = self._get(self.AUTH_URL, timeout=8)
        token = resp.text.strip()
        if not token or token.count(".") != 2:
            raise TranslateError("bing: 获取令牌失败")
        exp = time.time() + 480.0  # 兜底：令牌一般 10 分钟有效
        try:
            payload = token.split(".")[1]
            payload += "=" * (-len(payload) % 4)
            exp = float(json.loads(base64.urlsafe_b64decode(payload))["exp"])
        except (ValueError, KeyError, TypeError):
            pass
        self._token, self._token_exp = token, exp
        return token

    def _translate_batch(self, texts, source, target):
        out = []
        for chunk in chunk_texts(texts, max_items=25, max_chars=4500):
            out.extend(self._translate_chunk(chunk, source, target))
        return out

    def _translate_chunk(self, chunk, source, target):
        params = {
            "api-version": "3.0",
            "from": BING_CODES[source],
            "to": BING_CODES[target],
        }
        body = [{"Text": t} for t in chunk]
        try:
            resp = self._post_chunk(params, body, force_token=False)
        except TranslateError:
            resp = self._post_chunk(params, body, force_token=True)  # 令牌可能过期，刷新重试
        try:
            data = resp.json()
            return [item["translations"][0]["text"] for item in data]
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise TranslateError(f"bing: 响应解析失败 - {e}") from e

    def _post_chunk(self, params, body, force_token):
        token = self._get_token(force=force_token)
        return self._request(
            "POST",
            self.API_URL,
            params=params,
            json=body,
            headers={"Authorization": f"Bearer {token}"},
            retries=1,
        )


class MyMemoryTranslator(Translator):
    """MyMemory 免费接口：限额较小（约 5000 字符/天），作为兜底。"""

    name = "mymemory"
    URL = "https://api.mymemory.translated.net/get"
    _LIMIT = 500  # 接口单条上限；超长文本拆段翻译，绝不静默截断

    def _translate_batch(self, texts, source, target):
        pair = f"{MYMEMORY_CODES[source]}|{MYMEMORY_CODES[target]}"
        out = []
        for text in texts:
            if len(text) <= self._LIMIT:
                out.append(self._fetch(text, pair))
            else:
                out.append(
                    "".join(
                        self._fetch(seg, pair)
                        for seg in _split_for_limit(text, self._LIMIT)
                    )
                )
        return out

    def _fetch(self, text: str, pair: str) -> str:
        resp = self._get(self.URL, params={"q": text, "langpair": pair})
        try:
            data = resp.json()
        except ValueError as e:
            raise TranslateError(f"mymemory: 响应解析失败 - {e}") from e
        translated = (data.get("responseData") or {}).get("translatedText") or ""
        if data.get("responseStatus") != 200 or "MYMEMORY WARNING" in translated.upper():
            raise TranslateError(
                f"mymemory: {data.get('responseDetails') or translated or '翻译失败'}"
            )
        return translated


_SENTENCE_END = "。．.!?！？…\n"


def _split_for_limit(text: str, limit: int) -> list[str]:
    """把超长文本按句末标点切成不超过 limit 的片段（没有标点就硬切）。"""
    parts: list[str] = []
    rest = text
    while len(rest) > limit:
        # 只在 [1, limit-1] 里找标点：切点 = 标点位置 + 1，
        # 段长最大恰好是 limit（在 limit 位置的标点会切出 limit+1 长的段）
        pos = max(rest.rfind(ch, 1, limit) for ch in _SENTENCE_END)
        cut = pos + 1 if pos > 0 else limit
        parts.append(rest[:cut])
        rest = rest[cut:]
    if rest:
        parts.append(rest)
    return parts


class EchoTranslator(Translator):
    """测试用：不联网，原文加标记直接返回，用于验证整条流水线。"""

    name = "echo"

    def _translate_batch(self, texts, source, target):
        return [f"[{target}] {t}" for t in texts]


class FreeChainTranslator(Translator):
    """免费服务链：Bing → Google → MyMemory，失败自动切换，成功后记住可用的。"""

    name = "free"

    def __init__(self) -> None:
        super().__init__()
        self._providers: list[Translator] = [
            BingFreeTranslator(),
            GoogleFreeTranslator(),
            MyMemoryTranslator(),
        ]
        self._active = 0

    def _translate_batch(self, texts, source, target):
        errors = []
        n = len(self._providers)
        for offset in range(n):
            self._check_cancel()
            idx = (self._active + offset) % n
            provider = self._providers[idx]
            provider.cancel_check = self.cancel_check  # 取消信号穿透到每个子服务
            try:
                result = provider._translate_batch(texts, source, target)
                if idx != self._active:
                    log.info("已切换到翻译服务: %s", provider.name)
                    self._active = idx
                return result
            except TranslateError as e:
                log.warning("翻译服务 %s 不可用: %s", provider.name, e)
                errors.append(str(e))
        raise TranslateError("所有免费翻译服务都失败了:\n  " + "\n  ".join(errors))
