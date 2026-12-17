"""集中配置：从项目根目录的 .env 读取环境变量。

设计原则：
1. 所有密钥、数据库口令、可变参数都来自环境变量，源码中不出现明文；
2. 已存在的真实环境变量优先级高于 .env（便于容器/CI 覆盖）；
3. 缺失关键配置时给出可执行的中文提示，而不是抛出难以理解的异常。
"""

from __future__ import annotations

import logging
import os
import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = PROJECT_ROOT / ".env"
SQL_DIR = PROJECT_ROOT / "sql"
SCHEMA_FILE = SQL_DIR / "schema.sql"
DATA_DIR = PROJECT_ROOT / "data"

# 表名只允许字母、数字、下划线，防止拼接 DDL 时被注入
_TABLE_NAME_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")

logger = logging.getLogger(__name__)


def load_env(env_file: Path | None = None) -> None:
    """加载 .env；未安装 python-dotenv 时退化为简易解析。"""
    path = env_file or ENV_FILE
    try:
        from dotenv import load_dotenv
    except ImportError:  # 依赖尚未安装时的兜底
        load_dotenv = None

    if load_dotenv is not None:
        load_dotenv(path, override=False)
        return

    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _str(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def _int(name: str, default: int) -> int:
    raw = _str(name, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("环境变量 %s=%r 不是整数，已回退为 %s", name, raw, default)
        return default


def _float(name: str, default: float) -> float:
    raw = _str(name, "")
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("环境变量 %s=%r 不是数字，已回退为 %s", name, raw, default)
        return default


def _bool(name: str, default: bool) -> bool:
    raw = _str(name, "").lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "y", "on"}


def _resolve_path(raw: str, default: Path) -> Path:
    """相对路径一律相对项目根目录。"""
    path = Path(raw).expanduser() if raw else default
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


@dataclass(frozen=True)
class Settings:
    """不可变的运行配置，由 :meth:`load` 从环境变量构建。"""

    # 大模型
    api_key: str
    api_url: str
    model_name: str
    temperature: float
    max_tokens: int
    request_timeout: int

    # 数据库
    db_host: str
    db_port: int
    db_user: str
    db_password: str
    db_name: str
    table_name: str

    # 检索
    top_k: int
    score_threshold: float
    alpha: float
    bm25_k1: float
    bm25_b: float
    index_dir: Path
    min_df: int
    max_features: int

    # 时效偏好：检索时优先取最近 N 年的资料（0 = 关闭）
    recent_years: int

    # 分块与语料
    chunk_size: int
    chunk_overlap: int
    data_file: Path
    source_name: str
    user_dict: Path

    # 界面与其它
    history_turns: int
    show_sources: bool
    session_ttl_seconds: int
    server_name: str
    server_port: int
    share: bool
    log_level: str
    project_root: Path = PROJECT_ROOT

    # ------------------------------------------------------------------ #
    @classmethod
    def load(cls, env_file: Path | None = None) -> "Settings":
        load_env(env_file)

        chunk_size = max(100, _int("CHUNK_SIZE", 600))
        overlap_ratio = min(max(_float("CHUNK_OVERLAP_RATIO", 0.15), 0.0), 0.5)
        overlap = int(chunk_size * overlap_ratio)

        table_name = _str("DB_TABLE", "doc_chunks")
        if not _TABLE_NAME_RE.match(table_name):
            raise ValueError(
                f"DB_TABLE={table_name!r} 非法：只能包含字母、数字、下划线（1~64 位）"
            )

        data_file = _resolve_path(_str("DATA_FILE", "xjy_corpus.txt"), PROJECT_ROOT / "xjy_corpus.txt")

        return cls(
            api_key=_str("DEEPSEEK_API_KEY"),
            api_url=_str("LLM_API_URL", "https://api.deepseek.com/v1/chat/completions"),
            model_name=_str("LLM_MODEL", "deepseek-chat"),
            temperature=min(max(_float("LLM_TEMPERATURE", 0.0), 0.0), 2.0),
            max_tokens=max(64, _int("LLM_MAX_TOKENS", 1024)),
            request_timeout=max(10, _int("LLM_TIMEOUT", 120)),
            db_host=_str("DB_HOST", "localhost"),
            db_port=_int("DB_PORT", 3306),
            db_user=_str("DB_USER", "root"),
            db_password=_str("DB_PASSWORD"),
            db_name=_str("DB_NAME", "xjy_rag"),
            table_name=table_name,
            top_k=max(1, _int("RETRIEVAL_TOP_K", 4)),
            score_threshold=min(max(_float("RETRIEVAL_SCORE_THRESHOLD", 0.35), 0.0), 1.0),
            alpha=min(max(_float("RETRIEVAL_ALPHA", 0.6), 0.0), 1.0),
            bm25_k1=max(0.0, _float("BM25_K1", 1.5)),
            bm25_b=min(max(_float("BM25_B", 0.75), 0.0), 1.0),
            index_dir=_resolve_path(_str("INDEX_DIR", "index"), PROJECT_ROOT / "index"),
            min_df=max(1, _int("MIN_DF", 2)),
            max_features=max(1000, _int("MAX_FEATURES", 400000)),
            recent_years=min(max(_int("RECENT_YEARS", 2), 0), 10),
            chunk_size=chunk_size,
            chunk_overlap=overlap,
            data_file=data_file,
            source_name=data_file.name,
            user_dict=_resolve_path(_str("USER_DICT", "data/userdict.txt"), DATA_DIR / "userdict.txt"),
            history_turns=max(0, _int("HISTORY_TURNS", 3)),
            show_sources=_bool("SHOW_SOURCES", True),
            session_ttl_seconds=max(60, _int("SESSION_TTL_SECONDS", 7 * 24 * 60 * 60)),
            server_name=_str("GRADIO_SERVER_NAME", "127.0.0.1"),
            server_port=_int("GRADIO_SERVER_PORT", 7860),
            share=_bool("GRADIO_SHARE", False),
            log_level=_str("LOG_LEVEL", "INFO").upper(),
        )

    # ------------------------------------------------------------------ #
    def masked(self) -> dict[str, object]:
        """用于日志/自检的安全视图（密钥打码）。"""
        key = self.api_key
        masked_key = f"{key[:6]}***{key[-4:]}" if len(key) > 12 else ("未配置" if not key else "***")
        return {
            "大模型": {
                "api_key": masked_key,
                "api_url": self.api_url,
                "model": self.model_name,
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
            },
            "数据库": {
                "host": self.db_host,
                "port": self.db_port,
                "user": self.db_user,
                "password": "***" if self.db_password else "未配置",
                "database": self.db_name,
                "table": self.table_name,
            },
            "检索": {
                "top_k": self.top_k,
                "score_threshold": self.score_threshold,
                "alpha(BM25权重)": self.alpha,
                "bm25_k1": self.bm25_k1,
                "bm25_b": self.bm25_b,
                "index_dir": str(self.index_dir),
                "min_df": self.min_df,
                "max_features": self.max_features,
            },
            "分块": {
                "chunk_size": self.chunk_size,
                "chunk_overlap": self.chunk_overlap,
                "data_file": str(self.data_file),
            },
            "界面": {
                "server": f"{self.server_name}:{self.server_port}",
                "share": self.share,
                "history_turns": self.history_turns,
                "show_sources": self.show_sources,
                "session_ttl_days": round(self.session_ttl_seconds / 86400, 2),
            },
        }

    def require_api_key(self) -> str:
        """校验 API Key，缺失时给出可执行的中文提示。"""
        if not self.api_key or self.api_key.strip() in {
            "",
            "your_api_key_here",
            "更换为个人的api",
        }:
            raise RuntimeError(
                "未配置 DEEPSEEK_API_KEY。\n"
                f"请打开 {ENV_FILE}，把 DEEPSEEK_API_KEY 改成你在平台申请的真实密钥；\n"
                "若还没有 .env 文件，可执行 `copy .env.example .env`（Windows）"
                " 或 `cp .env.example .env`（Linux/macOS）后填写。"
            )
        return self.api_key


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """进程内单例配置。"""
    return Settings.load()


def setup_logging(level: str | None = None) -> None:
    """统一的日志初始化（时间 - 级别 - 模块 - 内容）。"""
    # 输出被重定向到文件/管道时用 UTF-8，避免中文日志在 Windows 上乱码；
    # 直接输出到控制台时保持终端自身编码（配合 *.bat 里的 chcp 65001）。
    try:
        if not sys.stderr.isatty():  # type: ignore[union-attr]
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):  # pragma: no cover - 极老版本或已关闭的流
        pass

    settings_level = (level or _str("LOG_LEVEL", "INFO")).upper()
    logging.basicConfig(
        level=getattr(logging, settings_level, logging.INFO),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        force=True,
    )
    # 降低第三方库的噪声
    for noisy in ("httpx", "httpcore", "urllib3", "asyncio", "gradio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
