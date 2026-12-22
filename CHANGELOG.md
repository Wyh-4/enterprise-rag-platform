# 变更日志（CHANGELOG）

本项目按任务批次迭代。

## [1.2.2] - 2026-12-22

- **修复 DOCX 文本框正文丢失**：`DocxParser` 改为遍历 body 下全部段落（含 `w:txbxContent` 文本框与表格单元格），修复「简历类」docx 上传报「未能从文件中提取到文本」。
- **修复小知识库低频词被裁剪**：稀疏索引块数 < 1000 时不再按 `min_df` 剪词，修复小型知识库检索人名/专有名词无命中；大库仍按 min_df 裁剪。
- **测试**：新增 `server/tests/test_parsers.py`（文本框回归）与词表裁剪回归用例，全部通过。

## [1.2.1] - 2026-12-19

- **品牌 logo 修正**：恢复橙色 `logo.png` 为唯一品牌 logo（README / Web 端 / favicon 统一），彻底删除深色方块 `logo.svg` / `favicon.svg` 及全部引用；部署模板（Caddy/nginx）同步放行 `/logo.png`、`/favicon.png` 静态直通。
- **截图重做**：修复 `.env` 编码导致的界面乱码后，重新截取登录/知识库/文档/监控四张示例图（橙色 logo、无乱码、真实数据）。
- **删除演示动图**：移除 `docs/media/demo.gif` 与 README 演示区。

## [1.2.0] - 2026-12-19

- **稠密向量本地化**：新增 `LocalEmbedder`（sentence-transformers 加载本地模型目录，离线可用、惰性加载纳入内存预算）；`EMBEDDING_PROVIDER=local` + `EMBEDDING_MODEL_PATH` 启用，默认仍走 API/纯稀疏，行为不回归。
- **交叉编码器重排序**：确认 `RERANK_ENABLED`/`RERANK_MODEL` 接线（`CrossEncoderReranker` 惰性加载），补充依赖说明（`sentence-transformers` 可选安装）。
- **评测脚本**：确认 `server/scripts/eval.py`（Recall@K=hit@5、负样本 no-hit、混合≥稀疏回归门禁）可用。
- **macOS / Linux 桌面端**：electron-builder 增加 linux（AppImage/deb）与 mac（dmg/zip）目标；新增 `.github/workflows/build-desktop.yml`（打 tag 触发三平台打包）。

## [1.1.0] - 2026-12-19

- **品牌换标**：新增默认品牌 logo（`web/public/logo.svg`、根 `logo.png`），Web 端在无品牌配置时回退展示内置新 logo，favicon 同步更新。
- **演示素材**：新增演示动画 `docs/media/demo.gif`（12 秒，由 `yunfan-demo.mp4` 转换），README 顶部加入项目 logo 与演示动图。
- **版本号**：web / desktop 包版本升至 1.1.0。

## [1.0.0] - 2026-12-18

首个企业级可交付版本：私有化多模态 RAG 知识库平台四端形态齐备，端到端验收 34/34 通过（生产服务器实测，证据 `e2e/REPORT.md`）。

### 新增

- **服务端（server/）**：FastAPI 多格式入库（PDF 文本层/扫描件 OCR 回退、DOCX 标题路径、XLSX/PPTX/TXT/MD/CSV、图片 OCR 按需加载+空闲 10 分钟卸载）；稀疏 BM25/TF-IDF（mmap+按查询取列）+ 稠密 float16 mmap 加权 RRF 混合检索；SSE 流式问答与来源引用；WS 实时通道（心跳/重连/进度/presence）；JWT RS256 + scrypt + 设备令牌 + 限流 + 审计 + 安全头；/metrics Prometheus 清单；162 测试全绿（commit 5345d4c、38653c4）。
- **Web 端（web/）**：Vue3+TS 企业级界面（问答控制台/文档管理/管理面板），SSE+WS 协议完整实现，品牌化可配置；typecheck/build 零错误（38 文件 dist）。
- **桌面端（desktop/）**：Electron Windows EXE（NSIS 81.8MB + portable 81.6MB）；设备令牌 DPAPI 加密、占位符隔离、证书全链指纹 pin；代理层自测 64/64。
- **部署（deploy/ + compose.yaml + Dockerfile）**：Docker+Caddy 一键部署（公网 ACME 自动 HTTPS / 内网自签按需签发）；国内镜像参数；install/run 幂等脚本；systemd 单元；备份/恢复脚本；nginx 共存反代模式；demo 一键导入与 5 格式样例；部署手册 13 章（commit 50e482d）。
- **集成（t14）**：README 手册化、CHANGELOG、docs/DELIVERABLES.md 交付清单、docs/DEMO.md 演示脚本。

### 修复（t14 集成收尾，来自 t13 生产验收发现）

- **M4 SPA 深链回退**：Caddy 两模板与 nginx 共存模板增加非 /api、非静态资源的 catch-all 回退到 index.html（/login、/kb/1/docs 直链不再 404）。
- **M3 OCR 峰值治理**：默认 `WORKERS=1`（多 worker 并发入库内存翻倍、600/800m 限额实测 OOM）；entrypoint 串行预执行建库迁移，消除多 worker 首启建表竞态；文档化图像型 PDF OCR 瞬时峰值约 818MB、限额建议 1200m（小内存 600m+WORKERS=1）。
- **L1 自签模板注释**：Caddyfile.selfsigned 改为任意主机名 + 按需签发（tls internal on_demand），文档明确 IP 字面量无 SNI 不可用、以主机名（如 kb.example.local）经 hosts/--resolve 访问。
- **M2 桌面令牌回退威胁模型**：docs/SECURITY.md 新增 §11 桌面端 dk- 占位符回退的威胁模型说明（残余风险、防护前提、后续移除计划）。

### 安全

- 零明文密钥入库；data/secrets/ 不进镜像不进 git；接口与日志不回显明文。
- 学校语料与专属代码全量清除（REQ-CLEAN-01）：`git grep` 全仓零命中（docs 清理指引与 .agent-teams 任务说明除外）；76MB 语料文件已删除。

## [0.x] - 2026-12-17 及更早

- f09b57d 仓库初始化（清除学校专属语料与旧构建脚本）；
- 3f7af61 nginx 共存模板（t6 前置准备）；
- 50e482d 一键部署全套（t6）；
- d963f3e 自签模板 :443（随后在 1.0.0 被 on_demand 版本取代）。
