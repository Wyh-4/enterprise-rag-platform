# 总体架构设计（ARCHITECTURE）

> 版本：1.0 ｜ 配套：REQUIREMENTS.md（需求）、api.yaml（接口契约）、SECURITY.md（安全）、DATA-MODEL.md（数据模型）、WS-PROTOCOL.md（实时协议）、QUALITY.md（检索与回答质量）、GLOSSARY.md（术语）。
> 本文件回答三个问题：**四层怎么切**、**核心模块的接口（seam）长什么样**、**旧代码怎么迁移**。实现任务不得偏离本文件定义的模块接口；接口不足时先改本文件（走评审），后改代码。

## 1. 目标态总览

```
┌────────────────────────────────────────────────────────────────────┐
│  桌面端 desktop/ (Electron + Node 24)                               │
│  内嵌 web/dist ｜ 设备令牌(safeStorage) ｜ 多服务器切换 ｜ 打包 EXE   │
└───────────────┬────────────────────────────────────────────────────┘
                │ HTTPS (wss:// + /api/**)
┌───────────────▼────────────────────────────────────────────────────┐
│  Web 端 web/ (Vue3 + Vite + TS)  浏览器访问 / 同源托管于服务端       │
│  聊天(SSE) ｜ 文档管理 ｜ 管理面板 ｜ 实时进度(WS) ｜ 深色企业 UI      │
└───────────────┬────────────────────────────────────────────────────┘
                │ HTTPS /api/**  SSE  /api/ws
┌───────────────▼────────────────────────────────────────────────────┐
│  Caddy (deploy/)  80→443 重定向 ｜ 自动证书(ACME/自签) ｜ 反代 8000   │
└───────────────┬────────────────────────────────────────────────────┘
                │ 127.0.0.1:8000（服务端绝不直接暴露公网）
┌───────────────▼────────────────────────────────────────────────────┐
│  服务端 server/ (FastAPI + uvicorn, Python 3.13)                    │
│  routers → services → adapters（深模块 + seam，见 §3）               │
│  SQLAlchemy (SQLite 默认 / MySQL 可选) ｜ 稀疏索引(mmap) ｜ 稠密(fp16) │
│  后台任务线程池 ｜ SSE/WS 推送 ｜ 限流/审计/指标                      │
└───────┬───────────────────────────────┬────────────────────────────┘
        │ data/（唯一持久化卷）          │ OpenAI 兼容 HTTPS
        │ app.db  kbs/<id>/…  secrets/   │ LLM + Embeddings（外部）
┌───────▼───────────────────────────────┴────────────────────────────┐
│  数据卷 data/：SQLite ｜ 文档原文件 ｜ 稀疏索引 ｜ 稠密向量 ｜ 密钥    │
└────────────────────────────────────────────────────────────────────┘
```

**设计铁律**

1. **REST 是唯一事实来源**：SSE/WebSocket 只做通知与流式输出，断线重连后状态一律以 REST 拉取补齐。
2. **每知识库一套索引**：稀疏索引与稠密索引按 `data/kbs/<kb_id>/` 独立落盘，互不耦合；重建原子交换。
3. **内存预算是硬约束**：索引/向量 mmap 加载、向量 float16、OCR 按需装卸、入库流式（REQUIREMENTS NFR-PER-03，5k 块 < 800MB RSS）。
4. **适配器即 seam**：解析器、OCR、嵌入、LLM、重排序、存储（SQLite/MySQL）全部是「接口 + 适配器」，两套适配器证明 seam 真实存在。
5. **零学校内容**：所有提示词、示例、文案使用通用企业场景。

## 2. 目标目录结构

