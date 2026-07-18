"""LLM 辅助翻译：把整页气泡一次性交给大模型，翻译质量和上下文连贯性更好。

支持两种接口风格：
- openai    OpenAI 兼容接口（DeepSeek / 通义千问 / Kimi / OpenAI 等都适用）
- anthropic Anthropic Messages 接口（Claude 系列）

协议：把整页文本编成 JSON 数组发给模型，要求原样返回等长的译文 JSON 数组。
这样模型能看到整页对话的上下文，人称、语气才能翻得连贯。
"""
from __future__ import annotations

import json

from ..config import LLMConfig, resolve_llm_api_key
from ..langs import LLM_NAMES
from ..log import get_logger
from .base import TranslateError, Translator, chunk_texts

log = get_logger(__name__)

# 常用服务预设：键名是 GUI 下拉框和文档共用的官方品牌名
LLM_PRESETS: dict[str, dict[str, str]] = {
    "DeepSeek": {
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-v4-flash",
    },
    "Qwen": {
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen3.7-plus",
    },
    "Kimi": {"base_url": "https://api.moonshot.cn/v1", "model": "kimi-k3"},
    "OpenAI": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "Anthropic Claude": {
        "base_url": "https://api.anthropic.com",
        "model": "claude-opus-4-8",
    },
}

# 内容类型模式：不同类型的图片用不同的系统词，翻译腔调和取舍随之变化。
# manga=对话气泡（口语） / illustration=插画海报（凝练有美感） /
# game=游戏截图（术语一致） / document=文档说明（书面语直译）
LLM_MODES = ("manga", "illustration", "game", "document")

_MODE_INTROS: dict[str, str] = {
    "manga": (
        "你是专业的漫画翻译。把给定的漫画对话气泡文本从{src}翻译成{tgt}。\n"
        "要求：\n"
        "1. 保持口语化、简短，符合漫画角色说话的语气；\n"
        "2. 拟声词、感叹词按目标语言习惯意译；"
    ),
    "illustration": (
        "你是专业的插画与海报文字翻译。把插画上的标题、题词、装饰文字从"
        "{src}翻译成{tgt}。\n要求：\n"
        "1. 语言凝练、有美感，保留原作意境与氛围；\n"
        "2. 标题保持标题的力度与节奏，不要口语化；"
    ),
    "game": (
        "你是专业的游戏本地化翻译。把游戏截图中的界面与对话文本从"
        "{src}翻译成{tgt}。\n要求：\n"
        "1. 菜单、按钮、技能名用简洁规范的术语，同一词前后译名保持一致；\n"
        "2. 角色对话保留说话人的语气；"
    ),
    "document": (
        "你是专业的文档翻译。把图片中的文本从{src}翻译成{tgt}。\n"
        "要求：\n"
        "1. 使用准确的书面语，忠实原意，不增删信息；\n"
        "2. 专业术语规范统一；"
    ),
}

_JSON_PROTOCOL = (
    "\n3. 输入是一个 JSON 字符串数组，按页面阅读顺序排列，可参考上下文；\n"
    "4. 只输出一个 JSON 字符串数组，元素为对应译文，数量必须与输入完全一致，"
    "不要输出任何其他内容。"
)


def system_prompt(mode: str, src: str, tgt: str) -> str:
    """按内容类型拼出整页批量翻译的系统词（未知模式回退漫画）。"""
    intro = _MODE_INTROS.get(mode) or _MODE_INTROS["manga"]
    return intro.format(src=src, tgt=tgt) + _JSON_PROTOCOL


