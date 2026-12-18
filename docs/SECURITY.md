# 安全设计（SECURITY）

> 版本：1.0 ｜ 本文件是安全实现的唯一契约：所有安全要求（NFR-SEC-*）的算法、参数与流程在此定义，实现不得偏离。术语见 GLOSSARY.md。

## 1. 威胁模型与信任边界

```
用户浏览器 / Electron 桌面端
        │ HTTPS（TLS1.2+，Caddy 终结）
────────▼──────────────────────────────── 信任边界
Caddy（80→443 重定向、ACME、HSTS、请求体上限）
        │ 127.0.0.1:8000
FastAPI（鉴权/限流/审计/校验）
        │
data/（SQLite、文件、索引、密钥）+ 外部 OpenAI 兼容 LLM/嵌入服务（HTTPS 出站）
```

假设与对策：

- **网络不可信**：全信道 HTTPS；服务端绝不监听公网端口（容器只映射 80/443）。
- **磁盘可能被拷贝**：口令哈希、令牌只存摘要、LLM 密钥静态加密、JWT 私钥与主密钥 0600。
- **浏览器 XSS 是主要客户端风险**：CSP + 令牌最小暴露（见 §3）；接受 localStorage 存访问令牌（短时效 + 刷新轮换兜底）。
- **外部 LLM 不可信**：提示词注入防护（QUALITY.md §4）、密钥只存在服务端、LLM 无法访问内网。
- **单实例部署**：不引入 Redis/外部 KMS；限流与状态均为进程内。

## 2. HTTPS/TLS 信道安全（NFR-SEC-01，FR-DEP-02/03）

1. Caddy 统一终结 TLS：公网域名 → Let's Encrypt/ZeroSSL 自动签发与续期；内网演示 → `LOCAL_HTTPS=selfsigned` 用 Caddy 内置 CA 自签（部署文档提供各端信任说明）。
2. 强制策略：80 端口仅做 301 → 443；`Strict-Transport-Security: max-age=31536000; includeSubDomains`（公网域名模式）；TLS 1.2 最低版本；Caddy 与 app 之间的内网链路必须加 `X-Forwarded-*` 信任（app 只信任来自 caddy 的代理头）。
3. FastAPI 仅监听 `127.0.0.1:8000`；任何绕过 Caddy 的 8000 直连尝试在部署层不可达。
4. 安全响应头中间件（每个响应）：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: strict-origin-when-cross-origin`、`Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'`（Web 端构建时保持无内联脚本）、API 响应 `Cache-Control: no-store`。
5. CORS：默认仅同源；独立部署 Web 端时经 `CORS_ORIGINS` 白名单（逗号分隔）；Electron 渲染进程以 `app://` 自定义协议加载本地文件，直连 fetch 不受 CORS 限制（主进程校验 URL 前缀 `https://`）。

## 3. 认证与会话（JWT + 刷新令牌）（NFR-SEC-03）

### 3.1 密钥与令牌

- **RS256 密钥对首启自动生成**：`ensure_secrets()` 检查 `data/secrets/jwt_private.pem`，缺失则用 cryptography 生成 2048 位 RSA（PKCS8 PEM，文件权限 0600；公钥 0644）。日志只记录指纹不记录内容。
- **访问令牌**：JWT（RS256），claims：`sub`=user_id、`username`、`role`、`type="access"`、`iat`、`exp`、`jti`；TTL 默认 30 分钟（`ACCESS_TOKEN_MINUTES`）。传输仅 `Authorization: Bearer <token>`；不使用 Cookie（免 CSRF 面）。
- **刷新令牌**：`secrets.token_urlsafe(32)`，服务端只存 SHA-256 摘要（DATA-MODEL refresh_tokens）；TTL web=7 天、device=90 天。
- **轮换与重用检测**：`/api/auth/refresh` 校验 → 旧令牌置 revoked → 发新令牌（同 family_id）。**已 revoked 令牌再次出现 = 泄露信号 → 吊销该 family 全部令牌 + 审计 `token_reuse_detected`（critical）**。
- 失败语义：40101（无/坏令牌）、40102（过期）、40103（已吊销/禁用）。登录响应不回显任何密钥。