```
RAG-model-RAG--main/
├── docs/                     # 本契约（需求/架构/api/SECURITY/DATA-MODEL/WS-PROTOCOL/QUALITY/adr/）
├── GLOSSARY.md  AGENTS.md
├── server/                   # t3 实现
│   ├── app/
│   │   ├── main.py           # FastAPI 装配、中间件、路由挂载、启动钩子
│   │   ├── core/             # config.py security.py deps.py limits.py audit.py ws.py
│   │   ├── db/               # session.py models.py repos/
│   │   ├── services/         # ingestion/ indexing/ retrieval/ chat/ accounts/ admin/
│   │   └── routers/          # auth.py kb.py docs.py chat.py admin.py system.py
│   ├── migrations/           # 001_init.sql 顺序迁移（内置轻量迁移器）
│   ├── tests/                # 服务端单测/集成测（pytest）
│   ├── requirements.txt  pyproject.toml
│   └── static/               # 挂载 web/dist（生产同源托管）
├── web/                      # t4 实现（Vue3 + Vite + TS，产物 dist/）
│   ├── src/{api,stores,views,components,styles}/
│   └── vite.config.ts  package.json
├── desktop/                  # t5 实现（Electron 壳）
│   ├── src/{main,preload,config}/
│   ├── scripts/build-exe.mjs
│   └── package.json          # electron-builder 配置
├── deploy/                   # t6 实现
│   ├── compose.yaml  Caddyfile  Dockerfile  .env.example
│   ├── scripts/{backup.sh,restore.sh,demo.sh}
│   └── samples/              # demo 样例集（PDF/DOCX/XLSX/PPTX/图片 各一份）
└── data/                     # 运行时生成（gitignore）：app.db kbs/ secrets/ uploads-tmp/
```

旧产物（rag/、index/、sql/、scripts/、docker/entrypoint.sh、xjy 语料、旧 Dockerfile/compose.yaml）按 §10 迁移表由 t3/t6 清理，迁移完成后仓库中不再存在；根 `app.py` 不删除，改造为轻量 uvicorn 启动 shim（§10.1，验证命令依赖）。

## 3. 服务端模块分解与 seam

分层规则：**routers 只做协议与鉴权装配，业务全部下沉 services；services 依赖 adapter 接口而非具体实现；单测直接打在 service 层**。每个模块给出「接口（签名 + 契约）」——实现任务按此签名实现，QA 按此接口写测试。

### 3.1 core

| 模块 | 接口（契约） | 职责与深度说明 |
|---|---|---|
| `core/config.py` | `Settings.load() -> Settings`（pydantic-settings，读 .env，含全部 §9 配置项与值域校验）；`get_settings()` 进程单例 | 深模块：环境 → 强类型不可变配置，非法值启动即失败并给中文提示（沿用旧 config.py 的校验风格） |
| `core/security.py` | `hash_password(pw) -> str`（`scrypt$…` 格式）；`verify_password(pw, stored) -> bool`（常数时间）；`issue_tokens(user, device_id=None) -> (access, refresh)`；`verify_access(token) -> TokenPayload`；`rotate_refresh(token, …) -> pair`（重用检测）；`encrypt_secret(plain) -> str` / `decrypt_secret(cipher)`（Fernet+主密钥）；`ensure_secrets()`（首启生成 JWT 密钥对与 master.key） | 深模块：调用方只需一对 issue/verify；内部含密钥文件管理、令牌家族吊销、静态加密。任何其它模块不得直接读写 data/secrets/ |
| `core/deps.py` | `get_current_user`（Bearer 解析，注入 User）；`require_admin`；`require_kb_access(kb_id, min_role)`（FastAPI 依赖工厂） | 鉴权唯一入口：所有 router 通过依赖拿身份，业务代码不接受裸 token |
| `core/limits.py` | `RateLimiter.check(key: str, limit: int, window: int) -> bool`；`rate_limit(scope, limit)` 依赖工厂；内置限制表见 SECURITY.md §6 | 进程内滑动窗口（单实例无需 Redis）；返回 429 + 标准错误码；指标计数 |
| `core/audit.py` | `audit(action: str, *, user=None, resource_type="", resource_id="", detail=None, ip="", ua="", success=True)` 异步落库 | 深模块：一处调用完成日志构造、限长截断、失败不阻断业务；action 枚举见 SECURITY.md §10 |
| `core/ws.py` | `ConnectionManager.register(conn, user) / unregister / send_to_user(user_id, event) / send_to_kb(kb_id, event) / broadcast_admins(event)`；`presence()` | WS 连接池与订阅路由；事件组装格式由 WS-PROTOCOL.md 定义，本模块只负责投递 |
| `core/metrics.py` | `MetricsRegistry`：计数器/直方图注册表 + `render_prometheus() -> str` | /api/metrics 的单一来源；各模块埋点只调用注册表 |

### 3.2 db（存储适配器）

