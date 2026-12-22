<div align="center">

<img src="logo.png" width="96" alt="云帆知识中台 logo" />

# 云帆知识中台 · Yunfan Knowledge Platform

**私有化 · 多模态 · RAG 知识库平台** — 把公司的 PDF / Word / Excel / PPT / 图片，变成**可检索、可问答、可审计**的内部知识库。

**Self-hosted, multimodal RAG knowledge base.** Turn your company's PDF / Word / Excel / PPT / images into a searchable, answerable, auditable internal knowledge base — one instance per company, data fully self-owned.

<a href="#-核心亮点"><img src="https://img.shields.io/badge/Status-可交付%20v1.2.2-success" /></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" /></a>
<img src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white" />
<img src="https://img.shields.io/badge/FastAPI-✓-009688?logo=fastapi&logoColor=white" />
<img src="https://img.shields.io/badge/Vue-3-42b883?logo=vue.js&logoColor=white" />
<img src="https://img.shields.io/badge/Electron-✓-47848F?logo=electron&logoColor=white" />
<img src="https://img.shields.io/badge/Node-24-339933?logo=node.js&logoColor=white" />
<img src="https://img.shields.io/badge/Docker-✓-2496ED?logo=docker&logoColor=white" />
<br/>
<img src="https://img.shields.io/badge/tests-162%20passed-brightgreen" />
<img src="https://img.shields.io/badge/E2E-34%2F34-brightgreen" />
<img src="https://img.shields.io/badge/内存-387MB%2F2GB-important" />
<img src="https://img.shields.io/badge/PRs-welcome-brightgreen" />

</div>

---

## 🌐 English Overview

**Yunfan** is a **private, multimodal Retrieval-Augmented Generation (RAG) knowledge-base platform** for enterprises. Deploy **one instance per company** and let every team search and ask questions over their own documents — with full data ownership, per-instance accounts, and encrypted channels.

- **Ingest everything**: PDF (text + OCR for scanned pages), Word, Excel, PPT, TXT/Markdown/CSV, and images (OCR) — 14 file extensions, magic-byte validation, zip-bomb protection.
- **Retrieve smart**: hybrid sparse BM25/TF-IDF + dense vectors (float16, mmap) with weighted RRF fusion, no-hit assertion (anti-hallucination), and cited sources.
- **Answer with citations**: streaming SSE output, footnote-style citations, optional reranker.
- **Ship three clients**: FastAPI server · Vue 3 web UI · Electron Windows EXE.
- **Secure by default**: RS256 JWT, scrypt passwords, device tokens, rate limiting, audit log, encrypted LLM keys, full HTTPS.
- **Memory-friendly**: ~387 MB steady RSS on a 2 GB VPS (5,500 chunks ≈ 171 MB).
- **Deploy in one command**: Docker Compose + Caddy (auto HTTPS for domains, self-signed for intranet).

---

## ✨ 核心亮点

| | | |
|---|---|---|
| 📄 **多格式入库** | PDF（扫描件 OCR 回退）、Word（含文本框/表格正文）、Excel、PPT、TXT/MD/CSV、PNG/JPG/BMP/TIF/WEBP | 魔数校验 + 压缩炸弹/像素炸弹防护 |
| 🔍 **混合检索** | 稀疏 BM25/TF-IDF（mmap、按查询取列打分）+ 稠密向量（float16）加权 **RRF 融合** | 无命中断言、来源引用（文档/标题路径/页码/摘录） |
| 💬 **流式问答** | SSE 打字机输出，提示词「仅凭引用作答」六铁律 | 反幻觉：无据即明说，不编造 |
| ⚡ **实时进度** | WebSocket 心跳/重连/进度推送，断线 REST 补齐 | 上传→解析→OCR→建索引全程可见 |
| 🗂️ **多知识库** | 每库 owner/editor/viewer 三级成员权限 × 全局 admin 角色 | 首注册即管理员 |
| 🔐 **安全** | RS256 JWT、scrypt、设备令牌(90 天/可撤销)、限流、审计、密钥 Fernet 加密打码、HTTPS | 全程信道加密 |
| 🖥️ **三端交付** | FastAPI 服务端 · Vue3 Web 端 · Electron Windows EXE | 每公司独立部署 |
| 📦 **一键部署** | Docker Compose + Caddy（公网自动 HTTPS / 内网自签），nginx 共存模式，备份恢复 | 2GB 服务器即可跑 |
| 🎨 **品牌化** | 名称 / Logo / 主色 / favicon 经 `/branding` 下发，全局生效 | 每家公司可换标 |

---

## 🖼️ 界面截图

<p align="center">
  <img src="docs/images/screenshot-login.png" width="45%" alt="登录页" />
  <img src="docs/images/screenshot-kb.png" width="45%" alt="知识库列表" />
  <img src="docs/images/screenshot-docs.png" width="45%" alt="文档管理与实时进度" />
  <img src="docs/images/screenshot-stats.png" width="45%" alt="监控面板" />
</p>

> 企业级克制视觉：中性灰阶 + 单一品牌主色，信息密度优先，无「AI 助手风」拟人化（设计系统见 `docs/UI-STYLE.md`）。

---

## 🏗️ 架构

