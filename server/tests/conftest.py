"""pytest 全局夹具：测试环境（临时数据目录 + 宽松通用限流）+ TestClient。

环境变量必须在导入 server.app.main 之前设置（模块级 app 在导入时装配）。
"""

from __future__ import annotations

# ---- 导入任何 server 模块前设置测试环境 ----
import atexit
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

_TEST_DATA = Path(tempfile.mkdtemp(prefix="rag-test-"))
atexit.register(lambda: shutil.rmtree(_TEST_DATA, ignore_errors=True))  # 收尾清理（tempfile 残留）
os.environ["APP_DATA_DIR"] = str(_TEST_DATA / "data")
os.environ["DATABASE_URL"] = ""
os.environ["LLM_API_KEY"] = ""
os.environ["EMBEDDING_BASE_URL"] = ""
os.environ["REGISTRATION_OPEN"] = "true"
os.environ["RATE_GENERAL"] = "100000"
os.environ["RATE_LOGIN"] = "100000"
os.environ["RATE_REGISTER"] = "100000"
os.environ["RATE_CHAT"] = "100000"
os.environ["RATE_UPLOAD"] = "100000"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from server.app.core.config import reset_settings_cache  # noqa: E402

reset_settings_cache()

# 全局初始化（含不经过 TestClient lifespan 的单测路径）
from server.app.core.security import ensure_secrets  # noqa: E402
from server.app.db.session import init_engine, run_migrations  # noqa: E402

ensure_secrets()
init_engine()
run_migrations()

from server.app.main import app  # noqa: E402

_counter = {"n": 0}


def unique(prefix: str) -> str:
    _counter["n"] += 1
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def admin(client):
    """会话级管理员账号（每个测试文件共享一次注册）。"""
    resp = client.post(
        "/api/auth/register",
        json={"username": unique("admin"), "password": "AdminPass123"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {"user": data["user"], "tokens": data, "headers": bearer(data["access_token"])}


def bearer(access_token: str) -> dict:
    return {"Authorization": f"Bearer {access_token}"}


def register_user(client, role: str = "member") -> dict:
    """注册一个普通用户并返回带 token 的结构。"""
    resp = client.post(
        "/api/auth/register",
        json={"username": unique("user"), "password": "UserPass123"},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    if role == "admin":
        # 提升为管理员（由 admin 操作）
        raise ValueError("请使用 admin 端点创建管理员")
    return {"user": data["user"], "tokens": data, "headers": bearer(data["access_token"])}


def create_kb(client, headers, name: str | None = None) -> dict:
    resp = client.post(
        "/api/kb",
        json={"name": name or unique("知识库"), "description": "测试知识库"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def wait_until(predicate, timeout: float = 120.0, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def wait_doc_ready(client, headers, kb_id: int, doc_id: int, timeout: float = 180.0) -> dict:
    """轮询文档详情直到 ready/failed；顺带等待知识库索引就绪。"""
    def fetch():
        resp = client.get(f"/api/kb/{kb_id}/docs/{doc_id}", headers=headers)
        if resp.status_code != 200:
            return None
        data = resp.json()
        return data if data["status"] in ("ready", "failed") else None

    doc: dict | None = None

    def check() -> bool:
        nonlocal doc
        doc = fetch()
        return doc is not None

    assert wait_until(check, timeout=timeout), f"文档未在 {timeout}s 内完成：{fetch()}"
    assert doc["status"] == "ready", f"文档入库失败：{doc}"
    return doc


def wait_index_ready(client, headers, kb_id: int, timeout: float = 180.0) -> dict:
    def check() -> bool:
        resp = client.get(f"/api/kb/{kb_id}/rebuild-index", headers=headers)
        if resp.status_code != 200:
            return False
        data = resp.json()
        return data["index_status"] == "ready"

    assert wait_until(check, timeout=timeout), "知识库索引未就绪"
    return client.get(f"/api/kb/{kb_id}/rebuild-index", headers=headers).json()


# --------------------------------------------------------------------------- #
# 样例文件生成器（复用 samples.py，通用企业内容，无历史机构残留）
# --------------------------------------------------------------------------- #

from server.tests.samples import (  # noqa: E402, F401
    ENTERPRISE_TEXT,
    make_csv,
    make_docx,
    make_md,
    make_pdf,
    make_png,
    make_pptx,
    make_scanned_pdf,
    make_txt,
    make_xlsx,
)


def upload_file(client, headers, kb_id: int, filename: str, content: bytes) -> dict:
    resp = client.post(
        f"/api/kb/{kb_id}/docs",
        files={"file": (filename, content)},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def upload_and_wait(client, headers, kb_id: int, filename: str, content: bytes,
                    timeout: float = 180.0) -> dict:
    """上传 → 等待解析与索引就绪 → 返回文档详情。"""
    data = upload_file(client, headers, kb_id, filename, content)
    doc = wait_doc_ready(client, headers, kb_id, data["document"]["id"], timeout=timeout)
    wait_index_ready(client, headers, kb_id, timeout=timeout)
    return doc