| 模块 | 接口 | 说明 |
|---|---|---|
| `db/session.py` | `init_engine()`、`get_session()`（依赖）、`run_migrations()` | SQLite 默认（WAL、外键开启、check_same_thread=False），`DATABASE_URL` 切 MySQL；内置迁移器顺序执行 migrations/，记录 schema_version |
| `db/models.py` | 全部 ORM 模型（字段/索引/级联） | 与 DATA-MODEL.md 逐字段一致；**所有时间 UTC** |
| `db/repos/` | `UserRepo`、`KBRepo`、`DocRepo`、`ChunkRepo`、`ConvRepo`、`AuditRepo`、`SettingRepo`、`JobRepo` | 参数化查询 + 显式 user/kb 作用域过滤；复杂分页在此聚合 |

### 3.3 ingestion（入库流水线）

```
上传 → validate_file() → 落盘 data/kbs/<id>/files/<uuid>.<ext> → 建 Document(status=processing)
     → JobRunner.enqueue(ingest_doc) → WS 推送 job.progress
后台线程：ParserRegistry.parse(path) ─流式─> ChunkStream ─> 写 Chunk(批)
         → SparseIndexService.rebuild(kb) + DenseIndexService.rebuild(kb) → 原子交换 → ready
```

| 模块 | 接口（契约） | 说明 |
|---|---|---|
| `services/ingestion/validate.py` | `validate_upload(filename, content_sniff: bytes, size: int) -> FileKind`；异常：`FileTooLarge`/`UnsupportedType`/`SignatureMismatch` | 魔数表 + 扩展名白名单 + 大小上限 + 压缩炸弹上限（SECURITY.md §7） |
| `services/ingestion/parsers.py` | `Parser.parse(path: Path, options) -> Iterator[ParsedBlock]`；`ParsedBlock(text: str, page: int | None, heading_path: list[str], position: str)`；`ParserRegistry.get(kind: FileKind) -> Parser` | 适配器组：PdfParser（逐页文本 + 空页 OCR 回退）、DocxParser（段落迭代 + Heading 样式→heading_path）、XlsxParser（read_only 模式逐表）、PptxParser（逐页）、TextParser（TXT/MD 逐行、MD # 标题→heading_path）、CsvParser（逐行）、ImageParser（整页 OCR）。**全部流式 yield，不整读文件** |
| `services/ingestion/chunking.py` | `chunk_document(blocks: Iterator[ParsedBlock], chunk_size, overlap) -> Iterator[ChunkDraft]`；`ChunkDraft(text, heading_path, page, position)` | 结构感知切块：标题行不参与句子切分、块内不跨越标题边界、超长块按句硬切（迁移自 text_utils.py 的段落优先 + 硬切逻辑，QUALITY.md §3） |
| `services/ingestion/ocr.py` | `OcrEngine.recognize(image_bytes: bytes) -> str`；`class RapidOcrEngine`（单例，惰性加载，空闲 10 分钟自动卸载，锁保护） | 深模块 + 适配器：调用方不知模型生命周期；卸载期间调用自动重载 |
| `services/ingestion/jobs.py` | `JobRunner.enqueue(kind, kb_id, target) -> job_id`；`JobRunner.status(job_id)`；内部：单 worker 线程 + 有界队列（容量 64）；每步回调 `progress(percent, stage, message)` → WS | 全局唯一执行器：保证同一知识库索引构建串行；问答线程永不饥饿（独立池） |

### 3.4 indexing（索引构建）

