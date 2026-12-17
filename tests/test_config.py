"""配置模块测试：环境变量解析、默认值回退、非法值校验（不读真实 .env）。"""

from __future__ import annotations

import pytest

from rag.config import Settings

ENV_KEYS = [
    "DEEPSEEK_API_KEY",
    "LLM_API_URL",
    "LLM_MODEL",
    "LLM_TEMPERATURE",
    "LLM_MAX_TOKENS",
    "LLM_TIMEOUT",
    "DB_HOST",
    "DB_PORT",
    "DB_USER",
    "DB_PASSWORD",
    "DB_NAME",
    "DB_TABLE",
    "RETRIEVAL_TOP_K",
    "RETRIEVAL_SCORE_THRESHOLD",
    "RETRIEVAL_ALPHA",
    "BM25_K1",
    "BM25_B",
    "INDEX_DIR",
    "MIN_DF",
    "MAX_FEATURES",
    "CHUNK_SIZE",
    "CHUNK_OVERLAP_RATIO",
    "DATA_FILE",
    "USER_DICT",
    "HISTORY_TURNS",
    "SHOW_SOURCES",
    "SESSION_TTL_SECONDS",
    "GRADIO_SERVER_NAME",
    "GRADIO_SERVER_PORT",
    "GRADIO_SHARE",
    "LOG_LEVEL",
]


@pytest.fixture()
def clean_env(monkeypatch):
    """清空所有相关环境变量，避免受本机 .env 影响。"""
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    return None


def _load(tmp_path):
    # 传一个不存在的 env 文件，确保只测试真实环境变量
    return Settings.load(env_file=tmp_path / "none.env")


def test_defaults_are_sane(clean_env, tmp_path):
    settings = _load(tmp_path)
    assert settings.top_k == 4
    assert settings.alpha == 0.6
    assert settings.chunk_size == 600
    assert settings.chunk_overlap == 90  # 600 * 0.15
    assert settings.table_name == "doc_chunks"
    assert settings.db_name == "xjy_rag"
    assert settings.min_df == 2
    assert settings.max_features == 400000
    assert settings.bm25_k1 == 1.5
    assert settings.bm25_b == 0.75
    assert settings.server_name == "127.0.0.1"
    assert settings.server_port == 7860
    assert settings.show_sources is True
    assert settings.session_ttl_seconds == 7 * 24 * 3600
    assert settings.data_file.name == "xjy_corpus.txt"


def test_env_overrides_defaults(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("RETRIEVAL_TOP_K", "7")
    monkeypatch.setenv("CHUNK_SIZE", "500")
    monkeypatch.setenv("CHUNK_OVERLAP_RATIO", "0.1")
    monkeypatch.setenv("GRADIO_SERVER_PORT", "9000")
    monkeypatch.setenv("DB_TABLE", "my_chunks")
    monkeypatch.setenv("INDEX_DIR", "custom_index")
    settings = _load(tmp_path)
    assert settings.top_k == 7
    assert settings.chunk_size == 500
    assert settings.chunk_overlap == 50
    assert settings.server_port == 9000
    assert settings.table_name == "my_chunks"
    assert settings.index_dir.name == "custom_index"


def test_invalid_table_name_is_rejected(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("DB_TABLE", "doc_chunks; DROP TABLE users")
    with pytest.raises(ValueError, match="DB_TABLE"):
        _load(tmp_path)


def test_values_are_clamped_into_range(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("RETRIEVAL_ALPHA", "5")
    monkeypatch.setenv("RETRIEVAL_SCORE_THRESHOLD", "-1")
    monkeypatch.setenv("CHUNK_OVERLAP_RATIO", "0.9")
    monkeypatch.setenv("BM25_B", "3")
    settings = _load(tmp_path)
    assert settings.alpha == 1.0
    assert settings.score_threshold == 0.0
    assert settings.chunk_overlap == settings.chunk_size // 2
    assert settings.bm25_b == 1.0


def test_bad_number_falls_back_to_default(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("RETRIEVAL_TOP_K", "abc")
    monkeypatch.setenv("MIN_DF", "")
    assert _load(tmp_path).top_k == 4
    assert _load(tmp_path).min_df == 2


def test_require_api_key_rejects_placeholder(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "your_api_key_here")
    with pytest.raises(RuntimeError, match="DEEPSEEK_API_KEY"):
        _load(tmp_path).require_api_key()


def test_require_api_key_accepts_real_key(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-0123456789")
    assert _load(tmp_path).require_api_key() == "sk-test-0123456789"


def test_masked_hides_secrets(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-abcdefghijklmnop")
    monkeypatch.setenv("DB_PASSWORD", "supersecret")
    text = str(_load(tmp_path).masked())
    assert "supersecret" not in text
    assert "sk-abcdefghijklmnop" not in text
    assert "***" in text


def test_unreadable_env_file_falls_back_to_environment(clean_env, tmp_path, monkeypatch):
    monkeypatch.setenv("DB_USER", "rag_user")
    assert _load(tmp_path).db_user == "rag_user"
