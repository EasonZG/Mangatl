from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any, Iterable

import requests

from . import config
from .types import PageData, TextBlock

SYSTEM_PROMPT = """你是专业的日本漫画翻译，把日文翻译成简体中文。

输出必须是一个 JSON 对象，格式：
{"translations":[{"id":"输入中的 id","zh":"简体中文译文"}]}

规则：
1. 每一条输入都必须有且只有一个对应译文，id 原样返回，不合并、不拆分、不遗漏。
2. 保持人物语气、人称、称呼和专有名词一致，参考提供的上下文和术语表。
3. 译文要口语自然、简洁，能放进对话框；拟声词译成简短自然的中文拟声词。
4. 译文必须使用中文标点（，。？！），不要用空格代替标点；原文换行不必保留，按语义组织句子。
5. 不要输出解释、注释、Markdown 代码块或任何 JSON 之外的内容。
"""


class TranslationError(RuntimeError):
    pass


class DeepSeekTranslator:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        thinking_level: str | None = None,
    ) -> None:
        self.api_key = api_key or config.load_api_key()
        self.model = model or config.DEEPSEEK_MODEL
        self.base_url = (base_url or config.DEEPSEEK_BASE_URL).rstrip("/")
        self.timeout = timeout or config.DEEPSEEK_TIMEOUT
        self.thinking_level = thinking_level or config.TEXT_THINKING_LEVEL
        self.session = requests.Session()

    def translate_blocks(
        self,
        blocks: Iterable[TextBlock],
        page_no: int = 0,
        context: list[dict[str, str]] | None = None,
        glossary: list[dict[str, str]] | None = None,
    ) -> dict[str, str]:
        items = [
            {
                "id": block.id,
                "text": block.text.strip(),
                "vertical": bool(block.vertical),
                "kind": block.kind,
            }
            for block in blocks
            if block.text.strip() and not block.manual
        ]
        if not items:
            return {}

        payload = {
            "page": page_no,
            "glossary": glossary or [],
            "context": context or [],
            "items": items,
        }
        messages: list[dict[str, str]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False),
            },
        ]
        max_tokens = max(1024, min(8192, len(items) * 220))

        last_error: Exception | None = None
        for attempt in range(3):
            content = self._chat(messages, max_tokens=max_tokens)
            try:
                mapping = self._parse_response(content, {item["id"] for item in items})
                return mapping
            except TranslationError as exc:
                last_error = exc
                messages = messages + [
                    {"role": "assistant", "content": content},
                    {
                        "role": "user",
                        "content": (
                            f"上一次输出不合格：{exc}。请重新输出完整 JSON，"
                            "translations 必须覆盖所有输入 id 且译文非空。"
                        ),
                    },
                ]
                time.sleep(0.5 * (attempt + 1))
        raise TranslationError(f"DeepSeek 连续返回不合格的翻译结果：{last_error}")

    def translate_page(
        self,
        page: PageData,
        previous_page: PageData | None = None,
        glossary: list[dict[str, str]] | None = None,
        page_no: int = 0,
    ) -> int:
        context: list[dict[str, str]] = []
        if previous_page is not None:
            pairs = [
                {"jp": block.text.strip(), "zh": block.translation.strip()}
                for block in previous_page.blocks
                if block.text.strip() and block.translation.strip()
            ]
            context = pairs[-24:]

        mapping = self.translate_blocks(
            page.blocks,
            page_no=page_no,
            context=context,
            glossary=glossary,
        )
        applied = 0
        for block in page.blocks:
            if block.manual:
                continue
            translated = mapping.get(block.id, "").strip()
            if translated:
                block.translation = translated
                applied += 1

        page.translation_model = self.model
        page.prompt_version = config.PROMPT_VERSION
        page.translated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return applied

    def _chat(self, messages: list[dict[str, str]], max_tokens: int) -> str:
        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.2,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "reasoning_effort": config.reasoning_effort(self.thinking_level),
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self.base_url}/chat/completions"

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = self.session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout,
                )
                if response.status_code == 401:
                    raise TranslationError("DeepSeek 鉴权失败，请检查 API key 是否正确。")
                response.raise_for_status()
                data = response.json()
                return str(data["choices"][0]["message"]["content"])
            except TranslationError:
                raise
            except (requests.RequestException, KeyError, IndexError, ValueError) as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise TranslationError(f"调用 DeepSeek 失败：{last_error}")

    @staticmethod
    def _parse_response(content: str, expected_ids: set[str]) -> dict[str, str]:
        text = content.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
            text = text.strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise TranslationError(f"返回内容不是合法 JSON：{exc}") from exc

        raw_items: Any
        if isinstance(data, dict):
            raw_items = data.get("translations")
        else:
            raw_items = data
        if not isinstance(raw_items, list):
            raise TranslationError("JSON 中缺少 translations 数组")

        mapping: dict[str, str] = {}
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id", "")).strip()
            value = item.get("zh")
            if not item_id or not isinstance(value, str):
                continue
            translated = value.strip()
            if translated:
                mapping[item_id] = translated

        missing = sorted(expected_ids - set(mapping))
        if missing:
            raise TranslationError("缺少这些 id 的译文：" + ", ".join(missing))
        return {item_id: mapping[item_id] for item_id in expected_ids}


def page_needs_translation(page: PageData, model: str | None = None, prompt_version: int | None = None) -> bool:
    model = model or config.DEEPSEEK_MODEL
    prompt_version = config.PROMPT_VERSION if prompt_version is None else prompt_version
    candidates = [block for block in page.blocks if block.text.strip() and not block.manual]
    if not candidates:
        return False
    if any(not block.translation.strip() for block in candidates):
        return True
    return page.translation_model != model or page.prompt_version != prompt_version
