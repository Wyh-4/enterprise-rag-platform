#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""demo 一键导入（REQ-DEMO-D8）：注册演示账号 → 创建知识库 → 上传样例 → 等待索引 → 跑一次检索。
纯标准库实现（无第三方依赖），支持 http/https 与自签证书。
用法（宿主机）：
  BASE_URL=https://localhost python deploy/scripts/demo_import.py [--pad 5000] [--no-verify]
环境变量：BASE_URL（默认 https://localhost）、DEMO_USER/DEMO_PASSWORD（默认 demo / Demo@12345）
"""
from __future__ import annotations

import argparse
import json
import os
import ssl
import sys
import time
import urllib.request
import uuid
from pathlib import Path

BASE_URL = os.environ.get("BASE_URL", "https://localhost").rstrip("/")
DEMO_USER = os.environ.get("DEMO_USER", "demo")
DEMO_PASSWORD = os.environ.get("DEMO_PASSWORD", "Demo@12345")
SAMPLES = Path(__file__).resolve().parents[1] / "samples"

SSL_CONTEXT = ssl.create_default_context()
SSL_CONTEXT.check_hostname = False
SSL_CONTEXT.verify_mode = ssl.CERT_NONE


def request(method: str, path: str, token: str = "", body: bytes | None = None,
            content_type: str | None = None, timeout: int = 30) -> tuple[int, dict | bytes]:
    req = urllib.request.Request(BASE_URL + path, data=body, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    if content_type:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
            data = resp.read()
            try:
                return resp.status, json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                return resp.status, data
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:300]
        return exc.code, {"error": detail}


def multipart_file(field: str, filename: str, data: bytes) -> tuple[bytes, str]:
    boundary = "----ragkbdemo" + uuid.uuid4().hex
    parts = []
    parts.append(f"--{boundary}\r\n".encode())
    parts.append(
        f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'.encode()
    )
    parts.append(b"Content-Type: application/octet-stream\r\n\r\n")
    parts.append(data)
    parts.append(f"\r\n--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def log(msg: str) -> None:
    print(f"[demo] {msg}")


def wait_health() -> bool:
    for _ in range(60):
        status, body = request("GET", "/api/health")
        if status == 200 and isinstance(body, dict) and body.get("status") == "ok":
            return True
        time.sleep(2)
    return False


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pad", type=int, default=0, metavar="N",
                        help="额外生成 N 段填充文本并上传（≥5000 块内存预算实测用，如 --pad 5000）")
    parser.add_argument("--no-verify", action="store_true", help="跳过 https 证书校验（自签模式）")
    args = parser.parse_args()

    log(f"目标：{BASE_URL}")
    if not wait_health():
        log("错误：服务未就绪（/api/health 无响应）。请先 docker compose up -d 并等待健康检查通过")
        return 1

    # 1. 注册（首个用户自动成为管理员；已注册则改为登录）
    status, body = request("POST", "/api/auth/register",
                           body=json.dumps({"username": DEMO_USER, "password": DEMO_PASSWORD}).encode(),
                           content_type="application/json")
    token = ""
    if status in (201, 200) and isinstance(body, dict):
        token = body.get("access_token", "")
        log(f"注册/登录成功：{DEMO_USER}（角色 {body.get('user', {}).get('role', '?')}）")
    else:
        status2, body2 = request("POST", "/api/auth/login",
                                 body=json.dumps({"username": DEMO_USER, "password": DEMO_PASSWORD}).encode(),
                                 content_type="application/json")
        if status2 == 200 and isinstance(body2, dict):
            token = body2.get("access_token", "")
            log(f"账号已存在，登录成功：{DEMO_USER}")
        else:
            log(f"错误：注册与登录均失败（register={status}，login={status2}）")
            return 1
    if not token:
        log("错误：未获得访问令牌")
        return 1

    # 2. 创建知识库（幂等：同名冲突则复用现有库）
    kb_name = "演示知识库"
    status, body = request("POST", "/api/kb", token=token,
                           body=json.dumps({"name": kb_name, "description": "demo 一键导入的示例知识库（通用企业样例）"}).encode(),
                           content_type="application/json")
    kb_id = None
    if status == 201 and isinstance(body, dict):
        kb_id = body.get("id")
        log(f"知识库已创建：{kb_name}（id={kb_id}）")
    else:
        status3, body3 = request("GET", "/api/kb?page=1&page_size=100", token=token)
        if status3 == 200 and isinstance(body3, dict):
            for item in body3.get("items", []):
                if item.get("name") == kb_name:
                    kb_id = item.get("id")
                    log(f"知识库已存在，复用：{kb_name}（id={kb_id}）")
        if kb_id is None:
            log(f"错误：创建知识库失败（HTTP {status}）")
            return 1

    # 3. 上传样例文件（5 种格式：pdf/docx/xlsx/pptx/png）
    sample_files = sorted(SAMPLES.glob("*"))
    sample_files = [p for p in sample_files if p.is_file() and p.suffix.lower() in
                    {".pdf", ".docx", ".xlsx", ".pptx", ".png", ".txt", ".md", ".csv"}]
    uploaded = 0
    for path in sample_files:
        data = path.read_bytes()
        body, ctype = multipart_file("file", path.name, data)
        status, resp = request("POST", f"/api/kb/{kb_id}/docs", token=token, body=body, content_type=ctype)
        if status == 201:
            uploaded += 1
            log(f"已上传：{path.name}")
        else:
            log(f"警告：上传失败（HTTP {status}）：{path.name} {resp if isinstance(resp, str) else ''}")
    log(f"样例上传完成：{uploaded}/{len(sample_files)}")

    # 4. 可选：填充文本（NFR-PER-03 的 ≥5000 块载体）
    if args.pad and args.pad > 0:
        pad_path = SAMPLES.parent / "samples.gen" / "pad.txt"
        if pad_path.is_file():
            data = pad_path.read_bytes()
            body, ctype = multipart_file("file", "pad-demo.txt", data)
            status, resp = request("POST", f"/api/kb/{kb_id}/docs", token=token, body=body, content_type=ctype)
            log(f"填充文本上传：HTTP {status}" + ("" if status == 201 else f" {resp if isinstance(resp, str) else ''}"))
        else:
            log(f"提示：未找到 {pad_path}，先运行 python deploy/scripts/gen_pad.py {args.pad}")

    # 5. 等待索引完成（轮询文档状态，最长 10 分钟）
    log("等待解析与索引完成（首次含 OCR 模型加载可能较慢）…")
    deadline = time.time() + 600
    while time.time() < deadline:
        status, body = request("GET", f"/api/kb/{kb_id}/docs?page=1&page_size=100", token=token)
        if status == 200 and isinstance(body, dict):
            items = body.get("items", [])
            ready = sum(1 for it in items if it.get("status") == "ready")
            failed = sum(1 for it in items if it.get("status") == "failed")
            if failed:
                log(f"警告：{failed} 个文档解析失败（可查看 /admin/jobs 排查）")
            if ready == len(items) and items:
                log(f"索引完成：{ready} 个文档就绪")
                break
        time.sleep(5)
    else:
        log("错误：等待超时（10 分钟），请检查 docker compose logs app")
        return 1

    # 6. 跑一次检索冒烟
    status, body = request("POST", f"/api/kb/{kb_id}/search", token=token,
                           body=json.dumps({"query": "产品支持哪些文档格式"}).encode(),
                           content_type="application/json")
    if status == 200 and isinstance(body, dict):
        hits = len(body.get("results", body.get("hits", [])))
        log(f"检索冒烟通过：命中 {hits} 条（知识库 id={kb_id}）")
    else:
        log(f"检索冒烟失败（HTTP {status}），但不影响导入结论")

    log("完成。打开浏览器登录演示账号即可演示；账号：demo / Demo@12345")
    return 0


if __name__ == "__main__":
    sys.exit(main())
