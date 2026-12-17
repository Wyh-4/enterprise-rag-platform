#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""部署物校验（t6 自检，零第三方依赖）：
  1) .env.example 不含真实密钥；
  2) deploy/、compose.yaml、Dockerfile、.env.example 无学校专属残留（REQ-CLEAN-01）；
  3) compose 语法合法（docker compose config -q，含 nginx 共存覆盖文件叠加）；
  4) Caddyfile 两模式存在且关键指令齐全；
  5) 关键交付物存在（demo 样例、备份恢复脚本、部署手册、共存反代模板）。
退出码 0=全部通过；非 0=存在失败项。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCHOOL_PATTERNS = [
    "xjy_corpus",
    "xjy",
    "西安交通工程",
    "www.xjy.edu.cn",
    "xjy.edu.cn",
]

# 真实密钥特征：任何明显非占位符的密钥形态
REAL_KEY_PATTERNS = [
    r"(?i)\b(sk|key|token|password|secret)\s*=\s*[A-Za-z0-9_\-]{20,}",  # 长随机串
    r"(?i)api[_-]?key\s*=\s*[A-Za-z0-9]{24,}",
    r"(?i)password\s*=\s*(?!your_|changeme|示例|example)[^\s#]{8,}",  # 非占位符口令
]


def fail(msg: str) -> None:
    print(f"[失败] {msg}")
    global FAILED
    FAILED = True


FAILED = False


def check_no_school_residue() -> None:
    targets = [ROOT / "compose.yaml", ROOT / "Dockerfile", ROOT / ".env.example"]
    targets += sorted((ROOT / "deploy").rglob("*"))
    # 排除本校验脚本自身（其内部即为模式清单）与样例生成物
    excluded = {ROOT / "deploy" / "validate_deploy.py"}
    targets = [
        p for p in targets
        if p.is_file() and p not in excluded
        and p.suffix in {".yaml", ".yml", ".sh", ".bat", ".py", ".conf", ".md", ".example", ""}
    ]
    for path in targets:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for pat in SCHOOL_PATTERNS:
            if re.search(pat, text, re.IGNORECASE):
                fail(f"学校专属残留：{path} 命中模式 {pat!r}")
                return
    print("[通过] 部署物无学校专属残留")


def check_env_example_no_secrets() -> None:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    for pat in REAL_KEY_PATTERNS:
        if re.search(pat, text):
            fail(f".env.example 疑似含真实密钥（模式 {pat!r}）")
            return
    if "LLM_API_KEY=" not in text or "SITE_DOMAIN=" not in text:
        fail(".env.example 缺少部署/LLM 关键配置项")
        return
    print("[通过] .env.example 零真实密钥且部署配置项齐全")


def check_compose_valid() -> None:
    for extra in ([], ["-f", "deploy/compose.nginx-coexist.override.yaml"]):
        cmd = ["docker", "compose", "-f", "compose.yaml", *extra, "config", "-q"]
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
        label = "compose.yaml" if not extra else "compose.yaml + nginx-coexist.override"
        if proc.returncode != 0:
            fail(f"compose 校验失败（{label}）：{proc.stderr.strip()[:400]}")
        else:
            print(f"[通过] compose 语法合法（{label}）")


def check_caddyfile() -> None:
    acme = ROOT / "deploy" / "Caddyfile.acme"
    ss = ROOT / "deploy" / "Caddyfile.selfsigned"
    if not acme.is_file() or "reverse_proxy app:8000" not in acme.read_text(encoding="utf-8"):
        fail("Caddyfile.acme 缺失或缺少 reverse_proxy app:8000")
    elif not ss.is_file() or "tls internal" not in ss.read_text(encoding="utf-8"):
        fail("Caddyfile.selfsigned 缺失或缺少 tls internal")
    else:
        print("[通过] Caddyfile 两模式齐全（acme / selfsigned）")


def check_deliverables_exist() -> None:
    required = [
        "docs/deploy/DEPLOYMENT.md",
        "deploy/scripts/backup.sh",
        "deploy/scripts/restore.sh",
        "deploy/scripts/demo.sh",
        "deploy/nginx/coexist.conf",
        "deploy/scripts/nginx-coexist-setup.sh",
        "deploy/samples/README.md",
    ]
    missing = [p for p in required if not (ROOT / p).is_file()]
    if missing:
        fail(f"交付物缺失：{missing}")
    else:
        print("[通过] 关键交付物齐备（手册/备份恢复/demo/共存反代/样例）")


def main() -> int:
    print("=== 部署物校验 deploy/validate_deploy.py ===")
    check_no_school_residue()
    check_env_example_no_secrets()
    check_compose_valid()
    check_caddyfile()
    check_deliverables_exist()
    print("=== 结论 ===")
    if FAILED:
        print("存在失败项，请修复后重跑")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