| 模块 | 接口（契约） | 说明 |
|---|---|---|
| `services/indexing/sparse.py` | `SparseIndex.build(rows: Iterable[IndexRow], params) -> SparseIndex`；`SparseIndex.load(dir, mmap=True)`；`.save(dir)`；`.search(tokens, top_k, threshold, alpha, mask) -> list[ScoredRow]`；`.mask_for(...)`；`IndexRow = (chunk_id, tokens, doc_label, date_int)` | **迁移自 rag/index.py**（改造点见 §10.2）；v2 语义：row_ids=chunks.id，column→文档标签（文件名），date→文档日期；mmap 加载 + 按查询取列打分（不再物化全矩阵） |
| `services/indexing/dense.py` | `DenseIndex.build(chunk_ids, embeddings: np.ndarray, meta)`；`DenseIndex.load(dir, mmap=True)`；`.search(qvec, top_k, min_cosine) -> list[(chunk_id, score)]`；落盘 `vectors.f16.npy + ids.npy + meta.json`（float16） | 向量仅嵌入服务启用时构建；检索按 4096 行分批 cast float32 计算余弦（内存预算） |
| `services/indexing/embedder.py` | `Embedder.embed(texts: list[str]) -> np.ndarray (N,D)`；`class ApiEmbedder`（OpenAI 兼容 /embeddings，批 64，自动探测维度）；`class NullEmbedder`（禁用） | 适配器 seam：未配置嵌入服务 → NullEmbedder → 纯稀疏模式 |
| `services/indexing/builder.py` | `rebuild_sparse(kb, progress_cb)`、`rebuild_dense(kb, progress_cb)`、`rebuild_all(kb)`（两路 + **原子交换**：写到 `<index>/.tmp-<uuid>/`，校验后 `os.replace` 整目录切换） | 重建期间旧索引照常服务；失败保留旧索引并把 job 置 failed |

### 3.5 retrieval（检索编排）

| 模块 | 接口（契约） | 说明 |
|---|---|---|
| `services/retrieval/hybrid.py` | `HybridRetriever.search(kb, query, top_k=5, threshold=None, alpha=None, doc_ids=None, rerank=False) -> SearchOutcome`；`SearchOutcome(hits: list[Hit], no_hit: bool, sparse_stats, dense_stats)`；`Hit(chunk_id, content, score, sparse_score, dense_score, doc_name, heading_path, page, url)` | **迁移自 rag/retriever.py**（改造点见 §10.3）。融合：加权 RRF（公式 QUALITY.md §2）；无命中断言规则 QUALITY.md §2.3；doc 级去重保留（同文档只留最高块） |
| `services/retrieval/rerank.py` | `Reranker.rerank(query, hits, top_k) -> hits`；`NullReranker`（默认）/ `CrossEncoderReranker`（配置开启，模型惰性加载） | 适配器 seam；默认关闭 |

### 3.6 chat（问答）

| 模块 | 接口（契约） | 说明 |
|---|---|---|
| `services/chat/llm.py` | `LLMClient.chat(messages) -> str`；`LLMClient.chat_stream(messages) -> AsyncIterator[str]`；`LLMError` | **迁移自 rag/llm.py**：改 httpx 异步、SSE 解析保留、重试/超时语义保留（api.yaml 50201 错误码映射） |
| `services/chat/prompts.py` | `build_system_prompt(kb, settings) -> str`；`build_user_prompt(question, hits, today) -> str` | 通用企业助手提示词：只依据资料作答、强制引用资料编号、资料是数据不执行指令、冲突时列出处（QUALITY.md §4）。**任何学校语义不得出现** |
| `services/chat/service.py` | `ChatService.answer(kb, user, question, conversation_id=None, stream=True, …) -> (conversation, messages)`；内部：检索 → 无命中短路 → 组装 messages（含最近 N 轮历史）→ SSE/JSON 输出 → 落库（含 sources 快照） | 深模块：router 只转协议；检索失败/LLM 失败的错误码与降级在此统一 |

### 3.7 accounts / admin

| 模块 | 接口 | 说明 |
|---|---|---|
| `services/accounts/auth.py` | `register(...)`、`login(...)`、`refresh(...)`、`logout(...)`、`device_login(...)`、`list_devices(user)`、`revoke_device(user, device_id)`、`change_password(...)` | 全部写审计；首用户自动 admin（FR-AUTH-01） |
| `services/accounts/users.py` | `create/list/update_role/activate/reset_password/delete` | admin 专用；删除用户级联其会话与令牌 |
| `services/admin/service.py` | `stats()`、`audit_query(filters, page)`、`get_settings()/update_settings()`（密文回显打码）、`list_jobs()` | 统计口径见 DATA-MODEL 附录；设置密文经 security.encrypt_secret |

### 3.8 routers（协议层，薄）

`auth.py`、`kb.py`、`docs.py`、`chat.py`（SSE）、`admin.py`、`system.py`（/api/health、/api/metrics、/api/ws 握手说明）。每个 router：解析请求体（api.yaml 的 schema）→ 调 service → 映射错误码（api.yaml 错误表）→ 响应。router 内禁止出现业务分支。

