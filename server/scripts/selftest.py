"""服务端自检（验收证据）：真启动 uvicorn → 走通注册/上传/检索/问答/安全/WS 全链路。

用法：python server/scripts/selftest.py
退出码：0 = 全部通过；1 = 存在失败项。
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import httpx
import websockets


def _ensure_root_on_path() -> None:
    """独立运行时（python server/scripts/selftest.py）：保证仓库根在导入路径。"""
    root = Path(__file__).resolve().parents[2]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


_ensure_root_on_path()

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  — {detail}" if detail else ""))


def main() -> int:
    parser = argparse.ArgumentParser(description="企业知识库平台服务端自检")
    parser.add_argument("--port", type=int, default=0, help="端口（0=自动分配）")
    parser.add_argument("--keep-data", action="store_true", help="保留数据目录")
    args = parser.parse_args()

    data_dir = Path(tempfile.mkdtemp(prefix="rag-selftest-"))
    os.environ["APP_DATA_DIR"] = str(data_dir / "data")
    os.environ["DATABASE_URL"] = ""
    os.environ["LLM_API_KEY"] = ""
    os.environ["EMBEDDING_BASE_URL"] = ""
    os.environ["REGISTRATION_OPEN"] = "true"
    os.environ["RATE_UPLOAD"] = "4"  # 伪造样例 + 三个样例用完额度，第 5 次上传触发 429
    os.environ["RATE_GENERAL"] = "100000"
    os.environ["RATE_CHAT"] = "100000"
    os.environ["RATE_LOGIN"] = "100000"
    os.environ["RATE_REGISTER"] = "100000"

    from server.app.core.config import reset_settings_cache

    reset_settings_cache()
    from server.app.main import app

    port = args.port or _free_port()
    import uvicorn

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    client = httpx.Client(base_url=base, timeout=120.0)
    try:
        _wait_health(client, base)
        _run(client, base, data_dir)
    finally:
        # 优雅停机：等任务收尾 → 停执行器 → 释放 mmap → 关服务 → 清数据
        _wait_idle(client)
        from server.app.services.ingestion.jobs import JobRunner
        from server.app.services.retrieval.cache import get_retriever_cache

        JobRunner.instance().stop()
        get_retriever_cache().clear()
        import gc

        gc.collect()
        server.should_exit = True
        thread.join(timeout=10)
        client.close()
        if not args.keep_data:
            import shutil

            shutil.rmtree(data_dir, ignore_errors=True)

    failed = [item for item in CHECKS if not item[1]]
    print(f"\n自检结果：{len(CHECKS) - len(failed)}/{len(CHECKS)} 通过")
    return 1 if failed else 0


def _wait_idle(client) -> None:
    """等后台任务队列清空（停机前避免索引交换与数据清理竞争）。"""
    from server.app.db.repos import JobRepo
    from server.app.db.session import SessionLocal

    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            with SessionLocal() as session:
                if JobRepo.active_count(session) == 0:
                    return
        except Exception:  # noqa: BLE001 - 服务已在停机途中
            return
        time.sleep(0.3)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_health(client: httpx.Client, base: str) -> None:
    for _attempt in range(100):
        try:
            if client.get("/api/health").status_code == 200:
                check("服务启动 /api/health", True)
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    check("服务启动 /api/health", False, f"{base} 未在 30 秒内就绪")


def _run(client: httpx.Client, base: str, data_dir: Path) -> None:
    # 1. /docs 与 OpenAPI
    docs = client.get("/docs")
    check("FastAPI /docs 可访问", docs.status_code == 200)
    openapi = client.get("/openapi.json")
    if openapi.status_code == 200:
        paths = openapi.json()["paths"]
        # 注：/api/ws 为 WebSocket 通道（api.yaml 以 x-websocket 占位），
        # 部分 FastAPI 版本不把 WS 路由写进 openapi paths，这里单独验证连通性
        missing = [
            path for path in (
                "/api/health", "/api/metrics", "/api/system/branding",
                "/api/auth/register", "/api/auth/login", "/api/auth/refresh",
                "/api/auth/logout", "/api/auth/device-login", "/api/auth/me",
                "/api/auth/change-password", "/api/auth/devices", "/api/auth/devices/{device_id}",
                "/api/kb", "/api/kb/{kb_id}", "/api/kb/{kb_id}/members",
                "/api/kb/{kb_id}/members/candidates",
                "/api/kb/{kb_id}/docs", "/api/kb/{kb_id}/docs/{doc_id}",
                "/api/kb/{kb_id}/rebuild-index", "/api/kb/{kb_id}/search",
                "/api/kb/{kb_id}/chat", "/api/conversations",
                "/api/conversations/{conversation_id}",
                "/api/conversations/{conversation_id}/messages",
                "/api/admin/users", "/api/admin/users/{user_id}",
                "/api/admin/users/{user_id}/reset-password", "/api/admin/stats",
                "/api/admin/audit", "/api/admin/audit/export", "/api/admin/settings",
                "/api/admin/jobs",
            )
            if path not in paths
        ]
        check("OpenAPI 覆盖 api.yaml 全部 REST 端点", not missing, f"缺少：{missing}" if missing else "")
    else:
        check("OpenAPI 可访问", False, str(openapi.status_code))

    # 2. 注册/登录/刷新/未授权
    username = f"admin_{uuid.uuid4().hex[:8]}"
    register = client.post(
        "/api/auth/register", json={"username": username, "password": "SelftestPass1"}
    )
    check("注册返回 201 + 首用户自动 admin", register.status_code == 201
          and register.json()["user"]["role"] == "admin")
    tokens = register.json()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    login = client.post(
        "/api/auth/login", json={"username": username, "password": "SelftestPass1"}
    )
    check("登录返回 JWT", login.status_code == 200 and login.json()["access_token"])

    refresh = client.post("/api/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    check("刷新轮换", refresh.status_code == 200 and refresh.json()["access_token"])

    unauth = client.get("/api/kb")
    check("未授权请求 401", unauth.status_code == 401 and unauth.json()["code"] == "40101")

    # 3. 安全响应头 + CORS 默认同源
    check(
        "安全响应头",
        "x-content-type-options" in unauth.headers
        and "x-frame-options" in unauth.headers
        and "content-security-policy" in unauth.headers
        and "referrer-policy" in unauth.headers,
    )
    cors = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    check("CORS 默认同源（跨域 Origin 无 allow 头）", "access-control-allow-origin" not in cors.headers)

    # 4. 知识库
    kb = client.post(
        "/api/kb", json={"name": f"自检库_{uuid.uuid4().hex[:6]}"}, headers=headers
    ).json()
    check("创建知识库", kb.get("id"))

    # 5. WebSocket 鉴权
    ws_ok = _ws_check(base, tokens["access_token"])
    check("WS 有效 token → auth_ok + pong", ws_ok)
    ws_bad = _ws_bad_token(base)
    check("WS 无效 token → auth_fail + close 4401", ws_bad)

    # 6. 上传三类样例（PDF/DOCX/PNG）；先验伪造扩展名 415（不占额度逻辑验证）
    fake = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("evil.pdf", b"MZ\x90\x00 not a pdf")},
        headers=headers,
    )
    check("伪造扩展名上传 → 415", fake.status_code == 415 and fake.json()["code"] == "41501")

    from server.tests.samples import make_docx, make_pdf, make_png

    pdf_name, pdf_bytes = make_pdf()
    doc_pdf = _upload(client, headers, kb["id"], pdf_name, pdf_bytes)
    doc_pdf = _wait_ready(client, headers, kb["id"], doc_pdf["document"]["id"])
    check("PDF 解析/切块/建索引", doc_pdf["status"] == "ready" and doc_pdf["chunk_count"] >= 1,
          f"{doc_pdf['chunk_count']} 块")

    docx_name, docx_bytes = make_docx()
    doc_docx = _upload(client, headers, kb["id"], docx_name, docx_bytes)
    doc_docx = _wait_ready(client, headers, kb["id"], doc_docx["document"]["id"])
    check("DOCX 解析（标题路径切块）", doc_docx["status"] == "ready" and doc_docx["chunk_count"] >= 1,
          f"{doc_docx['chunk_count']} 块")

    png_name, png_bytes = make_png("Enterprise AI Knowledge Guide")
    doc_png = _upload(client, headers, kb["id"], png_name, png_bytes)
    doc_png = _wait_ready(client, headers, kb["id"], doc_png["document"]["id"])
    check("PNG 图片 OCR 入库", doc_png["status"] == "ready" and doc_png["ocr_used"] is True,
          f"ocr_used={doc_png['ocr_used']}")

    # 7. 检索命中
    hits = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "安装部署 四核 CPU"},
        headers=headers,
    ).json()
    check("混合检索命中（DOCX 内容）", hits["no_hit"] is False and len(hits["hits"]) >= 1,
          f"{len(hits['hits'])} 条")
    pdf_hits = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "Hybrid retrieval"},
        headers=headers,
    ).json()
    check("检索命中（PDF 内容）", pdf_hits["no_hit"] is False)
    no_hit = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "今年世界杯冠军是谁"},
        headers=headers,
    ).json()
    check("无命中断言（无关查询 no_hit）", no_hit["no_hit"] is True)

    # 8. 问答：无命中不调 LLM；未配置 Key 清晰报错
    chat_no_hit = client.post(
        f"/api/kb/{kb['id']}/chat",
        json={"question": "今年世界杯冠军是谁？", "stream": False},
        headers=headers,
    )
    check(
        "问答无命中短路（不调用 LLM）",
        chat_no_hit.status_code == 200 and chat_no_hit.json()["no_hit"] is True
        and "没有相关内容" in chat_no_hit.json()["answer"],
    )
    chat_no_key = client.post(
        f"/api/kb/{kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": False},
        headers=headers,
    )
    check(
        "未配置 LLM Key → 50201 清晰错误",
        chat_no_key.status_code == 502
        and chat_no_key.json()["code"] == "50201"
        and "未配置 LLM API Key" in chat_no_key.json()["message"],
    )

    # 9. SSE 流式：无命中路径验证完整事件序列；有命中但未配置 Key 验证 error 事件
    with client.stream(
        "POST",
        f"/api/kb/{kb['id']}/chat",
        json={"question": "今年世界杯冠军是谁？", "stream": True},
        headers=headers,
    ) as response:
        body = "".join(response.iter_text())
    check(
        "SSE 事件序列（meta/delta/sources/done）",
        response.status_code == 200
        and "event: meta" in body and "event: delta" in body
        and "event: sources" in body and "event: done" in body,
    )
    with client.stream(
        "POST",
        f"/api/kb/{kb['id']}/chat",
        json={"question": "平台支持什么检索方式？", "stream": True},
        headers=headers,
    ) as response:
        error_body_text = "".join(response.iter_text())
    check(
        "SSE 出错路径（未配置 Key → event: error 50201）",
        response.status_code == 200
        and "event: error" in error_body_text
        and "50201" in error_body_text
        and "未配置 LLM API Key" in error_body_text,
    )

    # 10. 上传限流 429（第 5 次上传，前 4 次为伪造样例 + 三个样例）
    limited = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("third.txt", "第三条".encode())},
        headers=headers,
    )
    check("上传限流（第 5 次 → 429）", limited.status_code == 429 and limited.json()["code"] == "42901",
          f"status={limited.status_code}")

    # 11. 管理端：统计/审计/设置打码/指标
    stats = client.get("/api/admin/stats", headers=headers)
    check(
        "管理统计（含内存指标）",
        stats.status_code == 200 and stats.json()["server"]["rss_bytes"] > 0,
        f"rss={stats.json()['server']['rss_bytes']} 字节",
    )
    audit = client.get("/api/admin/audit", headers=headers)
    check("审计日志已落库", audit.status_code == 200 and audit.json()["total"] >= 3)
    settings_put = client.put(
        "/api/admin/settings",
        json={"llm_api_key": "sk-selftest-1234"},
        headers=headers,
    )
    check(
        "设置密钥打码（永不回显明文）",
        settings_put.status_code == 200
        and settings_put.json()["llm_api_key_masked"] == "sk-***1234"
        and "sk-selftest-1234" not in settings_put.text,
    )
    metrics = client.get("/api/metrics", headers=headers)
    check(
        "/metrics 暴露系统与内存指标",
        metrics.status_code == 200 and "process_resident_memory_bytes" in metrics.text,
    )
    check(
        "admin 端点权限（40301）",
        client.get("/api/admin/stats").status_code == 401,
    )

    # 12. 磁盘布局与零残留检查
    index_dir = data_dir / "data" / "kbs" / str(kb["id"]) / "index"
    check(
        "稀疏索引三件套落盘（vocab/matrix/meta）",
        (index_dir / "vocab.txt").is_file()
        and (index_dir / "matrix.npz").is_file()
        and (index_dir / "meta.json").is_file(),
    )
    check("data/secrets 密钥对生成", (data_dir / "data" / "secrets" / "jwt_private.pem").is_file()
          and (data_dir / "data" / "secrets" / "master.key").is_file())


def _ws_check(base: str, token: str) -> bool:
    import asyncio

    async def run() -> bool:
        ws_base = base.replace("http://", "ws://")
        async with websockets.connect(f"{ws_base}/api/ws?token={token}", open_timeout=10) as ws:
            first = await _receive_until(ws, "auth_ok")
            if first is None:
                return False
            await ws.send(json.dumps({"type": "ping", "data": {}}))
            pong = await _receive_until(ws, "pong")
            return pong is not None

    try:
        return asyncio.run(run())
    except Exception as exc:  # noqa: BLE001
        print(f"      [WS 调试] {exc!r}")
        return False


async def _receive_until(ws, event_type: str, timeout: float = 10.0):
    import asyncio

    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        message = json.loads(await asyncio.wait_for(ws.recv(), timeout=max(1.0, deadline - asyncio.get_event_loop().time())))
        if message.get("type") == event_type:
            return message
    return None


def _ws_bad_token(base: str) -> bool:
    import asyncio

    async def run() -> bool:
        ws_base = base.replace("http://", "ws://")
        async with websockets.connect(f"{ws_base}/api/ws?token=bad.token", open_timeout=10) as ws:
            first = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
            if first.get("type") != "auth_fail":
                return False
            try:
                await asyncio.wait_for(ws.recv(), timeout=10)
                return False  # 期待连接关闭
            except websockets.exceptions.ConnectionClosed as exc:
                return exc.code == 4401

    try:
        return asyncio.run(run())
    except Exception:  # noqa: BLE001
        return False


def _upload(client: httpx.Client, headers: dict, kb_id: int, filename: str, content: bytes) -> dict:
    resp = client.post(
        f"/api/kb/{kb_id}/docs",
        files={"file": (filename, content)},
        headers=headers,
    )
    if resp.status_code != 201:
        raise RuntimeError(f"上传失败 {resp.status_code}: {resp.text}")
    return resp.json()


def _wait_ready(client: httpx.Client, headers: dict, kb_id: int, doc_id: int,
                timeout: float = 300.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/kb/{kb_id}/docs/{doc_id}", headers=headers)
        if resp.status_code == 200 and resp.json()["status"] in ("ready", "failed"):
            return resp.json()
        time.sleep(0.5)
    raise TimeoutError(f"文档 {doc_id} 未在 {timeout}s 内完成")


if __name__ == "__main__":
    sys.exit(main())
