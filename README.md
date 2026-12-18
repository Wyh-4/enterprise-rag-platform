# 云帆知识中台 · 企业知识库平台

私有化多模态 RAG 知识库平台：把公司自己的 PDF / Word / Excel / PPT / 图片等文档变成**可检索、可问答、可审计**的内部知识库。每家公司独立部署一个实例，数据完全自持、账号体系独立、密钥独立。

> 品牌说明：产品代号「云帆知识中台」，默认品牌名「企业知识库」，均可经环境变量 `BRAND_NAME` 等按公司定制（登录页/侧栏全局生效，见 §6）。

## 1. 产品定位

| 能力 | 说明 |
|---|---|
| 多格式入库 | PDF（文本层/扫描件 OCR 回退）、Word、Excel、PPT、TXT/MD/CSV、PNG/JPG/BMP/TIF/WEBP，共 14 种扩展名；魔数校验 + 压缩炸弹防护 |
| 混合检索 | 稀疏 BM25/TF-IDF + 稠密向量（float16 mmap）加权 RRF 融合；无命中断言、来源引用（文档名/标题路径/页码/摘录） |
| 流式问答 | SSE 打字机输出（meta/delta/sources/done/error），提示词六铁律（仅凭引用作答、无据即明说） |
| 实时进度 | WebSocket 心跳/重连/进度推送（job.progress/doc.status/kb.index/presence），断线 REST 补齐 |
| 多知识库 | 每库 owner/editor/viewer 三级成员权限 × 全局 admin/member 角色矩阵 |
| 安全 | RS256 JWT（首启生成密钥对）、scrypt 口令、设备令牌（90 天/可撤销）、限流滑动窗口、审计日志（CSV 导出）、LLM 密钥 Fernet 静态加密打码、安全响应头 |
| 四端形态 | FastAPI 服务端、Vue3 Web 端、Electron Windows EXE（桌面端）、Docker+Caddy 一键部署 |

## 2. 架构

```
公网/内网
   │ HTTPS 80/443
┌──▼──────────┐   compose 网络    ┌──────────────────────────────┐
│   Caddy     │ ────────────────► │  app 容器（uvicorn, :8000）   │
│ 自动HTTPS   │   反代 /api 与 /   │  FastAPI + web/dist 同源托管   │
│ (ACME/自签) │                   │  SQLite(app.db)/文档/索引/向量  │
└────────────┘                    │  JWT密钥/主密钥(data/secrets/) │
                                  └──────────────┬───────────────┘
                                                 │ ./data 单卷（备份=拷目录）
                                                 ▼
                                     OpenAI 兼容 LLM / 嵌入服务（唯一外部依赖）

桌面端 EXE ──► 本地代理(127.0.0.1 随机端口) ──► https://<实例域名>
                 设备令牌 safeStorage(DPAPI) 加密 · 证书全链指纹 pin
```

- 服务端不直接暴露公网：FastAPI 仅监听容器内 8000，对外只有 Caddy 的 80/443（或共存模式的 127.0.0.1:18000）；
- 数据单卷 `./data/`：SQLite、文档原文件、索引、向量、密钥，停机拷走目录即迁移；
- 契约文档：`docs/api.yaml`（唯一接口契约）、`docs/ARCHITECTURE.md`、`docs/SECURITY.md`、`docs/DATA-MODEL.md`。

## 3. 四端使用

### 3.1 服务端（开发者）

```bash
python -m venv .venv && .venv/Scripts/activate     # Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn server.app.main:app --reload               # http://127.0.0.1:8000/api/health
pytest server/tests -q                             # 162 用例
```

### 3.2 Web 端（浏览器）

访问实例地址（部署后即得），首个注册账号自动成为管理员。主要页面：登录/注册、知识库列表、问答控制台（会话列表+命令条、SSE 流式、引用脚注点击定位）、文档管理（拖拽上传+WS 进度+重建索引）、管理面板（用户/统计监控/审计/系统设置）。

本地开发：`cd web && npm install && npm run dev`（5173，代理 /api 与 /api/ws 到 8000）；构建产物 `web/dist/`（镜像构建时同源托管）。

### 3.3 桌面端（Windows EXE）

- `desktop/release/rag-kb-desktop-setup-1.0.0.exe`（NSIS 安装包，81.8MB）
- `desktop/release/rag-kb-desktop-1.0.0-portable.exe`（便携版，81.6MB）

特性：首启配置服务器地址；登录自动走设备登录（服务端「设备管理」可见可撤销）；真实令牌仅存主进程（safeStorage/DPAPI 加密），渲染端只见一次性占位符；自签服务器展示 SHA-256 指纹、「信任此服务器」仅按指纹 pin（无全局关闭开关）；托盘三态图标+连接状态；断网/重启自动恢复会话。详见 `desktop/README.md`。

### 3.4 部署（Docker + Caddy）

```bash
cp .env.example .env
bash install.sh                 # 一键构建+启动+等健康检查（幂等）
```

- 内网自签（默认）：`https://localhost`（远程服务器用主机名映射，见 `docs/deploy/DEPLOYMENT.md` §2）；
- 公网域名自动 HTTPS：`.env` 设 `SITE_DOMAIN=kb.example.com`、`LOCAL_HTTPS=acme`、`ACME_EMAIL=…` 后 `bash run.sh --build`；
- 与既有 nginx 共存：`deploy/compose.nginx-coexist.override.yaml` + `deploy/nginx/coexist.conf`（子域名反代 127.0.0.1:18000，不占 80/443）；
- Windows：Docker Desktop + `install.bat`；
- 离线内网：`docker save/load` 导出导入镜像；
- 备份/恢复：`bash deploy/scripts/backup.sh` / `restore.sh`（含 secrets，密级提示）；
- demo 一键导入：`bash deploy/scripts/demo.sh`（5 格式样例 + 检索冒烟；`demo.sh 5000` 生成 ≥5000 块载体）。