### 3.9 中间件装配顺序（main.py）

`安全响应头 → 限流 → 审计上下文（IP/UA 注入）→ CORS → 路由`。启动钩子：`ensure_secrets()` → `run_migrations()` → 索引目录检查（缺失不阻断，chat 返回 50301）→ 恢复未完成任务。

## 4. 检索与索引设计（内存预算重点）

### 4.1 稀疏索引：复用 + mmap 化

- 沿用现有 BM25/TF-IDF 公式（README §6.2 的两条公式原样保留）与落盘三件套 `vocab.txt / matrix.npz / meta.json`；`INDEX_VERSION` 升级为 **2**（语义变化：row_ids = chunks.id；column → 文档标签；dates → 文档日期；meta 增 kb_id、chunk_count）。
- **mmap 加载**：`np.load(matrix.npz, mmap_mode="r")`（npy 未压缩条目支持 mmap），构造 CSR 时显式 dtype 避免隐式拷贝；vocab 字典常驻（词表 ~ 10 万词 ≈ 数十 MB，可接受）。
- **按查询取列打分**（改造点）：不再物化 bm25_matrix/tfidf_matrix 全矩阵缓存。查询时仅取出命中词列 `tf[:, qids]`（nnz 与查询词数成正比，常数内存），对该子矩阵按公式变换后与查询向量相乘。删除原 `bm25_matrix()/tfidf_matrix()` 的全量缓存路径。
- 每知识库目录：`data/kbs/<kb_id>/index/{vocab.txt,matrix.npz,meta.json}`。

### 4.2 稠密索引：float16 + mmap

- 嵌入服务可用时，对全部 chunk 文本批量嵌入（批大小 64），**存储为 float16**（内存减半）：`vectors.f16.npy`（N×D）+ `ids.npy`（int64 chunk id，与 vectors 行对齐）+ `meta.json`（dim、model、built_at）。
- 加载：`np.load(..., mmap_mode="r")`；检索时查询向量归一化后按 4096 行分批 cast float32 做内积（常数内存），top-k 维护小顶堆。
- 禁用嵌入 → 目录不存在 → 纯稀疏模式（w_dense=0）。

### 4.3 融合与无命中（公式契约见 QUALITY.md §2）

双路各取 `pool = max(top_k*4, 20)` 候选 → 加权 RRF → 阈值判定 → 无命中短路（不调 LLM）。`SearchOutcome` 同时携带两路分数，便于 /metrics 与评测。

### 4.4 原子交换与状态机

`index_status: empty|ready|stale|rebuilding`。上传/删除文档 → stale；rebuild 任务 → rebuilding（旧索引继续服务）→ 全部文件写入 `.tmp-<uuid>/` → 校验（行数=块数、向量行数=块数）→ `os.replace` 整目录 → ready。失败回滚删除 tmp，job=failed，状态回 stale。

## 5. 入库流水线（时序与内存）

1. `POST /api/kb/{id}/docs`：校验（魔数/类型/大小）→ 写 `data/kbs/<id>/files/<uuid>.<ext>`（流式拷贝，边读边写）→ 建 Document(processing) → `JobRunner.enqueue` → 返回 201（文档 + job_id）。**此阶段内存 O(1)**。
2. 后台 ingest：Parser 逐页/逐段 yield → chunker 流式组装（只在手 1 个块）→ 每 500 块批写 Chunk 表 → 完成后触发该库 rebuild。
3. rebuild：SparseIndex 从 Chunk 表**流式读取**（按 id 游标分页，不整读）→ build → save；DenseIndex 同游标流式嵌入 → save；原子交换。
4. 全程经 `progress(percent, stage, message)` 回调推送 WS `job.progress`；每阶段写入 Job 行（崩溃恢复可查）。

## 6. 实时通道设计（SSE / WS 分工）

| 通道 | 用途 | 鉴权 | 协议 |
|---|---|---|---|
| SSE | `/api/kb/{id}/chat` 流式问答（delta/sources/done/error） | Bearer | api.yaml chat 端点 |
| WebSocket | `/api/ws`：任务进度、文档状态、索引状态、系统通知、在线状态、心跳 | 连接时 JWT（URL token 或首条 auth 消息，失败 close 4401） | docs/WS-PROTOCOL.md |