### 3.2 桌面设备令牌（FR-DESK-02）

- `POST /api/auth/device-login {username, password, device_id, device_name}`：口令校验同 Web，成功签发 kind=`device` 的刷新令牌（90 天）；device_id 为客户端 UUID，重复登录同 device_id 时旧设备令牌作废（单设备单会话）。
- 桌面端令牌存储：Electron `safeStorage`（Windows DPAPI）加密落盘；preload 不暴露令牌给页面 JS（渲染进程只发请求，主进程代理注入 Authorization 头，避免页面 XSS 直取令牌）。
- 管理：`GET /api/auth/devices` 列出设备（device_name、最近使用、登录时间）；`DELETE /api/auth/devices/{device_id}` 撤销 → 该设备下一次任意鉴权请求 401（40103），桌面端清令牌回登录页（演示点 D7）。
- WebSocket 同样适用：撤销后连接在下一次心跳校验时被断开。

### 3.3 账号生命周期

- 注册开关 `REGISTRATION_OPEN`（默认 false=仅管理员建号，true=开放注册）；**自举规则**：用户表为空时注册恒开放（首个注册用户自动 admin，FR-AUTH-01），已有用户后才按开关拦截普通注册（40303）。
- 禁用（is_active=false）：立即吊销该用户全部刷新令牌 + 断开其 WS 连接。
- 改密：吊销全部刷新令牌（保留当前设备可选）；审计 `password_changed`。

## 4. 口令存储（NFR-SEC-02）

- **算法：scrypt（stdlib `hashlib.scrypt`）**，参数 n=2^14、r=8、p=1、盐 16 字节随机、密钥长度 32 字节。存储格式（自描述，允许未来升级参数）：
  `scrypt$16384$8$1$<salt_b64>$<digest_b64>`。
- 校验：`verify_password` 解析格式并重算，比较用 `hmac.compare_digest`；未知格式一律返回 False（不抛异常、不泄露）。
- 口令策略：长度 8~128；拒绝纯空白。**不需要**兼容旧 PBKDF2 记录（旧系统数据整体弃用，见 REQ-CLEAN）。
- 登录防护：用户名不存在时仍执行一次假哈希（耗时均衡）；连续失败 `LOGIN_MAX_FAILURES`=5 次 → 该账号+IP 冷却 `LOGIN_COOLDOWN_MINUTES`=15 分钟；错误信息恒为「用户名或口令错误」。

## 5. 实时通道鉴权（NFR-SEC-03，FR-WS-01）

- WebSocket `/api/ws`：支持 `?token=<access_token>` 或连接后首条 `{"type":"auth","token":…}`（10 秒内未认证即断开）；失败以 close code **4401** 关闭，不得进入订阅状态。
- SSE `/api/kb/{id}/chat`：Bearer 头鉴权（EventSource 场景由前端 fetch 流实现，避免 EventSource 无法带头的问题）。
- 心跳不携带令牌；每次心跳服务端复查用户 active 状态与令牌过期。
- 事件投递最小化：用户只收到自己/自己可见知识库的事件；admin 额外收到系统级事件（WS-PROTOCOL.md §4 授权矩阵）。

## 6. 限流（NFR-SEC-06）

进程内滑动窗口限流器（单实例无 Redis）。默认规则表（环境变量可覆盖，粒度 分钟/小时）：

| 作用域 | 规则 | 返回 |
|---|---|---|
| 登录 `/api/auth/login` | 5 次/分/IP（叠加 §4 账号冷却） | 429 + `42901` |
| 注册 | 3 次/时/IP | 429 + `42901` |
| 聊天（含 search） | 20 次/分/用户 | 429 + `42901` |
| 上传 | 30 次/时/用户 | 429 + `42901` |
| 其余 API | 120 次/分/IP | 429 + `42901` |
| 后台任务 | 单知识库同时最多 1 个重建任务 | 409 + `42301` |

响应头：`X-RateLimit-Limit / Remaining / Reset`；触发计数进 `/metrics`（rate_limit_rejections_total）与审计（抽样：每用户每分钟最多 1 条）。