```
                     公网 / 内网
                         │ HTTPS (80/443)
                 ┌───────▼────────┐   compose 网络   ┌─────────────────────────────┐
 桌面端 EXE ───► │     Caddy      │ ───────────────► │   app 容器（uvicorn :8000）  │
  本地代理        │  自动 HTTPS     │  反代 /api 与 /  │   FastAPI + web/dist 同源托管 │
 (DPAPI+指纹pin)  │ (ACME / 自签)  │                  │   SQLite / 文档 / 索引 / 向量 │
                 └────────────────┘                  │   JWT 密钥 / 主密钥(secrets)  │
                                                     └──────────────┬──────────────┘
                                                                    │ ./data 单卷（备份=拷目录）
                                                                    ▼
                                            OpenAI 兼容 LLM / 嵌入服务（唯一外部依赖）
```

- **不直接暴露公网**：FastAPI 仅监听容器内 8000，对外只有 Caddy 的 80/443（或共存模式 127.0.0.1:18000）。
- **数据单卷** `./data/`：SQLite + 文档原文件 + 索引 + 向量 + 密钥，停机拷目录即迁移。
- **契约先行**：`docs/api.yaml`（唯一接口契约）、`docs/ARCHITECTURE.md`、`docs/SECURITY.md`。

---

## 🚀 快速开始

### 一键部署（推荐）

```bash
cp .env.example .env        # 填入 LLM_API_URL / LLM_API_KEY（OpenAI 兼容）
bash install.sh             # 构建 + 启动 + 等健康检查（幂等）
# 内网自签：https://localhost
# 公网域名：.env 设 SITE_DOMAIN=kb.example.com LOCAL_HTTPS=acme ACME_EMAIL=you@mail.com 后 bash run.sh --build
# 已有 nginx：docker compose -f compose.yaml -f deploy/compose.nginx-coexist.override.yaml up -d
#            （app 只绑 127.0.0.1:18000，由现有 nginx 反代，见 docs/deploy/DEPLOYMENT.md §4）
```

访问实例地址 → 首个注册账号自动成为**管理员** → 建知识库 → 上传文档 → 开始问答。

### 服务端开发

```bash
python -m venv .venv && .venv/Scripts/activate   # Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn server.app.main:app --reload             # http://127.0.0.1:8000/api/health
pytest server/tests -q                           # 162 用例
```

### Web 端开发

```bash
cd web && npm install && npm run dev             # 5173，代理 /api 与 /api/ws 到 8000
```

### 桌面端（Windows EXE）

下载 `desktop/release/` 下的 **NSIS 安装包** 或 **便携版**；首启配置服务器地址，登录自动走设备登录，令牌经 DPAPI 加密、证书指纹 pin。

---

## 📊 实测数据

| 指标 | 数值 |
|---|---|
| 后端测试 | **162/162**（含 OCR / WS 并发 / SSE / 安全攻击 / 公式一致性） |
| 自检 | selftest **31/31**、桌面端 proxy **64/64** |
| 端到端（生产服务器实测） | **34/34** |
| 内存 | 5,500 块 **171 MB**；生产稳态 **387 MB**（2 GB 服务器，预算 800 MB） |
| 部署 | CentOS 7 + Docker 26，双容器 healthy，与既有 nginx/EMQX 零干扰 |

> 完整证据：`端到端验收报告（本地留档）`。

---

## 🔐 安全

- **密钥纪律**：JWT 密钥对与 Fernet 主密钥首启自动生成于 `data/secrets/`（不进镜像/不进 git）；LLM 密钥静态加密、接口与日志永不回显明文；令牌只存哈希。
- **鉴权**：access 30min + refresh 7d + 设备令牌 90d（可撤销）；登录/注册/聊天/上传分级限流；全端点鉴权。
- **上传安全**：扩展名白名单 + 魔数一致 + 压缩炸弹上限 + 路径穿越双层防护。
- **信道**：全程 HTTPS（公网 Let's Encrypt 自动续期 / 内网 Caddy 自签）；桌面端严格证书校验 + 指纹 pin；Web 端 XSS 面收敛。
- **审计**：登录/上传/删除/改设置全量落库，可导出 CSV，保留 90 天。

完整威胁模型：`docs/SECURITY.md`。

---

## 🗺️ Roadmap

- [x] 多格式入库 + OCR + 混合检索 + 流式问答
- [x] 多知识库 + 角色权限 + 审计 + 限流
- [x] Web 端 + Windows EXE + Docker 一键部署
- [x] 稠密向量本地化（`EMBEDDING_PROVIDER=local` 内置 embedding，离线可用）
- [x] Cross-Encoder 重排序（`RERANK_ENABLED=true` 精排提升命中率）
- [x] 评测脚本（Recall@K / 负样本 no-hit，`server/scripts/eval.py`）
- [x] macOS / Linux 桌面端（electron-builder 多平台 + GitHub Actions CI）
- [ ] 忠实度评测（LLM-as-judge：答案是否忠于引用来源）
- [ ] 多语言（i18n）

---

## 📖 文档

| 文档 | 说明 |
|---|---|
| `docs/ARCHITECTURE.md` | 四层架构、模块 seam、迁移改造 |
| `docs/api.yaml` | OpenAPI 接口契约（33 路径） |
| `docs/SECURITY.md` | 威胁模型与攻击面 |
| `docs/deploy/DEPLOYMENT.md` | 部署手册（13 章：四种场景/共存/备份/排障） |
| `docs/DEMO.md` | 十分钟演示脚本 |
| `docs/DELIVERABLES.md` | 交付清单与验收证据 |

---

## 🤝 贡献与交流

欢迎 Issue / PR。提交前请先读 `AGENTS.md`（协作与契约约定）与 `docs/` 契约；领域术语以 `GLOSSARY.md` 为准。

---

## 📄 License

[MIT](./LICENSE) © 2026 Wyh-4 — 可自由商用、自托管、二次开发。
