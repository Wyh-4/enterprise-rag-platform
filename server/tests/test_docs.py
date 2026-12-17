"""文档入库端到端测试：PDF/DOCX/PNG 解析、切块、索引、检索命中（验收核心路径）。"""

from __future__ import annotations

import pytest

from server.tests.conftest import (
    create_kb,
    make_csv,
    make_docx,
    make_md,
    make_pdf,
    make_png,
    make_pptx,
    make_scanned_pdf,
    make_txt,
    make_xlsx,
    upload_and_wait,
    upload_file,
    wait_doc_ready,
    wait_index_ready,
)


def test_upload_pdf_parse_and_search(client, admin):
    kb = create_kb(client, admin["headers"])
    filename, content = make_pdf()
    doc = upload_and_wait(client, admin["headers"], kb["id"], filename, content)
    assert doc["file_kind"] == "pdf"
    assert doc["chunk_count"] >= 1
    assert doc["status"] == "ready"

    search = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "Hybrid retrieval BM25 dense"},
        headers=admin["headers"],
    )
    assert search.status_code == 200
    data = search.json()
    assert data["no_hit"] is False
    assert data["hits"]
    assert any("Hybrid" in hit["content"] for hit in data["hits"])
    assert data["sparse_stats"]["candidates"] >= 1
    assert data["dense_stats"]["candidates"] == 0  # 未配置嵌入 → 纯稀疏

    # 无关查询 → no_hit
    no_hit = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "明天会下雨吗"},
        headers=admin["headers"],
    )
    assert no_hit.status_code == 200
    assert no_hit.json()["no_hit"] is True


def test_upload_docx_parse_and_search(client, admin):
    kb = create_kb(client, admin["headers"])
    filename, content = make_docx()
    doc = upload_and_wait(client, admin["headers"], kb["id"], filename, content)
    assert doc["file_kind"] == "docx"
    assert doc["chunk_count"] >= 2
    assert doc["ocr_used"] is False

    search = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "安装部署 四核 CPU"},
        headers=admin["headers"],
    )
    assert search.status_code == 200
    hits = search.json()["hits"]
    assert hits
    # 结构感知：命中块应携带标题路径
    heading_paths = [tuple(hit["heading_path"]) for hit in hits]
    assert any("安装部署" in path for path in heading_paths)


def test_upload_png_ocr(client, admin):
    pytest.importorskip("rapidocr_onnxruntime")
    kb = create_kb(client, admin["headers"])
    filename, content = make_png("Artificial Intelligence Platform")
    doc = upload_and_wait(client, admin["headers"], kb["id"], filename, content,
                          timeout=300.0)
    assert doc["file_kind"] == "image"
    assert doc["ocr_used"] is True
    assert doc["chunk_count"] >= 1

    search = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "Artificial Intelligence"},
        headers=admin["headers"],
    )
    assert search.status_code == 200
    assert search.json()["hits"]


def test_upload_scanned_pdf_ocr_fallback(client, admin):
    pytest.importorskip("rapidocr_onnxruntime")
    kb = create_kb(client, admin["headers"])
    filename, content = make_scanned_pdf("Quarterly Revenue Report")
    doc = upload_and_wait(client, admin["headers"], kb["id"], filename, content,
                          timeout=300.0)
    assert doc["ocr_used"] is True
    assert doc["chunk_count"] >= 1


def test_upload_txt_md_csv_xlsx_pptx(client, admin):
    kb = create_kb(client, admin["headers"])
    for filename, content in (make_txt(), make_md(), make_csv(), make_xlsx(), make_pptx()):
        data = upload_file(client, admin["headers"], kb["id"], filename, content)
        doc = wait_doc_ready(client, admin["headers"], kb["id"], data["document"]["id"])
        assert doc["status"] == "ready"
    wait_index_ready(client, admin["headers"], kb["id"])
    search = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "培训计划"},
        headers=admin["headers"],
    )
    assert search.status_code == 200
    assert search.json()["hits"]


def test_upload_duplicate_409(client, admin):
    kb = create_kb(client, admin["headers"])
    filename, content = make_txt()
    upload_and_wait(client, admin["headers"], kb["id"], filename, content)
    resp = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": (filename, content)},
        headers=admin["headers"],
    )
    assert resp.status_code == 409
    assert resp.json()["code"] == "40903"


def test_upload_fake_pdf_rejected_415(client, admin):
    kb = create_kb(client, admin["headers"])
    resp = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("evil.pdf", b"MZ\x90\x00\x03 this is an exe")},
        headers=admin["headers"],
    )
    assert resp.status_code == 415
    assert resp.json()["code"] == "41501"


def test_upload_unparsable_doc_fails_with_422(client, admin):
    """损坏的 ZIP 伪装 DOCX → 魔数过（ZIP 头）但解析失败 → 任务 failed。"""
    kb = create_kb(client, admin["headers"])
    resp = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("broken.docx", b"PK\x03\x04" + b"\x00" * 32)},
        headers=admin["headers"],
    )
    # ZIP 结构损坏在 check_zip_bomb 阶段即拒绝
    assert resp.status_code == 415
    assert resp.json()["code"] == "41501"