## 7. 上传安全（NFR-SEC-04，FR-DOC-02）

1. **类型白名单 + 魔数**（`services/ingestion/validate.py` 唯一实现）：

| 类型 | 扩展名 | 魔数（前若干字节） |
|---|---|---|
| PDF | .pdf | `25 50 44 46`（%PDF） |
| DOCX/XLSX/PPTX | .docx/.xlsx/.pptx | `50 4B 03 04`（ZIP）且内部含 `[Content_Types].xml` 与对应主部件（word/、xl/、ppt/） |
| TXT/MD/CSV | .txt/.md/.csv | UTF-8/UTF-8-BOM 可解码；拒绝 NUL 二进制 |
| PNG | .png | `89 50 4E 47 0D 0A 1A 0A` |
| JPEG | .jpg/.jpeg | `FF D8 FF` |
| BMP | .bmp | `42 4D` |
| TIFF | .tif/.tiff | `49 49 2A 00` 或 `4D 4D 00 2A` |
| WEBP | .webp | `52 49 46 46 … 57 45 42 50` |

   魔数与扩展名不一致 → 415（41501）；白名单外扩展名 → 415（41501）。
2. **大小与炸弹防护**：单文件 ≤ `MAX_UPLOAD_MB`=50MB（413 + `41301`，nginx/Caddy 层同样限）；ZIP 类（OOXML）解压总量 ≤ `MAX_UNCOMPRESSED_MB`=200MB、压缩比 > 100 视为炸弹（422 + `42202`）；图片解码前校验像素上限（≤ 100M 像素）。
3. **文件名安全**：磁盘名恒为 `uuid.<映射扩展名>`；original_name 仅展示（去除路径分隔符与控制字符，截断 255）；任何用户输入不参与路径拼接。
4. 上传即审计：`doc_upload`（含 sha256、大小、结果）。

## 8. 路径穿越防护（NFR-SEC-04）

- 全部磁盘读写经 `core/paths.py` 的两个深模块函数：`kb_file_path(kb_id, doc_uuid) -> Path`、`tmp_path(name) -> Path`。
- 实现契约：目标路径必须落在 `DATA_DIR/kbs/` 或 `DATA_DIR/tmp/` 内——拼接后用 `Path.resolve()` 与目录前缀逐段比对，不匹配抛 `PathTraversalError`（500 不泄露路径详情）；`kb_id` 一律 `int()` 强转；文件名只接受服务端生成格式（UUID/整数）。
- 单元测试要求：`../../`、绝对路径、符号链接、超长名、`..` 编码变体各一例（t7 验收）。

## 9. 机密与 LLM 密钥管理（NFR-SEC-05）

1. **主密钥**：首启生成 `data/secrets/master.key`（32 字节 urandom，0600）；Fernet 密钥 = base64(sha256(master.key)) 派生（避免重存）。
2. **静态加密**：settings 表 `is_secret=true` 的值存 Fernet 密文（`enc$<token>`）；admin 设置接口写明文入参、读回打码 `sk-***last4`；/metrics、日志、审计 detail 一律不回显密钥。
3. **环境变量优先**：`LLM_API_KEY` 等环境变量存在时覆盖 DB 设置（容器注入场景），此时 DB 不落明文。
4. **轮换**：更换 LLM 密钥 = admin 在设置页重填（重新加密）；更换 master.key 需重启并重填全部密钥类设置（文档写明）。
5. **备份红线**：backup.sh 打包 data/（含 secrets/）并打印保管警告；secrets/ 绝不进镜像层或 git（.gitignore 校验为 CI 门禁）。

## 10. 审计日志设计（NFR-SEC-07，FR-ADM-02）

- 落库 `audit_logs`（DATA-MODEL §2），异步写入（失败只记服务日志，不阻断业务）。
- **action 枚举**（新增动作必须登记本表）：