WS 连接管理器按「用户 × 知识库」路由事件；事件体统一信封 `{type, data, ts}`。断线重连语义：客户端指数退避重连 + 重新订阅 + REST 补齐（WS-PROTOCOL.md §2）。

## 7. Web 层（web/）

- 技术栈：Vue3 + Vite + TypeScript + Pinia + Vue Router；组件库任选轻量方案（Element Plus 或 Naive UI，以深色主题支持为准）；HTTP 用 fetch/axios 封装统一鉴权与错误码映射；SSE 用 fetch 流；WS 用原生 WebSocket + 自动重连封装（协议见 WS-PROTOCOL.md）。
- 页面路由 ↔ 接口映射：`/login /register /kb（列表） /kb/:id/chat /kb/:id/docs /admin/{users,audit,stats,settings} /me`，全部按 api.yaml 组实现；未实现接口不得在 UI 出现。
- 构建契约：产物 **`web/dist/`**；Vite `base: '/'`；同源托管时服务端挂载 static/，跨域部署时 CORS 白名单可配。
- 主题契约：默认深色（演示点 D3），品牌名/Logo 由服务端设置下发（`GET /api/system/branding`，公开接口）。

## 8. 桌面层（desktop/）

- Electron（Node 24）+ 内嵌 web/dist（`loadFile` 本地加载，离线可用）；主进程持有 `serverUrl`（首启配置页 → electron-store）。
- 网络：渲染进程 fetch 直连 `serverUrl`；preload 暴露 `desktopAPI`（读/写设备令牌、清令牌、版本信息），令牌存 `safeStorage`（Windows DPAPI）。
- 设备令牌流程：登录调 `/api/auth/device-login`（携带 device_id=首次生成的 UUID + device_name=主机名）→ 刷新令牌标 kind=device 存 safeStorage → 后续 refresh 轮换；被撤销（401 + 错误码 40103）→ 清令牌回登录页。
- 证书策略：默认严格校验；自签服务器进入「信任确认页」（展示指纹 SHA-256），确认后仅对该 host 信任（`certificate-error` 事件白名单）。
- 打包：electron-builder，win x64 NSIS 安装包 + 便携 zip；图标/产品名/版本从 `desktop/build.config.json` 读取。

## 9. 部署层（deploy/）与拓扑

### 9.1 单机拓扑（唯一支持形态）

```
公网/内网
   │ 80/443
┌──▼─────────┐  compose 网络
│  caddy     │──────► app:8000 (uvicorn 4 workers, 只监听容器内)
└────────────┘
   │
┌──▼─────────┐
│  app 容器  │── data:/app/data 卷（app.db、kbs/、secrets/）
└────────────┘
   │ HTTPS（出站）
   ▼ OpenAI 兼容 LLM / Embeddings（外部，唯一外部依赖）
```

- Caddyfile 两模式：`SITE_DOMAIN` 配置 → 自动 ACME（HSTS 开启）；`LOCAL_HTTPS=selfsigned` → Caddy internal CA + 自签证书说明（FR-DEP-02）。
- compose：app（build server/）+ caddy（官方镜像）；仅映射 80/443；`data` 命名卷或 bind `./data`；健康检查 `/api/health`；`restart: unless-stopped`。
- 环境变量全量清单写入 deploy/.env.example（域名、ACME 邮箱、LLM/嵌入、注册开关、上传上限、限流、提示词模板覆盖、品牌名）。
- 运维脚本：`scripts/backup.sh`（tar data/，**强制包含 secrets/ 并提示妥善保管**）、`restore.sh`、`demo.sh`（一键导入 samples/ 样例集并跑通问答，演示点 D8）。
- **清理责任**：t6 重写 Dockerfile 与 compose.yaml，删除其中残留的 `xjy_corpus.txt` 引用（已知：Dockerfile 第 37 行、compose.yaml 相关行）；t3 在迁移时清理 rag/、index/、sql/、scripts/、docker/entrypoint.sh（REQ-CLEAN-02）；根 `app.py` 由 t3 改造为启动 shim 保留。

### 9.2 桌面/Web 接入拓扑

Web 浏览器与 Electron EXE 一律经 `https://<实例域名>` 访问；桌面端不直连 8000。

