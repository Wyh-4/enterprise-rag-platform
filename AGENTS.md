# AGENTS.md — 团队协作指南

本仓库由多代理团队并行开发（服务端 t3 / Web t4 / 桌面 t5 / 部署 t6 / 测试 t7 / 评审 t10+）。本文件是协作规则；领域词汇一律以 `GLOSSARY.md` 为准，需求与验收以 `docs/` 契约为准。

## 契约文档索引（先读后写）

实现任何功能前，先读对应契约；发现契约歧义时**不得私改语义**——在任务输出中记录「契约歧义 + 建议」，由 reviewer 裁决。

| 你在做什么 | 必读契约 | 触发词 |
|---|---|---|
| 任何接口/数据字段设计 | `docs/api.yaml`（唯一接口契约）、`docs/DATA-MODEL.md`（唯一模型契约） | 端点、字段、错误码 |
| 服务端模块划分、索引/检索实现、旧代码迁移 | `docs/ARCHITECTURE.md`（模块接口与 seam、迁移表 §10） | 模块、seam、迁移 |
| 鉴权、口令、上传校验、密钥、审计、限流 | `docs/SECURITY.md` | 安全、令牌、上传、审计 |
| 检索融合、切块、提示词、评测 | `docs/QUALITY.md` | 融合、切块、提示词、评测 |
| WebSocket 消息、心跳、重连 | `docs/WS-PROTOCOL.md` | WS、心跳、重连、进度推送 |
| 需求编号、演示点、验收口径 | `docs/REQUIREMENTS.md` | 需求、验收、演示 |

## 硬性红线（违反即评审失败）

1. **零学校内容**：任何文案、示例、提示词、README、测试夹具使用通用企业场景；学校机构名与学校域名全仓零命中；旧文件名 `xjy_corpus.txt` 只允许出现在 docs/ 的清理指引与任务说明里（REQ-CLEAN-01/02 是 t13 门禁，清理完成后源码、部署产物、界面中该引用一并消失）。
2. **内存预算**：稀疏索引与向量 mmap 加载（不整载）、向量 float16、OCR 按需加载/空闲 10 分钟卸载、入库全程流式；5,000 块知识库进程 RSS ≤ 800MB，以 `/api/metrics` 的 `process_resident_memory_bytes` 采样验收（NFR-PER-03）。
3. **REST 是事实来源**：SSE/WS 只做通知与流式输出，不承载状态；重连后状态一律 REST 补齐（WS-PROTOCOL.md §2）。
4. **契约先行**：端点、字段、错误码先改 `docs/api.yaml` / `docs/DATA-MODEL.md`，代码后行；不得在代码里发明契约外字段。
5. **密钥纪律**：令牌只存哈希、LLM 密钥静态加密、接口与日志永不回显明文；`data/secrets/` 不进镜像层、不进 git（SECURITY.md §9）。

## 文件所有权（每任务只改自己的目录）

| 目录 | 所有者 | 备注 |
|---|---|---|
| `server/` | t3 | 迁移完成时同时删除旧产物：`rag/`、`index/`、`sql/`、`scripts/`、`docker/entrypoint.sh`；根 `app.py` 不删除，改造为轻量 uvicorn 启动 shim（验证命令依赖，ARCHITECTURE.md §10.1 清单） |
| `web/` | t4 | 唯一产物 `web/dist/`；本地 dev 端口 5173，代理 `/api` 与 `/api/ws` 到 8000 |
| `desktop/` | t5 | 构建时拷入 `web/dist`；EXE 配置在 `desktop/build.config.json` |
| `deploy/` | t6 | 重写 `Dockerfile`/`compose.yaml` 时清除残留的 `xjy_corpus.txt` 引用（已知：Dockerfile 第 37 行、compose.yaml）；demo 样例统一放 `deploy/samples/` |
| `docs/`、`GLOSSARY.md` | 契约（t2 归档，reviewer 把关变更） | 任何人可提变更建议，不得直接改 |
| `tests/`（旧） | t3 迁移至 `server/tests/` 后删除 | 旧测试中的公式对照用例保留 |

## 技术栈锁定

Python 3.13（服务端）、Node 24 + npm（Web/桌面）、Electron（桌面）、Docker + Caddy（部署）、SQLite 默认 + MySQL 8 可选。超出此范围的新依赖先提 ADR 建议（docs/adr/）。

## 质量门控流程

需求（t2）→ 实现（t3/t4/t5/t6）→ 验证（t7/t8/t9/t13）→ 评审（t10/t11/t12）→ 集成（t14）。实现任务完成时必须提交：变更文件清单、验收标准逐条证据、命令输出（测试/构建）。评审依据：契约文档 + `docs/REQUIREMENTS.md` 第 15 节交付判定。

## 自检命令（各任务提交前必跑）

- 服务端：`cd server && pytest -q`（含 §SECURITY 第 12 节的攻击用例）、内存采样脚本；
- Web：`cd web && npm run build`（dist 产出且零 TS 错误）；
- 桌面：`cd desktop && node scripts/build-exe.mjs --dir`（产出可执行目录冒烟）；
- 部署：`docker compose config` 校验 + `docs/REQUIREMENTS.md` REQ-DEMO-D6 走通。

## 约定速查

- 所有文档与代码注释中文；术语用 GLOSSARY.md（写「文本块」不写「分片」，写「知识库」不写「语料库」）。
- 时间一律 UTC 存储、ISO-8601 输出；ID 一律整数自增；磁盘文件名只用服务端生成的 uuid。
- 错误响应统一 `ErrorEnvelope {code, message, detail}`，错误码表在 api.yaml 顶部，新增码先改契约。