| 动作 | 记录内容要点 |
|---|---|
| `register` / `login_success` / `login_failed` | 用户名、IP、UA（failed 记录尝试的用户名） |
| `logout` / `token_refresh` / `token_reuse_detected` / `device_login` / `device_revoked` | 设备信息、家族 id 尾号 |
| `password_changed` / `user_created` / `user_updated` / `user_deleted` / `user_activated` | 操作者 + 目标 + 变更字段 |
| `kb_created` / `kb_updated` / `kb_deleted` / `member_updated` | kb_id、成员变更前后 |
| `doc_uploaded` / `doc_deleted` / `rebuild_started` / `rebuild_finished` / `rebuild_failed` | doc_id/kb_id、块数、耗时 |
| `settings_updated` | 变更键名（不含值）；密钥类只记「已更新」 |
| `audit_exported` / `rate_limited`（抽样） | 导出范围、触发规则 |

- 字段约束：detail_json ≤ 4KB；IP 取 `X-Forwarded-For` 首段（仅信任 Caddy 注入）；敏感字段（口令、令牌、密钥）永不入 detail。
- 保留：默认 90 天，admin 设置可改；查询接口仅 admin；导出 CSV 记 `audit_exported`。
- 防篡改说明：审计表为应用内追加写（无更新/删除接口），同库存储；对完整性要求更高的场景建议部署层将日志卷只读备份（写入部署手册）。

## 11. 运维与容器加固

1. 容器以非 root 用户运行（Dockerfile `USER app`）；`data/` 卷属主 app。
2. 仅暴露 80/443；compose 网络不暴露 app 端口到宿主。
3. 镜像构建固定 Python 3.13 基础镜像 + requirements 锁定版本；`pip install` 不走 root。
4. 健康检查仅 `/api/health`（无鉴权，不泄露详情：只返回 status 与版本）。
5. 备份脚本与恢复脚本随部署发布（§9.5）；恢复后首次启动自动完成密钥一致性检查（master.key 与 DB 密文可解）。
6. 多 worker 首启竞态治理：entrypoint 串行预生成密钥与预执行建库迁移（docker/entrypoint.sh），避免并发首启的 check-then-write 竞态；小内存部署默认 `WORKERS=1`。

## 11a. 桌面端 dk- 占位符回退的威胁模型说明（t19 M2）

**背景**：桌面端本地代理将真实令牌隔离在主进程，渲染端只见一次性占位符（`dk-` 前缀）。为支持应用重启后的会话恢复（H1），`resolveAccess/resolveRefresh` 对「无法解析的 dk- 占位符」在有会话时**回退为当前会话真实令牌**。

**残余风险**：该回退使同一操作系统内的任意本地进程，凭伪造的 `dk-` 头访问本地代理端口（127.0.0.1 随机端口），即可获得会话级 API 访问能力（跨 OS 用户的新攻击面）。占位符本身无价值、服务端从不认识占位符，故风险边界限于「本机已登录会话期间的其他本地进程」。

**防护前提**：H1 主修复（boot.js 启动时经 `/__desktop__/api/session` 预种新占位符对）已使该回退冗余——正常重启路径不再依赖回退。

**处置计划**：移除该回退（未映射占位符一律不翻译 → 上游 401），并同步更新 `desktop/scripts/test-proxy.mjs` 相关断言；在移除前，本风险仅对「可执行任意本地进程」的同一用户构成增量暴露（该用户本就持有会话），不对远端攻击者开放。归属：desktop/ 目录维护任务。

## 12. 安全验收清单（t7/t13 门禁）

1. 未带令牌访问任意 `/api/**`（health 除外）→ 401/403 且无数据泄漏。
2. 伪造扩展名上传（exe 改名 pdf）→ 415 且不落盘；50MB+ 上传 → 413。
3. `../../` 路径注入攻击用例 → 不产生越界读写（§8 单测全绿）。
4. 登录爆破：第 6 次失败被限流；口令哈希为 scrypt 格式（抽查 DB）。
5. 撤销设备令牌后，该设备 WebSocket 断开且 API 401。
6. 审计日志覆盖 §10 全部动作类；admin 设置接口回显无明文密钥。
7. `curl -k https://域名/api/health` 全链路 HTTPS；80 端口返回 301。
8. 5k 块知识库 RSS < 800MB（/metrics 采样，NFR-PER-03）。
