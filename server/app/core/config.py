"""集中配置：pydantic-settings 从 .env / 环境变量读取，启动即校验。

设计原则：
1. 所有密钥、口令、可变参数来自环境变量，源码不出现明文；
2. 非法值启动即失败并给出中文提示（沿用旧 config.py 的校验风格）；
3. 相对路径一律相对项目根目录；磁盘路径唯一来源见 core/paths.py。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """不可变运行配置（字段名对应 ARCHITECTURE.md §12 配置项总表）。"""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- 服务 ----
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    log_level: str = "INFO"
    workers: int = 4
    version: str = "1.0.0"

    # ---- 数据库 ----
    database_url: str = ""
    # 数据目录：环境变量 DATA_DIR（兼容 APP_DATA_DIR 别名）
    data_dir: Path = Field(
        default=PROJECT_ROOT / "data",
        validation_alias=AliasChoices("DATA_DIR", "APP_DATA_DIR"),
    )

    # ---- LLM（OpenAI 兼容 /chat/completions）----
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.0
    llm_max_tokens: int = 2048
    llm_timeout: int = 120

    # ---- 嵌入（空 base_url = 禁用稠密检索）----
    embedding_base_url: str = ""
    embedding_api_key: str = ""
    embedding_model: str = ""
    embedding_batch: int = 64
    embedding_provider: str = "api"   # api | local | null；local = 本地模型离线嵌入
    embedding_model_path: str = ""    # local 模式：本地 sentence-transformers 模型目录

    # ---- 检索 ----
    retrieval_top_k: int = 5
    retrieval_alpha: float = 0.6
    retrieval_score_threshold: float = 0.35
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    rrf_k: int = 60
    rrf_w_sparse: float = 1.0
    rrf_w_dense: float = 1.0
    dense_min_cosine: float = 0.5
    min_df: int = 2
    max_features: int = 400000

    # ---- 切块 ----
    chunk_size: int = 500
    chunk_overlap: int = 75

    # ---- 上传 ----
    max_upload_mb: int = 50
    max_uncompressed_mb: int = 200

    # ---- 安全 ----
    access_token_minutes: int = 30
    refresh_token_days: int = 7
    device_token_days: int = 90
    registration_open: bool = False
    login_max_failures: int = 5
    login_cooldown_minutes: int = 15
    audit_retention_days: int = 90
    ocr_idle_unload_seconds: int = 600

    # ---- 限流（粒度：登录/注册 次每 IP，聊天/上传 次每用户，其余 次每 IP）----
    rate_login: int = 5
    rate_register: int = 3
    rate_chat: int = 20
    rate_upload: int = 30
    rate_general: int = 120

    # ---- 品牌 ----
    brand_name: str = "企业知识库"
    brand_logo_url: str = ""
    theme_color: str = "#0F62FE"
    favicon_url: str = ""

    # ---- CORS（逗号分隔白名单，默认仅同源）----
    cors_origins: str = ""

    # ---- 对话历史轮数 ----
    history_turns: int = 3

    # ---- 重排序（默认关闭）----
    rerank_enabled: bool = False
    rerank_model: str = ""

    # ------------------------------------------------------------------ #
    @property
    def database_url_resolved(self) -> str:
        if self.database_url.strip():
            return self.database_url.strip()
        return f"sqlite:///{(self.data_dir / 'app.db').as_posix()}"

    @property
    def secrets_dir(self) -> Path:
        return self.data_dir / "secrets"

    @property
    def kbs_dir(self) -> Path:
        return self.data_dir / "kbs"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def static_dir(self) -> Path:
        return Path(__file__).resolve().parents[2] / "static"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    # ------------------------------------------------------------------ #
    @field_validator("app_port", "workers", "llm_timeout", "embedding_batch", "retrieval_top_k")
    @classmethod
    def _positive_int(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("必须为正整数")
        return value

    @field_validator("llm_temperature")
    @classmethod
    def _temperature(cls, value: float) -> float:
        if not 0.0 <= value <= 2.0:
            raise ValueError("LLM_TEMPERATURE 必须在 0~2 之间")
        return value

    @field_validator("retrieval_alpha", "retrieval_score_threshold", "dense_min_cosine")
    @classmethod
    def _ratio(cls, value: float) -> float:
        if not 0.0 <= value <= 1.0:
            raise ValueError("必须为 0~1 之间的比例")
        return value

    @field_validator("chunk_size")
    @classmethod
    def _chunk_size(cls, value: int) -> int:
        if not 100 <= value <= 2000:
            raise ValueError("CHUNK_SIZE 必须在 100~2000 之间")
        return value

    @field_validator("chunk_overlap")
    @classmethod
    def _chunk_overlap(cls, value: int) -> int:
        if not 0 <= value <= 1000:
            raise ValueError("CHUNK_OVERLAP 必须在 0~1000 之间")
        return value

    @field_validator("max_upload_mb", "max_uncompressed_mb")
    @classmethod
    def _upload_mb(cls, value: int) -> int:
        if not 1 <= value <= 2048:
            raise ValueError("上传上限必须在 1~2048 之间")
        return value

    @field_validator("access_token_minutes", "refresh_token_days", "device_token_days")
    @classmethod
    def _positive_minutes(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("令牌有效期必须为正整数")
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例配置。"""
    return Settings()


def reset_settings_cache() -> None:
    """仅测试使用：清空缓存以便用新环境变量重建配置。"""
    get_settings.cache_clear()
