"""嵌入适配器（seam）：OpenAI 兼容 /embeddings；未配置 → NullEmbedder → 纯稀疏模式。"""

from __future__ import annotations

import logging
import time

import httpx
import numpy as np

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """嵌入服务调用失败。"""


class Embedder:
    """适配器接口：texts → (N, D) float32 矩阵。"""

    enabled: bool = False

    def embed(self, texts: list[str]) -> np.ndarray:  # pragma: no cover - 接口
        raise NotImplementedError

    @property
    def dim(self) -> int:
        return 0

    @property
    def model(self) -> str:
        return ""


class NullEmbedder(Embedder):
    """嵌入服务未配置：构建/检索一律抛清晰错误（纯稀疏模式不受影响）。"""

    enabled = False

    def embed(self, texts: list[str]) -> np.ndarray:
        raise EmbeddingError("嵌入服务未配置（EMBEDDING_BASE_URL 为空），稠密检索已禁用")


class ApiEmbedder(Embedder):
    """OpenAI 兼容 embeddings 接口（批大小 64，自动探测维度）。"""

    enabled = True

    def __init__(self, base_url: str, api_key: str, model: str, batch: int = 64,
                 timeout: int = 60) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model or ""
        self.batch = max(1, int(batch))
        self.timeout = timeout
        self._dim = 0

    @property
    def dim(self) -> int:
        return self._dim

    def _call(self, batch: list[str]) -> np.ndarray:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload = {"model": self.model, "input": batch}
        try:
            response = httpx.post(
                f"{self.base_url}/embeddings",
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"请求嵌入服务失败：{exc}") from exc
        if response.status_code != 200:
            raise EmbeddingError(
                f"嵌入服务返回 HTTP {response.status_code}：{response.text[:300]}"
            )
        try:
            items = sorted(response.json()["data"], key=lambda item: item.get("index", 0))
            vectors = [item["embedding"] for item in items]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingError("嵌入服务返回结构异常") from exc
        if len(vectors) != len(batch):
            raise EmbeddingError("嵌入服务返回数量与请求不一致")
        matrix = np.asarray(vectors, dtype=np.float32)
        self._dim = int(matrix.shape[1])
        return matrix

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dim or 1), dtype=np.float32)
        pieces: list[np.ndarray] = []
        for start in range(0, len(texts), self.batch):
            batch = texts[start : start + self.batch]
            for attempt in range(2):
                try:
                    pieces.append(self._call(batch))
                    break
                except EmbeddingError:
                    if attempt == 0:
                        time.sleep(1.0)
                        continue
                    raise
        return np.vstack(pieces)


class LocalEmbedder(Embedder):
    """本地嵌入（sentence-transformers 加载本地模型目录，离线可用、纳入内存预算）。

    用法：EMBEDDING_PROVIDER=local + EMBEDDING_MODEL_PATH=/path/to/model
    （模型目录可预先下载后拷入内网机器；首次使用时惰性加载，之后常驻内存）。
    """

    enabled = True

    def __init__(self, model_path: str, batch: int = 32) -> None:
        self.model_path = model_path
        self.batch = max(1, int(batch))
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer  # 延迟导入

            logger.info("加载本地嵌入模型：%s", self.model_path)
            self._model = SentenceTransformer(self.model_path)
        return self._model

    @property
    def dim(self) -> int:
        return int(self._load().get_sentence_embedding_dimension())

    @property
    def model(self) -> str:
        return self.model_path

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, 1), dtype=np.float32)
        model = self._load()
        vectors = model.encode(
            texts,
            batch_size=self.batch,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)


_embedder: Embedder | None = None


def get_embedder() -> Embedder:
    """进程内单例（配置变更后由 admin 设置服务重置）。"""
    global _embedder
    if _embedder is None:
        _embedder = build_embedder()
    return _embedder


def build_embedder() -> Embedder:
    from ...core.config import get_settings

    settings = get_settings()
    provider = settings.embedding_provider.strip().lower()
    if provider == "local":
        if not settings.embedding_model_path.strip():
            logger.warning("EMBEDDING_PROVIDER=local 但 EMBEDDING_MODEL_PATH 为空，回退禁用稠密检索")
            return NullEmbedder()
        return LocalEmbedder(settings.embedding_model_path, batch=settings.embedding_batch)
    if provider == "null":
        return NullEmbedder()
    if not settings.embedding_base_url.strip():
        return NullEmbedder()
    return ApiEmbedder(
        base_url=settings.embedding_base_url,
        api_key=settings.embedding_api_key,
        model=settings.embedding_model,
        batch=settings.embedding_batch,
        timeout=settings.llm_timeout,
    )


def reset_embedder() -> None:
    global _embedder
    _embedder = None