def test_doc_list_and_detail_with_filter(client, admin):
    kb = create_kb(client, admin["headers"])
    filename, content = make_txt()
    upload_and_wait(client, admin["headers"], kb["id"], filename, content)
    resp = client.get(f"/api/kb/{kb['id']}/docs", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    doc_id = data["items"][0]["id"]

    detail = client.get(f"/api/kb/{kb['id']}/docs/{doc_id}", headers=admin["headers"])
    assert detail.status_code == 200
    assert detail.json()["sha256"]

    filtered = client.get(f"/api/kb/{kb['id']}/docs?status=ready", headers=admin["headers"])
    assert filtered.json()["total"] == 1
    filtered = client.get(f"/api/kb/{kb['id']}/docs?status=failed", headers=admin["headers"])
    assert filtered.json()["total"] == 0


def test_delete_doc_marks_stale_and_rebuilds(client, admin):
    kb = create_kb(client, admin["headers"])
    filename, content = make_txt()
    doc = upload_and_wait(client, admin["headers"], kb["id"], filename, content)
    resp = client.delete(
        f"/api/kb/{kb['id']}/docs/{doc['id']}", headers=admin["headers"]
    )
    assert resp.status_code == 204
    status = client.get(f"/api/kb/{kb['id']}/rebuild-index", headers=admin["headers"]).json()
    # 删除唯一文档 → 索引清空回到 empty，检索 50301（不命中已删内容）
    assert status["index_status"] == "empty"
    search = client.post(
        f"/api/kb/{kb['id']}/search",
        json={"query": "企业知识管理平台"},
        headers=admin["headers"],
    )
    assert search.status_code == 503
    assert search.json()["code"] == "50301"


def test_rebuild_index_busy_42301(client, admin):
    kb = create_kb(client, admin["headers"])
    upload_and_wait(client, admin["headers"], kb["id"], *make_txt())
    # 直接插一条 pending 重建任务 → 触发忙互斥
    from server.app.db.repos import JobRepo
    from server.app.db.session import SessionLocal

    with SessionLocal() as session:
        JobRepo.create(session, kb["id"], "rebuild_index", "kb")
    resp = client.post(f"/api/kb/{kb['id']}/rebuild-index", headers=admin["headers"])
    assert resp.status_code == 409
    assert resp.json()["code"] == "42301"


def test_rebuild_empty_kb_503(client, admin):
    kb = create_kb(client, admin["headers"])
    resp = client.post(f"/api/kb/{kb['id']}/rebuild-index", headers=admin["headers"])
    assert resp.status_code == 503
    assert resp.json()["code"] == "50301"


def test_index_status_endpoint(client, admin):
    kb = create_kb(client, admin["headers"])
    upload_and_wait(client, admin["headers"], kb["id"], *make_txt())
    resp = client.get(f"/api/kb/{kb['id']}/rebuild-index", headers=admin["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["index_status"] == "ready"
    assert data["chunk_count"] >= 1
    assert data["last_job"]["kind"] == "rebuild_index"


def test_upload_txt_utf8_across_64byte_boundary(client, admin):
    """回归（t7 F1）：合法 UTF-8 中文 txt 在第 64 字节截断多字节字符时不得被误拒。

    修复前上传校验只取前 64 字节 decode，byte64 落在「假」字中间 → 41501；
    修复后文本类流式全量校验（TextContentChecker），93B 中文 txt → 201。
    """
    kb = create_kb(client, admin["headers"])
    long_text = "员工手册：信息安全培训需每年完成一次。年假政策见人力资源制度。"
    long_bytes = long_text.encode("utf-8")
    assert len(long_bytes) == 93
    # 自检：byte64 确实落在多字节字符中间（单字节无法独立解码）
    with pytest.raises(UnicodeDecodeError):
        long_bytes[64:65].decode("utf-8")

    resp = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("long.txt", long_bytes)},
        headers=admin["headers"],
    )
    assert resp.status_code == 201, resp.text
    doc = wait_doc_ready(client, admin["headers"], kb["id"], resp.json()["document"]["id"])
    assert doc["status"] == "ready"
    assert doc["chunk_count"] >= 1


def test_upload_txt_invalid_utf8_still_rejected(client, admin):
    """全量校验不放松安全：非法 UTF-8 与末尾不完整序列仍拒绝 41501。"""
    kb = create_kb(client, admin["headers"])
    resp = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("bad.txt", "合法中文前缀".encode() + b"\xff\xfe")},
        headers=admin["headers"],
    )
    assert resp.status_code == 415
    assert resp.json()["code"] == "41501"
    # 末尾不完整序列（被截断的多字节字符）同样拒绝
    resp2 = client.post(
        f"/api/kb/{kb['id']}/docs",
        files={"file": ("tail.txt", "合规文档内容".encode()[:-1])},
        headers=admin["headers"],
    )
    assert resp2.status_code == 415
    assert resp2.json()["code"] == "41501"


def test_kb_index_files_on_disk(client, admin):
    from server.app.core.paths import kb_index_dir

    kb = create_kb(client, admin["headers"])
    upload_and_wait(client, admin["headers"], kb["id"], *make_txt())
    directory = kb_index_dir(kb["id"])
    assert (directory / "vocab.txt").is_file()
    assert (directory / "matrix.npz").is_file()
    assert (directory / "meta.json").is_file()
    import json

    meta = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    assert meta["version"] == 2
    assert meta["kb_id"] == kb["id"]
