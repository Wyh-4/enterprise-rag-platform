# 部署手册（DEPLOYMENT.md）

企业知识库平台交付部署指南。目标：任意公司在自有服务器上，从拿到代码到可登录使用 ≤ 10 分钟。

**目录**

1. [总体架构与前置要求](#1-总体架构与前置要求)
2. [快速开始：内网自签模式（默认）](#2-快速开始内网自签模式默认)
3. [公网域名部署（自动 HTTPS）](#3-公网域名部署自动-https)
4. [与既有 nginx 共存（反代模式）](#4-与既有-nginx-共存反代模式)
5. [Windows 一键部署](#5-windows-一键部署)
6. [离线内网部署（无外网主机）](#6-离线内网部署无外网主机)
7. [demo 一键导入与演示](#7-demo-一键导入与演示)
8. [备份与恢复 / 迁移](#8-备份与恢复--迁移)
9. [systemd 开机自启](#9-systemd-开机自启)
10. [资源预算与机型建议](#10-资源预算与机型建议)
11. [常见故障排查](#11-常见故障排查)
12. [升级与版本管理](#12-升级与版本管理)
13. [部署物清单](#13-部署物清单)

---

## 1. 总体架构与前置要求

```
公网/内网 ──80/443──► [ caddy 容器 ] ──compose 网络──► [ app 容器 :8000 ]
                         │ 自动 HTTPS（ACME 或自签）       │ FastAPI + web/dist 同源托管
                         └── 仅映射 80/443，app 不对外    └── ./data 卷（SQLite/文档/索引/密钥）
```

- **前置要求**：Docker 24+（含 compose 插件）；1 核 2GB 内存 / 10GB 磁盘起跑（详见 [§10 资源预算](#10-资源预算与机型建议)）。
- **默认安全姿态**：HTTPS 全程启用；app 容器不发布任何宿主机端口；首个注册用户自动成为管理员；`.env` 全部零密钥。
- **数据位置**：实例全部状态在 `./data/`（单卷迁移，见 §8）。

## 2. 快速开始：内网自签模式（默认）

无域名、纯内网环境（局域网演示、离线机房）用自签模式：

```bash
cp .env.example .env            # 无需改动即可跑（可填 LLM_API_KEY）
bash install.sh                 # 自动 docker compose up -d --build 并等健康检查
```

访问 `https://localhost`（本机）。浏览器提示证书不受信任属预期：

- **Chrome/Edge**：地址栏「高级」→「继续前往」；
- **服务器证书根**（如需批量信任）：Caddy 内置 CA 根证书在 caddy_data 卷内，用
  `docker compose exec caddy cat /data/caddy/pki/authorities/local/root.crt` 导出后导入系统受信任根。

> 自签模式按需为任意主机名签发证书（tls internal on_demand）。注意：**IP 字面量无 SNI 不可用**，
> 请用主机名访问——本机 `localhost`；远程服务器给 IP 起个别名（如 `kb.example.local`），
> 在 hosts 文件映射，或 curl 用 `--resolve kb.example.local:<HTTPS端口>:<服务器IP>`。
> 公网正式环境请用 §3。

## 3. 公网域名部署（自动 HTTPS）

1. 域名 DNS 解析 A 记录指向本机公网 IP（如 `kb.example.com → 1.2.3.4`）；
2. 确认防火墙/安全组放行 **80 与 443** 入站；
3. 编辑 `.env`：

   ```ini
   SITE_DOMAIN=kb.example.com
   LOCAL_HTTPS=acme
   ACME_EMAIL=you@example.com        # 证书到期提醒
   LLM_API_KEY=你的密钥
   ```

4. `bash install.sh` —— Caddy 自动向 Let's Encrypt 申请证书（HTTP-01 校验）并自动续期；
5. 访问 `https://kb.example.com`，完成。

> 证书默认由 Caddy 自动续期（90 天证书、到期前自动换新），无需人工操作；换新失败会在 Caddy 日志留痕（§11-7）。
> SPA 深链（`/login`、`/kb/1/docs` 等前端路由直链）由 Caddy 统一回退到 `index.html`，可直接收藏/刷新。

## 4. 与既有 nginx 共存（反代模式）

场景：服务器已运行 nginx 托管其它站点（本项目的生产验证服务器即此场景），平台**不抢占 80/443**：

```
既有 nginx（80/443，证书复用既有域名证书）
   └── kb.example.com（或其它子域名）──► 127.0.0.1:18000 ──► app 容器 :8000
```

**铁律**（生产服务器操作规范）：只新增独立 conf 与独立容器端口；绝不修改既有站点配置；改任何 nginx 配置前先备份，`nginx -t` 通过才 reload。

步骤：

1. 停止 caddy（共存模式 TLS 由宿主 nginx 终结，不占 80/443）并启动 app（仅绑本机 18000）：

   ```bash
   docker compose stop caddy && docker compose rm -f caddy
   docker compose -f compose.yaml -f deploy/compose.nginx-coexist.override.yaml up -d --build
   # 切回独立部署模式：docker compose -f compose.yaml -f deploy/compose.nginx-coexist.override.yaml down && docker compose up -d
   ```

2. 部署反代配置（幂等脚本，含证书签发与自动回滚）：

   ```bash
   # 服务器需已装 acme.sh；HTTP-01 校验目录为既有站点的 webroot
   KB_DOMAIN=kb.example.com ACME_EMAIL=you@example.com \
       bash deploy/scripts/nginx-coexist-setup.sh
   ```

   脚本行为：写临时 HTTP conf（仅 ACME 校验）→ reload → `acme.sh --webroot` 签 EC-384 证书
   → 生成正式 `kb.example.com.conf`（443 反代 127.0.0.1:18000，含 `/api/ws` 升级与 SSE 长超时）
   → 备份 `.bak.<时间戳>` → `nginx -t` 通过才 reload → 失败自动回滚。

3. 验收：`curl -I https://kb.example.com/` 返回 200；既有站点（example.com、1000 端口站）不受影响。

模板与说明：

- 反代配置模板：`deploy/nginx/coexist.conf`（含 WS 升级、SSE 关闭缓冲 300s 超时、50MB 上传、安全头、SPA 深链回退到 index.html）；
- 内存治理：override 文件内置 `127.0.0.1:18000:8000` 绑定与 600m 内存上限（配合 `WORKERS=1`）；
- 证书续期：挂到既有 acme.sh cron，续期后自动 `nginx -t && reload`。

## 5. Windows 一键部署

前置：Windows 10/11 + Docker Desktop（WSL2 后端）已安装并启动。

```bat
copy .env.example .env
install.bat        :: 自动构建、启动、等待健康检查（幂等，可重复执行）
```

访问 `https://localhost`（自签提示同 §2）。公网域名模式：编辑 `.env` 的 `SITE_DOMAIN/LOCAL_HTTPS=acme/ACME_EMAIL` 后重跑 `run.bat`。

> Windows 上 `./data` 卷为本地目录，备份直接复制该目录即可（§8 的脚本在 Git Bash/WSL 中同样可用）。

## 6. 离线内网部署（无外网主机）

内网主机完全无外网时：

1. 在**有外网**的机器上构建并导出镜像：

   ```bash
   docker compose build app
   docker pull caddy:2.8-alpine
   docker save ragkb-app:latest caddy:2.8-alpine | gzip > ragkb-images.tar.gz
   ```

   连同仓库目录（含 `deploy/`、`.env.example`、`install.sh`）一起拷贝进内网（U 盘/内网文件服务器）。

2. 在内网主机导入并启动：

   ```bash
   gunzip -c ragkb-images.tar.gz | docker load
   cp .env.example .env
   bash install.sh          # 自签模式，无需任何外网依赖
   ```

3. 注意：内网模式 LLM 与嵌入服务需指向内网可达的兼容接口（`LLM_BASE_URL`/`EMBEDDING_BASE_URL`）；留空嵌入则自动纯稀疏检索（BM25），问答能力依赖 LLM 接口。

## 7. demo 一键导入与演示

```bash
bash deploy/scripts/demo.sh          # 基础样例：PDF/Word/Excel/PPT/图片 5 种格式 + 检索冒烟
bash deploy/scripts/demo.sh 5000     # 额外生成 5000 段填充文本并导入（≥5000 块，NFR-PER-03 实测载体）
```

流程：注册演示账号（demo / Demo@12345，首个账号自动成为管理员）→ 创建「演示知识库」→ 上传样例 →
等待解析索引完成 → 跑一次检索冒烟。样例全部为通用企业内容，零学校内容；详见 `deploy/samples/README.md`。

## 8. 备份与恢复 / 迁移

```bash
bash deploy/scripts/backup.sh                # 产出 backups/ragkb-backup-<时间戳>.tar.gz（data/ + .env）
bash deploy/scripts/restore.sh <备份文件>    # 停容器 → 现有数据改名备份 → 解包 → 启动
```

- 备份包含 `data/secrets/`（JWT 密钥对 + 主密钥）与 `.env`，**请按最高密级保管**（SECURITY.md §9）；
- 迁移实例 = 停机 → 拷走 `data/` 与 `.env` → 新机恢复（§8 脚本）；
- 建议纳入 crontab 每日备份：`0 3 * * * cd /opt/ragkb && bash deploy/scripts/backup.sh /backup/ragkb`。

## 9. systemd 开机自启

```bash
cp deploy/systemd/ragkb.service /etc/systemd/system/
# 编辑文件中的 WorkingDirectory 为实际仓库路径（如 /opt/ragkb）
systemctl daemon-reload && systemctl enable --now ragkb
```

容器内 `restart: unless-stopped` 与 systemd 形成双保险。

## 10. 资源预算与机型建议

| 规模 | 推荐机型 | 说明 |
|---|---|---|
| 最小（演示） | 1 核 / 2GB / 10GB | 5k 块内；OCR 按需加载、空闲 10 分钟自动卸载；默认 `WORKERS=1`、`APP_MEMORY_LIMIT=600m` |
| 标准（部门级） | 2 核 / 4GB / 50GB | 数万块；向量 float16 mmap；`WORKERS=2~4`、`APP_MEMORY_LIMIT=1200m`（默认） |
| 较大 | 4 核 / 8GB+ / 200GB+ | 30k 块量级预计 RSS ≤ 1.5GB |

- **内存预算**（NFR-PER-03）：默认配置 5,000 块知识库进程 RSS ≤ 800MB。手段：稀疏索引与稠密向量 mmap 加载（不整载）、float16 量化、OCR 按需加载与空闲卸载、入库全程流式。验收采样 `/api/metrics` 的 `process_resident_memory_bytes`。生产实测（t13）：demo 知识库稳态 RSS 387.4MB。
- **OCR 内存峰值**：OCR 模型按 worker 进程惰性加载（空闲 10 分钟自动卸载）；图像型 PDF 逐页渲染 OCR 时瞬时峰值实测约 **818MB**（t13 生产实测，600m/800m 限额下 cgroup OOM）。因此默认 `WORKERS=1`（单进程串行入库，峰值有界）；多 worker 并发处理含图文档时内存近似翻倍。2GB 小内存服务器（含 nginx 共存场景）用 `WORKERS=1` + `APP_MEMORY_LIMIT=600m`；内存充裕（4GB+）再调 `WORKERS=2~4` + 1200m（默认）。
- **CPU**：检索在 CPU 上完成；`APP_CPU_LIMIT=2.0` 可调。
- **磁盘**：文档原文件 + SQLite + 索引 + 向量。5k 块样例约数百 MB；定期用 §8 备份目录做空间治理。

## 11. 常见故障排查

1. **`docker compose up` 报拉取镜像超时（国内网络）**
   在 `.env` 设置国内镜像参数后重试：
   ```ini
   PYTHON_IMAGE=docker.1panel.live/library/python:3.13-slim
   CADDY_IMAGE=docker.1panel.live/library/caddy:2.8-alpine
   PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
   ```
   并 `bash install.sh --build` 强制重建。

2. **80/443 端口被占用**（如已有 nginx）→ 改用 [§4 共存模式](#4-与既有-nginx-共存反代模式)；或改 `.env` 的 `HTTP_PORT/HTTPS_PORT` 换端口（自签模式）。

3. **`install.sh` 等待健康超时** → `docker compose logs app` 查看：多数为 `.env` 配置校验失败（启动即报中文错误）或首次 OCR 模型下载（首次入库才发生，与启动无关）。

4. **浏览器证书告警** → 自签模式属预期（§2）；域名模式检查 `SITE_DOMAIN` 是否与访问域名一致、80/443 是否放行、DNS 是否已生效（`nslookup 域名`）。

5. **上传文档解析失败** → 检查格式在白名单内（pdf/docx/xlsx/pptx/txt/md/csv/png/jpg/bmp/tif/webp）、单文件 ≤ `MAX_UPLOAD_MB`、内容与扩展名一致（魔数校验）；扫描件类需 OCR 依赖就绪（镜像已内置，`docker compose exec app python -c "import cv2, rapidocr_onnxruntime"` 验证）。管理端 `/admin/jobs` 可看任务失败原因。

6. **容器反复重启 / OOM（`docker inspect` 显示 OOMKilled=true）** → 内存不足：`.env` 中 `WORKERS=1` 并下调 `APP_MEMORY_LIMIT=600m` 后 `docker compose up -d`；图像型 PDF OCR 瞬时峰值约 818MB，多 worker 并发入库内存近似翻倍（见 §10）。

7. **Caddy 证书续期失败** → `docker compose logs caddy`；常见原因：80 端口被占用/域名解析变化。恢复：确认 80 可访问后 `docker compose restart caddy` 自动重试。

8. **忘记管理员口令** → 数据在 `data/`，无明文口令可查（只存 scrypt 哈希）。恢复：停机 → 备份 `data/` → 删除 `data/app.db` → 重启 → 首个注册账号即新管理员（会丢失账号与知识库元数据，文档原文件仍在 `data/kbs/`）。

9. **与 nginx 共存时 502** → app 容器未起或未绑 18000：`docker compose -f compose.yaml -f deploy/compose.nginx-coexist.override.yaml ps`；`ss -tlnp | grep 18000` 应有监听。

## 12. 升级与版本管理

```bash
git pull                          # 拉新代码（含新 web/dist）
bash run.sh --build               # 重建镜像并启动；数据卷 schema 迁移自动执行（FR-DEP-07）
```

数据卷向后兼容：旧 `data/` 目录 + 新镜像可直接启动；升级前建议先 §8 备份。

## 13. 部署物清单

| 文件 | 作用 |
|---|---|
| `compose.yaml` / `Dockerfile` / `.dockerignore` | 编排与镜像（app + caddy） |
| `deploy/Caddyfile.acme` / `deploy/Caddyfile.selfsigned` | 公网 ACME / 内网自签两种 HTTPS 模式 |
| `.env.example` | 全量环境变量模板（零密钥） |
| `install.sh/.bat`、`run.sh/.bat` | 一键安装/启动（幂等） |
| `deploy/systemd/ragkb.service` | 开机自启单元 |
| `deploy/scripts/backup.sh`、`restore.sh` | 备份/恢复/迁移 |
| `deploy/scripts/demo.sh`、`demo_import.py`、`gen_pad.py` | demo 一键导入（REQ-DEMO-D8） |
| `deploy/scripts/gen_demo_samples.py`、`deploy/samples/` | 样例生成器与样例集（零学校内容） |
| `deploy/compose.nginx-coexist.override.yaml`、`deploy/nginx/coexist.conf`、`deploy/scripts/nginx-coexist-setup.sh` | 与既有 nginx 共存的反代部署模式 |
| `deploy/validate_deploy.py` | 部署物自检脚本 |
