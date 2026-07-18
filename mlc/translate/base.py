"""翻译服务的统一接口：带缓存、带取消、带分类重试。"""
from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from typing import Callable

import requests

from ..log import get_logger

log = get_logger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

# 重试只对"再试可能就好了"的状态码：限流、超时、服务端故障。
# 400/401/403 这类参数、鉴权错误重试多少次都一样，立即报出。
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


class TranslateError(RuntimeError):
    """翻译服务不可用或返回异常。"""


class TranslateCancelled(Exception):
    """翻译过程中用户取消了任务（由流水线转换成 MlcCancelled）。"""


class Translator(ABC):
    name: str = ""

    def __init__(self) -> None:
        self._cache: dict[tuple[str, str, str], str] = {}
        self._session = requests.Session()
        self._session.headers["User-Agent"] = USER_AGENT
        # 流水线在任务开始时注入；在每次请求前、重试等待中都会被检查，
        # 让"停止"按钮能中断长串的网络往返
        self.cancel_check: Callable[[], bool] = lambda: False

    def _check_cancel(self) -> None:
        if self.cancel_check():
            raise TranslateCancelled()

    def _sleep_interruptible(self, seconds: float) -> None:
        """可中断的等待：重试退避期间也响应取消。"""
        end = time.monotonic() + seconds
        while True:
            self._check_cancel()
            remain = end - time.monotonic()
            if remain <= 0:
                return
            time.sleep(min(0.2, remain))

    def translate(self, texts: list[str], source: str, target: str) -> list[str]:
        """批量翻译（对外入口）。带缓存，返回与输入等长的译文列表。"""
        if source == target:
            return list(texts)
        self._check_cancel()
        results: list[str | None] = []
        miss_idx: list[int] = []
        miss_texts: list[str] = []
        for i, text in enumerate(texts):
            key = (source, target, text)
            if not text.strip():
                results.append("")
            elif key in self._cache:
                results.append(self._cache[key])
            else:
                results.append(None)
                miss_idx.append(i)
                miss_texts.append(text)
        if miss_texts:
            # 同一批里重复的文本（拟声词气泡很常见）只翻一次
            unique = list(dict.fromkeys(miss_texts))
            translated = self._translate_batch(unique, source, target)
            if len(translated) != len(unique):
                raise TranslateError(
                    f"{self.name}: 返回条数与请求不一致 "
                    f"({len(translated)} != {len(unique)})"
                )
            mapping = dict(zip(unique, translated))
            for i, src_text in zip(miss_idx, miss_texts):
                self._cache[(source, target, src_text)] = mapping[src_text]
                results[i] = mapping[src_text]
        if len(self._cache) > 20000:  # 防止长期批量任务内存无限增长
            self._cache.clear()
        return [r if r is not None else "" for r in results]

    @abstractmethod
    def _translate_batch(self, texts: list[str], source: str, target: str) -> list[str]:
        """真正调用服务翻译（子类实现），无需处理缓存。"""

    # ---- HTTP 工具 ----

    def _get(self, url: str, *, params=None, headers=None, timeout=10, retries=2):
        return self._request(
            "GET", url, params=params, headers=headers, timeout=timeout, retries=retries
        )

    def _request(self, method: str, url: str, *, retries: int = 2, timeout: int = 15, **kw):
        last: Exception | None = None
        for attempt in range(retries + 1):
            self._check_cancel()
            wait = 0.8 * (attempt + 1)
            try:
                # (连接超时, 读超时) 分开设：黑洞网络几秒内就报连接失败，
                # 不用陪整个读超时干等
                resp = self._session.request(
                    method, url, timeout=(min(10.0, float(timeout)), timeout), **kw
                )
            except requests.RequestException as e:  # 连接 / 读超时等网络层错误，可重试
                last = e
            else:
                if resp.status_code < 400:
                    return resp
                if resp.status_code == 429:
                    last = TranslateError(f"{self.name}: 请求过于频繁 (429)")
                else:
                    last = TranslateError(f"{self.name}: HTTP {resp.status_code}")
                if resp.status_code not in _RETRYABLE_STATUS:
                    raise last
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        wait = max(wait, min(float(retry_after), 15.0))
                    except ValueError:
                        pass
            if attempt < retries:
                self._sleep_interruptible(wait + random.uniform(0.0, 0.3))
        raise TranslateError(f"{self.name}: 请求失败 - {last}") from last


def chunk_texts(texts: list[str], max_items: int, max_chars: int):
    """把待翻译文本切成批次：每批不超过 max_items 条、max_chars 字符。"""
    batch: list[str] = []
    size = 0
    for t in texts:
        if batch and (len(batch) >= max_items or size + len(t) > max_chars):
            yield batch
            batch, size = [], 0
        batch.append(t)
        size += len(t)
    if batch:
        yield batch