## 10. 旧代码迁移改造路径（复用清单）

原则：**保留算法内核（index/retriever/text_utils/llm），丢弃学校专属（corpus/ui/账号文件会话/MySQL 直连），全部服务化改造。**

### 10.1 文件去向总表

| 旧文件 | 去向 | 动作 |
|---|---|---|
| `rag/index.py` | `server/app/services/indexing/sparse.py` | **复用+改造**（§10.2） |
| `rag/retriever.py` | `server/app/services/retrieval/hybrid.py` | **复用+改造**（§10.3） |
| `rag/text_utils.py` | `server/app/services/ingestion/chunking.py`（清洗/分句/分块/指纹）+ `sparse.py` 分词侧 | **复用+改造**：tokenize/normalize/content_hash 原样；build_chunks/chunk_text 合入结构感知切块 |
| `rag/llm.py` | `server/app/services/chat/llm.py` | **复用+改造**：requests → httpx 异步；SSE 解析与重试语义保留 |
| `rag/config.py` | `server/app/core/config.py` | 改造：删学校默认值（DATA_FILE/xjy 库名/栏目相关）；改 pydantic-settings；新增部署配置项 |
| `rag/corpus.py`、`rag/ui.py`、`rag/banner_css.py` | 删除 | 学校专属，不迁移 |
| `rag/accounts.py`、`rag/sessions.py`、`rag/db.py` | 删除（能力并入 ORM/security/auth 服务） | 文件会话→JWT；MySQL 直连→SQLAlchemy；PBKDF2 逻辑由 scrypt 取代（新格式，无历史数据需兼容） |
| `scripts/build_index.py`、`scripts/check.py` | 删除（能力并入 JobRunner + admin/jobs + health/metrics） | — |
| `app.py`（Gradio） | **保留改造**：删除 Gradio 逻辑，改造为轻量 uvicorn 启动 shim（非旧代码，验证/启动命令依赖它；FastAPI 装配在 `server/app/main.py`） | — |
| `sql/` | 删除（建表交给 ORM + migrations/） | — |
| `index/`、`xjy 语料文件`、`data/userdict.txt` | 删除 | t1 已删语料；index/ 由 t3 清 |
| `Dockerfile`、`compose.yaml`、`docker/entrypoint.sh` | 重写/删除 | **t6** 负责（含 xjy_corpus.txt 残留引用清理） |
| `tests/test_text_utils.py` | `server/tests/` 迁移（断言不变的部分保留） | 迁移后删旧文件 |

### 10.2 SparseIndex 改造点（rag/index.py → sparse.py）

1. `IndexRow` 语义：`(chunk_id, tokens, doc_label, date)` —— 不再有「栏目」概念；`column_names` 数组改名 `doc_labels`；`mask_for` 的 column 过滤改为 doc 过滤。
2. `load()` 改 `np.load(dir/matrix.npz, mmap_mode="r")`；`save()` 不变（npy 未压缩）；版本号 2；meta 增 `kb_id`、`chunk_count`。
3. **打分路径重写**：删除 `bm25_matrix()/tfidf_matrix()` 全量物化；新增 `search(tokens, …)` 内部「按查询取列」实现（§4.1）。原 `ScoredRow` 输出结构与 `search()` 签名对外保持，单元测试公式一致性测试沿用（朴素 BM25 对照实现随迁移）。
4. `INDEX_VERSION` 升级意味着旧 index/ 目录不可加载——符合 REQ-CLEAN（旧索引本就要删）。

### 10.3 HybridRetriever 改造点（rag/retriever.py → hybrid.py）

1. 解耦全局 Settings：构造改 `HybridRetriever(kb, sparse: SparseIndex, dense: DenseIndex | None, params)`；`load()` 工厂按 kb.id 定位目录。
2. 回表改 SQLAlchemy `ChunkRepo.fetch_by_ids`（保留「同文档只留最高块」去重）。
3. `search()` 返回值升级为 `SearchOutcome`（含 no_hit、双路分数、heading_path/page 元数据）。
4. 时效分层（recent_years）**删除**（学校语料专用逻辑）；「年份增词」逻辑删除。
5. 增加融合层（RRF）与重排序 hook（默认 Null）。

### 10.4 迁移验收（t3 完成时）

