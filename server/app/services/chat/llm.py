"""LLM 客户端（迁移自 rag/llm.py）：requests → httpx 异步；SSE 解析与重试语义保留。

未配置密钥时抛 LLMError（清晰中文提示），上层映射 50201（api.yaml 错误码表）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Sequence

import httpx

from ...core.metrics import get_metrics

logger = logging.getLogger(__name__)

Message = dict[str, str]

NO_KEY_MESSAGE = (
    "未配置 LLM API Key：请在系统设置（管理端 → 系统设置）中填写 LLM 密钥，"
    "或通过环境变量 LLM_API_KEY 注入后重启服务"
)


class LLMError(RuntimeError):
    """调用大模型失败（映射 api.yaml 50201）。"""


class LLMClient:
    """OpenAI 兼容 /chat/completions 客户端（异步 + 流式 SSE）。"""

    def __init__(self, base_url: str, api_key: str, model: str,
                 temperature: float = 0.0, max_tokens: int = 2048,
                 timeout: int = 120, max_retries: int = 2) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.max_retries = max(0, max_retries)

    # ------------------------------------------------------------------ #
    def _payload(self, messages: Sequence[Message], stream: bool) -> dict:
        return {
            "model": self.model,
            "messages": list(messages),
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "stream": stream,
        }

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _require_key(self) -> None:
        if not self.api_key:
            raise LLMError(NO_KEY_MESSAGE)

    async def chat(self, messages: Sequence[Message]) -> str:
        """非流式调用（带重试/超时语义）。"""
        self._require_key()
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 2):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    response = await client.post(
                        f"{self.base_url}/chat/completions",
                        headers=self._headers(),
                        json=self._payload(messages, stream=False),
                    )
                if response.status_code != 200:
                    raise LLMError(
                        f"接口返回 HTTP {response.status_code}：{response.text[:300]}"
                    )
                try:
                    content = response.json()["choices"][0]["message"]["content"]
                except (KeyError, IndexError, TypeError) as exc:
                    raise LLMError(f"接口返回结构异常：{response.text[:300]}") from exc
                if not content or not str(content).strip():
                    raise LLMError("接口返回了空内容")
                return str(content).strip()
            except (httpx.HTTPError, LLMError) as exc:
                last_error = exc
                logger.warning("第 %d 次调用大模型失败：%s", attempt, exc)
                if attempt <= self.max_retries:
                    await asyncio.sleep(min(2.0 * attempt, 5.0))
        raise LLMError(f"调用大模型失败：{last_error}")

    async def chat_stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        """流式调用：按 SSE 逐块产出增量 token（不含重试，重试由调用方决定）。"""
        self._require_key()
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=self._payload(messages, stream=True),
                ) as response:
                    if response.status_code != 200:
                        body = (await response.aread()).decode("utf-8", "replace")
                        raise LLMError(f"接口返回 HTTP {response.status_code}：{body[:300]}")
                    produced = False
                    async for raw in response.aiter_lines():
                        if not raw:
                            continue
                        line = raw.strip()
                        if not line.startswith("data:"):
                            continue  # 兼容 ": keep-alive" 之类的注释行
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
                    if not produced:
                        raise LLMError("流式接口没有返回任何内容")
        except httpx.HTTPError as exc:
            raise LLMError(f"请求大模型失败：{exc}") from exc


_llm: LLMClient | None = None


def get_llm_client() -> LLMClient:
    """进程内单例（设置变更后由 admin 服务重建）。"""
    global _llm
    if _llm is None:
        _llm = build_llm_client()
    return _llm


def build_llm_client() -> LLMClient:
    from ...core.config import get_settings

    settings = get_settings()
    return LLMClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        model=settings.llm_model,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
        timeout=settings.llm_timeout,
    )


def reset_llm_client() -> None:
    global _llm
    _llm = None


def record_llm_metrics(started: float, ok: bool) -> None:
    import time

    metrics = get_metrics()
    metrics.inc("llm_requests_total", {"ok": "true" if ok else "false"})
    metrics.observe("llm_latency_seconds", time.monotonic() - started)