完整手册：**`docs/deploy/DEPLOYMENT.md`**（13 章：四种场景、共存、备份、资源预算、排障、升级）。

## 4. 一键部署验收（t13 生产实测）

2026-12-18 在真实生产服务器（CentOS 7 + Docker 26.1.4，2GB）完成端到端验收 **34/34 通过**：

- 双容器健康；`/api/health=200`；与既有 nginx/EMQX/slug 服务零干扰；
- 真实 HTTPS 自签链路走通全流程：注册（首用户 admin）→ 建库 → PDF/DOCX/PNG 上传 → WS 进度 4 事件 → 3/3 就绪（OCR 记录 [True,False,True]）→ 检索命中+无命中断言 → SSE 事件序列合规；
- 安全基线实测：401/40301/403/429（第 4 次）/安全头/审计 15 条/密钥打码；
- 内存：稳态 RSS **387.4MB < 800MB 预算**；
- 证据：`e2e/REPORT.md` + `e2e/evidence/t13-01~04.png`。

## 5. 安全说明

- **密钥纪律**：JWT RS256 密钥对与 Fernet 主密钥首启自动生成于 `data/secrets/`（不进镜像、不进 git）；LLM 密钥静态加密存储、接口与日志永不回显明文（管理端打码展示）；令牌只存哈希。
- **鉴权**：access 30 分钟 + refresh 7 天 + 设备令牌 90 天（可撤销）；登录/注册/聊天/上传分级限流；全端点鉴权（health 除外）；越权 403。
- **上传安全**：扩展名白名单 + 魔数一致性 + 压缩炸弹上限 + 路径穿越防护（磁盘路径唯一入口校验）。
- **信道**：全程 HTTPS（公网 Let's Encrypt 自动续期 / 内网 Caddy 内置 CA 自签）；桌面端默认严格证书校验+指纹 pin；Web 端 XSS 面收敛（markdown 不渲染原始 HTML、CSP 兼容无内联脚本）。
- **审计**：登录/上传/删除/改设置等全量落库，可筛选导出 CSV，保留 90 天。
- 完整威胁模型与攻击面清单：`docs/SECURITY.md`。

## 6. 品牌化

`.env` 中 `BRAND_NAME`（默认「企业知识库」）、`BRAND_LOGO_URL`、`THEME_COLOR`、`FAVICON_URL` 经 `/api/system/branding` 下发，登录页/侧栏/标题全局生效。示例：`BRAND_NAME=云帆知识中台`、`THEME_COLOR=#0E7C66`（t16 浏览器实测品牌全量替换成功）。

## 7. FAQ

**Q1：没有公网域名能部署吗？**
能。内网自签模式开箱即用（`https://localhost` 或主机名映射），浏览器证书告警属预期；桌面端可显式信任指纹。

**Q2：2GB 内存的服务器能跑吗？**
能。默认 `WORKERS=1` + `APP_MEMORY_LIMIT=1200m`（图像型 PDF OCR 瞬时峰值实测 818MB）；2GB 服务器建议 `APP_MEMORY_LIMIT=600m`，稳态约 390MB。资源预算见 `docs/deploy/DEPLOYMENT.md` §10。

**Q3：如何让客服直接访问前端路由（/login、/kb/1/docs）？**
已支持 SPA 深链回退：Caddy 与 nginx 共存模板均将非 /api、非静态资源路径回退到 `index.html`，刷新/收藏直链正常。

**Q4：数据怎么备份/迁移？**
停机后拷走 `data/` 与 `.env` 即完整迁移；`deploy/scripts/backup.sh` 一键打包（含 secrets——请按最高密级保管），`restore.sh` 一键恢复。

**Q5：文档上传失败怎么排查？**
格式须在白名单内（pdf/docx/xlsx/pptx/txt/md/csv/png/jpg/bmp/tif/webp）、单文件 ≤ `MAX_UPLOAD_MB`、内容与扩展名一致（魔数校验）；扫描件 OCR 依赖镜像已内置。管理端「任务」页可看失败原因；更多见部署手册 §11。

**Q6：忘记管理员口令怎么办？**
口令只存 scrypt 哈希不可查。恢复：停机 → 备份 `data/` → 删除 `data/app.db` → 重启 → 首个注册账号即新管理员（账号与知识库元数据将重置，文档原文件仍在 `data/kbs/`）。

**Q7：EXE 桌面端如何连接自签服务器？**
设置页输入服务器地址后，桌面端展示证书 SHA-256 指纹，「信任此服务器」后仅对该指纹放行（无全局关闭校验开关）。

**Q8：能用 MySQL 吗？**
默认 SQLite（单文件，单实例推荐）。切 MySQL 8：`.env` 设 `DATABASE_URL=mysql+pymysql://user:pw@host:3306/rag`。

## 8. 目录

```
server/    FastAPI 服务端（core/routers/services/db + tests，162 用例）
web/       Vue3 Web 端（产物 web/dist 由镜像同源托管）
desktop/   Electron 桌面端（NSIS+portable EXE，含代理自测 64/64）
deploy/    Caddy/nginx 反代模板、脚本、样例、共存方案
docs/      契约与手册（api.yaml/ARCHITECTURE/SECURITY/DEPLOYMENT/DEMO/DELIVERABLES）
e2e/       端到端验收证据（REPORT.md + 截图）
```