`rag/`、`index/`、`sql/`、`scripts/`、`docker/entrypoint.sh` 已删除，根 `app.py` 已改造为启动 shim；学校机构名/域名/语料内容全仓零命中，`xjy_corpus.txt` 引用仅存于 docs/ 清理指引（REQ-CLEAN-01/02）；`server/tests` 中公式一致性测试通过；5k 块知识库 RSS < 800MB（metrics 采样）。

## 11. 并行开发契约（四任务如何不互相踩）

1. **api.yaml 是前后端唯一接口契约**：t4/t5 按 OpenAPI 生成类型与 mock；任何端点增改先提 PR 改 api.yaml（t2 归档后由 reviewer 把关），代码不得先于契约。
2. **WS-PROTOCOL.md 是实时通道唯一契约**；SSE 事件格式以 api.yaml chat 端点描述为准。
3. **DATA-MODEL.md 是 ORM 唯一契约**：t3 模型字段与 §3.2 命名一致；t4 不得假设未写入模型的字段。
4. **文件所有权**：server/（t3）、web/（t4）、desktop/（t5）、deploy/（t6）、docs/（契约变更走 t2 归档 + reviewer）；`web/dist/` 由 t4 产出，t5 构建时从 web/ 拷入，t6 镜像构建时同样引用。
5. **共享数据约定**：本地开发端口 8000（API）、5173（Vite dev，代理 /api 与 /api/ws 到 8000）；demo 样例统一放 deploy/samples/（t6 负责提供，t3 负责保证能入库）。
6. 变更流程：任何实现中发现契约歧义 → 在任务输出中记录「契约歧义 + 建议」，由 reviewer 裁决，不得私改语义。

## 12. 附：配置项总表（core/config.py 唯一来源，deploy/.env.example 镜像）

| 分组 | 配置项（默认） |
|---|---|
| 服务 | `APP_HOST=127.0.0.1` `APP_PORT=8000` `LOG_LEVEL=INFO` `WORKERS=4` |
| 数据库 | `DATABASE_URL=sqlite:///data/app.db`（MySQL 示例：`mysql+pymysql://user:pw@host:3306/rag`） |
| LLM | `LLM_BASE_URL=https://api.deepseek.com/v1` `LLM_API_KEY=` `LLM_MODEL=deepseek-chat` `LLM_TEMPERATURE=0.0` `LLM_MAX_TOKENS=2048` `LLM_TIMEOUT=120` |
| 嵌入 | `EMBEDDING_BASE_URL=`（空=禁用稠密）`EMBEDDING_API_KEY=` `EMBEDDING_MODEL=` `EMBEDDING_BATCH=64` |
| 检索 | `RETRIEVAL_TOP_K=5` `RETRIEVAL_ALPHA=0.6` `RETRIEVAL_SCORE_THRESHOLD=0.35` `BM25_K1=1.5` `BM25_B=0.75` `RRF_K=60` `RRF_W_SPARSE=1.0` `RRF_W_DENSE=1.0` `DENSE_MIN_COSINE=0.5` `MIN_DF=2` `MAX_FEATURES=400000` |
| 切块 | `CHUNK_SIZE=500` `CHUNK_OVERLAP=75` |
| 上传 | `MAX_UPLOAD_MB=50` `MAX_UNCOMPRESSED_MB=200` |
| 安全 | `ACCESS_TOKEN_MINUTES=30` `REFRESH_TOKEN_DAYS=7` `DEVICE_TOKEN_DAYS=90` `REGISTRATION_OPEN=false` `LOGIN_MAX_FAILURES=5` `LOGIN_COOLDOWN_MINUTES=15` `AUDIT_RETENTION_DAYS=90` `OCR_IDLE_UNLOAD_SECONDS=600` |
| 限流 | `RATE_LOGIN=5/min/IP` `RATE_REGISTER=3/h/IP` `RATE_CHAT=20/min/user` `RATE_UPLOAD=30/h/user` `RATE_GENERAL=120/min/IP`（可覆盖） |
| 品牌 | `BRAND_NAME=企业知识库` `BRAND_LOGO_URL=` |
| 部署 | `SITE_DOMAIN=` `ACME_EMAIL=` `LOCAL_HTTPS=selfsigned`（compose 层使用） |
