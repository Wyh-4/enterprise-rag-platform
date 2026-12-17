"""大模型调用封装（OpenAI 兼容的 /chat/completions 接口）。

对应旧版 `cloud_llm()`，改进点：
1. 密钥与地址来自 .env，不再硬编码；
2. 检查 HTTP 状态码与返回结构，错误信息包含接口返回的正文片段；
3. 支持 messages 列表（多轮对话）、超时与重试；
4. 抛出 :class:`LLMError`，由上层决定如何展示给用户。
"""

from __future__ import annotations

import json
import logging
import time
from typing import Iterator, Sequence

import requests

from .config import Settings

logger = logging.getLogger(__name__)

Message = dict[str, str]


class LLMError(RuntimeError):
    """调用大模型失败。"""


class CloudLLMClient:
    """极简 DeepSeek / OpenAI 兼容客户端。"""

    def __init__(self, settings: Settings, max_retries: int = 2) -> None:
        self.settings = settings
        self.max_retries = max(0, max_retries)

    # ------------------------------------------------------------------ #
    def _payload(self, messages: Sequence[Message]) -> dict:
        return {
            "model": self.settings.model_name,
            "messages": list(messages),
            "temperature": self.settings.temperature,
            "max_tokens": self.settings.max_tokens,
            "stream": False,
        }

    def chat(self, messages: Sequence[Message]) -> str:
        """发送对话并返回助手回复文本。"""
        api_key = self.settings.require_api_key()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = self._payload(messages)
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 2):
            try:
                response = requests.post(
                    self.settings.api_url,
                    headers=headers,
                    json=payload,
                    timeout=self.settings.request_timeout,
                )
                if response.status_code != 200:
                    raise LLMError(
                        f"接口返回 HTTP {response.status_code}：{response.text[:300]}"
                    )
                data = response.json()
                try:
                    content = data["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError) as exc:
                    raise LLMError(f"接口返回结构异常：{str(data)[:300]}") from exc
                if not content or not str(content).strip():
                    raise LLMError("接口返回了空内容")
                return str(content).strip()
            except (requests.RequestException, LLMError) as exc:
                last_error = exc
                logger.warning("第 %d 次调用大模型失败：%s", attempt, exc)
                if attempt <= self.max_retries:
                    time.sleep(min(2.0 * attempt, 5.0))

        raise LLMError(f"调用大模型失败：{last_error}")

    # ------------------------------------------------------------------ #
    def chat_stream(self, messages: Sequence[Message]) -> Iterator[str]:
        """流式版本：按 SSE 逐块产出增量文本（不含重试，重试由调用方决定）。

        与 :meth:`chat` 的区别只在 ``stream: True`` 与解析方式：
        OpenAI 兼容接口每行形如 ``data: {"choices":[{"delta":{"content":"…"}}]}``，
        以 ``data: [DONE]`` 结束。
        """
        api_key = self.settings.require_api_key()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        payload = self._payload(messages)
        payload["stream"] = True

        try:
            response = requests.post(
                self.settings.api_url,
                headers=headers,
                json=payload,
                timeout=self.settings.request_timeout,
                stream=True,
            )
        except requests.RequestException as exc:
            raise LLMError(f"请求大模型失败：{exc}") from exc

        if response.status_code != 200:
            detail = response.text[:300]
            raise LLMError(f"接口返回 HTTP {response.status_code}：{detail}")

        produced = False
        try:
            for raw in response.iter_lines(decode_unicode=True):
                if not raw:
                    continue
                line = raw.strip()
                if not line.startswith("data:"):
                    continue                      # 兼容 ": keep-alive" 之类的注释行
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    logger.warning("无法解析的流式分片：%s", data[:120])
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    produced = True
                    yield str(piece)
        finally:
            response.close()

        if not produced:
            raise LLMError("流式接口没有返回任何内容")

    # ------------------------------------------------------------------ #
    def ping(self) -> str:
        """自检用的最小请求，返回模型回复。"""
        return self.chat([{"role": "user", "content": "回复两个字：正常"}])
