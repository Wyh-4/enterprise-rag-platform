# 企业知识库平台（私有化多模态 RAG）

面向企业私有化交付的知识库平台：把公司自己的 PDF / Word / Excel / PPT / 图片等文档变成**可检索、可问答、可审计**的内部知识库。每家公司独立部署、数据完全自持。

## 组成

| 端 | 技术 | 说明 |
|---|---|---|
| 服务端 | FastAPI + SQLite（MySQL 可选） | 多格式入库（含 OCR）、稀疏 BM25 + 稠密向量混合检索、多知识库、JWT + 审计 + 限流 |
| Web 端 | Vue3 + Vite + TypeScript | 聊天、知识库管理、管理面板（用户/统计/审计/设置） |
| 桌面端 | Electron（Windows EXE） | 便携版 / NSIS 安装包，连接任意实例 |
| 部署 | Docker + Caddy | 一键部署、自动 HTTPS（公网域名或内网自签） |

## 快速开始（10 分钟）

```bash
cp .env.example .env          # 零密钥模板；公网域名模式填 SITE_DOMAIN/ACME_EMAIL/LLM_API_KEY
bash install.sh               # 一键构建并启动（幂等，可重复执行）
```

- 内网自签（默认）：访问 `https://localhost`；
- 公网域名（自动 HTTPS）：`.env` 设 `SITE_DOMAIN=kb.example.com`、`LOCAL_HTTPS=acme` 后 `bash run.sh --build`；
- 首个注册账号自动成为管理员；演示数据：`bash deploy/scripts/demo.sh`（通用企业样例，含 5 种格式）。

完整部署手册（含与既有 nginx 共存、离线内网、Windows、备份恢复、故障排查、资源预算）：
**`docs/deploy/DEPLOYMENT.md`**

## 开发与协作

- 接口契约：`docs/api.yaml`；架构：`docs/ARCHITECTURE.md`；安全：`docs/SECURITY.md`；协作规则：`AGENTS.md`
- 服务端测试：`cd server && pytest -q`；Web 构建：`cd web && npm run build`；部署自检：`python deploy/validate_deploy.py`

## 目录

```
server/    FastAPI 服务端（含迁移、测试）
web/       Vue3 Web 端（产物 web/dist 由服务端同源托管）
desktop/   Electron 桌面端（EXE 打包）
deploy/    Docker/Caddy 编排、脚本、样例、共存反代模板
docs/      契约与手册（requirements/architecture/api/security/deploy）
```