class LLMTranslator(Translator):
    name = "llm"

    def __init__(self, cfg: LLMConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self._style = self._resolve_style(cfg)

    @staticmethod
    def _resolve_style(cfg: LLMConfig) -> str:
        if cfg.api_style in ("openai", "anthropic"):
            return cfg.api_style
        if "anthropic" in (cfg.base_url or "") or (cfg.model or "").startswith("claude"):
            return "anthropic"
        return "openai"

    def _require_setup(self) -> tuple[str, str, str]:
        base_url = (self.cfg.base_url or "").rstrip("/")
        model = self.cfg.model or ""
        api_key = resolve_llm_api_key(self.cfg)
        if not base_url or not model:
            presets = "、".join(LLM_PRESETS)
            raise TranslateError(
                "LLM 翻译未配置。请设置 base_url 和 model"
                f"（可参考预设：{presets}），并通过环境变量提供 API 密钥"
            )
        if not api_key:
            raise TranslateError(
                f"未找到 LLM API 密钥。请设置环境变量 {self.cfg.api_key_env}"
                "（或在设置里填写密钥）"
            )
        return base_url, model, api_key

    def _translate_batch(self, texts, source, target):
        out = []
        for chunk in chunk_texts(texts, max_items=30, max_chars=6000):
            self._check_cancel()
            out.extend(self._translate_chunk(chunk, source, target))
        return out

    def _translate_chunk(self, chunk: list[str], source: str, target: str) -> list[str]:
        system = system_prompt(self.cfg.mode, LLM_NAMES[source], LLM_NAMES[target])
        user = json.dumps(chunk, ensure_ascii=False)
        raw = self._chat(system, user)
        parsed = _extract_json_array(raw)
        if parsed is not None and len(parsed) == len(chunk):
            return [str(x) for x in parsed]
        log.warning("LLM 批量返回格式异常，退回逐条翻译")
        out = []
        for text in chunk:  # 逐条回退最长可达 30 次串行请求，必须响应取消
            self._check_cancel()
            out.append(self._translate_single(text, source, target))
        return out

    def _translate_single(self, text: str, source: str, target: str) -> str:
        intro = _MODE_INTROS.get(self.cfg.mode) or _MODE_INTROS["manga"]
        system = (
            intro.format(src=LLM_NAMES[source], tgt=LLM_NAMES[target])
            + "\n3. 只输出译文本身，不要任何其他内容。"
        )
        return self._chat(system, text).strip()

    # ---- 两种接口风格 ----

    def _chat(self, system: str, user: str) -> str:
        base_url, model, api_key = self._require_setup()
        if self._style == "anthropic":
            return self._chat_anthropic(base_url, model, api_key, system, user)
        return self._chat_openai(base_url, model, api_key, system, user)

    def _chat_openai(self, base_url, model, api_key, system, user) -> str:
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": self.cfg.temperature,
        }
        resp = self._request(
            "POST",
            f"{base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=120,
            retries=1,
        )
        try:
            data = resp.json()
            return data["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as e:
            raise TranslateError(f"llm(openai): 响应解析失败 - {e}") from e

    def _chat_anthropic(self, base_url, model, api_key, system, user) -> str:
        # 注意：新版 Claude 模型（Opus 4.7+/Sonnet 5/Fable 5）不接受 temperature 参数，
        # 传了会直接 400，所以这里一律不传采样参数。
        body = {
            "model": model,
            "max_tokens": 8192,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        url = base_url if base_url.endswith("/v1/messages") else f"{base_url}/v1/messages"
        resp = self._request(
            "POST",
            url,
            json=body,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout=120,
            retries=1,
        )
        try:
            data = resp.json()
        except ValueError as e:
            raise TranslateError(f"llm(anthropic): 响应解析失败 - {e}") from e
        if data.get("stop_reason") == "refusal":
            raise TranslateError("llm(anthropic): 请求被模型安全策略拒绝")
        parts = [
            block.get("text", "")
            for block in data.get("content") or []
            if block.get("type") == "text"
        ]
        if not parts:
            raise TranslateError(f"llm(anthropic): 响应中没有文本内容: {data.get('error')}")
        return "".join(parts)


def _extract_json_array(raw: str) -> list | None:
    """从模型输出中稳健地抠出 JSON 数组（容忍 ```json 代码块、前后废话）。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(
            line for line in lines if not line.strip().startswith("```")
        ).strip()
    start = text.find("[")
    if start < 0:
        return None
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                try:
                    result = json.loads(text[start : i + 1])
                    return result if isinstance(result, list) else None
                except ValueError:
                    return None
    return None
