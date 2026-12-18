# 数据模型（DATA-MODEL）

> 版本：1.0 ｜ 本文件是 ORM 模型的**唯一契约**：server/app/db/models.py 逐字段与本文件一致。术语见 GLOSSARY.md。

## 0. 通用约定

- ORM：SQLAlchemy 2.x（声明式 `DeclarativeBase`）；引擎默认 SQLite（`sqlite:///data/app.db`，WAL 模式、`PRAGMA foreign_keys=ON`、`check_same_thread=False`），`DATABASE_URL` 可切 MySQL 8（utf8mb4）。
- 主键：全部自增整数 `id`（对外 API 使用整数 id；磁盘文件名使用 UUID，与主键无关）。
- 时间：全部 **UTC 无时区 datetime**，写入 `datetime.now(timezone.utc)`；API 层序列化为 ISO-8601（`2026-12-17T07:00:35Z`）。
- 布尔：SQLAlchemy `Boolean`（SQLite 存 0/1，MySQL 存 TINYINT(1)）。
- JSON 字段：存 TEXT（`JSON` 类型 + `sa.text` 方言适配，避免 MySQL 版本差异）；大文本用 `Text`。
- 软删除：不采用；删除即物理删除 + 级联（审计日志保留已删资源的历史记录）。
- 迁移：`server/migrations/NNN_name.sql` 顺序执行，`schema_version` 表记录版本；首启执行到最新（内置迁移器，不引入 Alembic）。
- 索引命名：`ix_<table>_<col>`；唯一约束 `uq_<table>_<cols>`。

## 1. 表清单与关系

```
users 1──n refresh_tokens       users 1──n knowledge_bases(owner)
users 1──n kb_members n──1 knowledge_bases
users 1──n conversations n──1 knowledge_bases
users 1──n documents(created_by) n──1 knowledge_bases
documents 1──n chunks           knowledge_bases 1──n chunks(kb_id 冗余)
conversations 1──n messages     users 1──n audit_logs
jobs n──1 knowledge_bases(可空)
settings（独立键值表）
```

## 2. 表定义

### users（用户）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| id | Integer PK | 自增 | |
| username | String(32) | unique, not null | 仅 `[A-Za-z0-9_]{2,32}`（FR-AUTH 简化，中文用户名不再支持） |
| password_hash | String(255) | not null | `scrypt$N$r$p$salt$digest` 格式（SECURITY.md §4） |
| role | String(16) | default "member" | `admin` / `member` |
| is_active | Boolean | default True | 禁用即踢下线 |
| created_at | DateTime | not null, UTC | |
| last_login_at | DateTime | nullable | 登录成功时更新 |

### refresh_tokens（刷新令牌，含设备令牌）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| id | Integer PK | 自增 | |
| user_id | FK users.id | not null, ondelete=CASCADE | |
| token_hash | String(64) | unique, not null | SHA-256(hex) 摘要，**绝不存明文** |
| kind | String(16) | default "web" | `web` / `device`（设备令牌） |
| device_id | String(64) | nullable | kind=device 时为 UUID；web 时可为会话标识 |
| device_name | String(128) | default "" | 桌面端主机名等 |
| family_id | String(64) | not null | 家族标识：轮换时同族，重用检测触发整族吊销 |
| expires_at | DateTime | not null | web 7 天 / device 90 天（可配置） |
| revoked_at | DateTime | nullable | 非空即失效 |
| last_used_at | DateTime | nullable | 轮换时更新 |
| created_at | DateTime | not null | |

索引：`ix_refresh_tokens_user`、`uq_refresh_tokens_token_hash`。

### knowledge_bases（知识库）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| id | Integer PK | | |
| name | String(100) | not null, unique（实例内） | |
| description | String(500) | default "" | |
| owner_id | FK users.id | not null, ondelete=CASCADE | 所有者 |
| chunk_size | Integer | default 500 | 100~2000 |
| chunk_overlap | Integer | default 75 | 0~chunk_size/2 |
| top_k | Integer | default 5 | 库级覆盖（0=用全局） |
| rrf_w_sparse | Float | default 1.0 | 融合权重 |
| rrf_w_dense | Float | default 1.0 | |
| index_status | String(16) | default "empty" | `empty/ready/stale/rebuilding` |
| last_indexed_at | DateTime | nullable | 最近一次成功重建 |
| created_at / updated_at | DateTime | not null | |

### kb_members（知识库成员）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| kb_id | FK knowledge_bases.id | PK, ondelete=CASCADE | |
| user_id | FK users.id | PK, ondelete=CASCADE | |
| role | String(16) | not null | `editor` / `viewer`（owner 不在此表） |
| created_at | DateTime | not null | |

### documents（文档）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| id | Integer PK | | |
| kb_id | FK knowledge_bases.id | not null, ondelete=CASCADE | |
| stored_name | String(255) | not null | 磁盘文件名 `uuid.ext`，与用户输入解耦 |
| original_name | String(255) | not null | 仅展示用（已做换行/控制字符清洗） |
| file_kind | String(16) | not null | `pdf/docx/xlsx/pptx/txt/md/csv/image` |
| mime_type | String(127) | | 探测所得 MIME |
| file_size | Integer | not null | 字节 |
| sha256 | String(64) | not null | 内容指纹，重复上传去重依据 |
| status | String(16) | not null, default "processing" | `processing/ready/failed` |
| error_message | String(500) | default "" | failed 时原因 |
| chunk_count | Integer | default 0 | ready 后实际块数 |
| page_count | Integer | default 0 | 页数（文本类为 0） |
| ocr_used | Boolean | default False | 是否使用 OCR |
| created_by | FK users.id | nullable, ondelete=SET NULL | 上传人（用户删除后文档保留） |
| created_at / updated_at | DateTime | not null | |

索引：`ix_documents_kb`、`uq_documents_kb_sha256`（kb 内内容去重）。

### chunks（文本块）

| 字段 | 类型 | 约束/默认 | 说明 |
|---|---|---|---|
| id | Integer PK | | 稀疏索引 row_ids 指向此 id |
| kb_id | FK knowledge_bases.id | not null, ondelete=CASCADE | 冗余：检索作用域过滤与流式扫描 |
| doc_id | FK documents.id | not null, ondelete=CASCADE | |
| chunk_index | Integer | not null | 文档内序号，`uq(doc_id, chunk_index)` |
| content | Text | not null | 块文本（不含标题行，标题在 heading_path） |
| content_hash | String(64) | not null | SHA-256，幂等入库依据 |
| heading_path | Text | default "[]" | JSON 数组字符串，如 `["产品手册","安装部署"]` |
| page | Integer | default 0 | 页码（1 起；文本类为 0） |
| created_at | DateTime | not null | |

索引：`ix_chunks_doc`、`ix_chunks_kb`、`uq_chunks_doc_index`。

### conversations / messages（会话与消息）

conversations：`id`、`user_id`(FK CASCADE)、`kb_id`(FK CASCADE)、`title`(String(120), default "新会话")、`created_at/updated_at`。
索引：`ix_conversations_user`。

messages：`id`、`conversation_id`(FK CASCADE)、`role`(String(16)：`user/assistant`)、`content`(Text)、`sources_json`(Text, default "[]"，assistant 消息的引用快照)、`created_at`。
索引：`ix_messages_conversation`。

### audit_logs（审计日志）

`id`、`user_id`(nullable, ondelete=SET NULL)、`username`(String(32)，快照，防用户删除后失联)、`action`(String(64)，枚举见 SECURITY.md §10)、`resource_type`(String(32))、`resource_id`(String(64))、`ip`(String(45))、`user_agent`(String(255))、`detail_json`(Text)、`success`(Boolean)、`created_at`。
索引：`ix_audit_created`、`ix_audit_user`、`ix_audit_action`。默认保留 90 天，admin 可清理。

### settings（系统设置，键值）

`key`(String(64) PK)、`value`(Text)、`is_secret`(Boolean)、`updated_at`、`updated_by`(nullable)。
密钥类设置（llm_api_key、embedding_api_key）`is_secret=true`，值为 Fernet 密文（SECURITY.md §9），接口回显打码。

### jobs（后台任务）

`id`、`kb_id`(nullable FK)、`kind`(String(32)：`ingest_doc/rebuild_index`)、`target`(String(64)：doc_id 或 "kb")、`status`(String(16)：`pending/running/done/failed`)、`progress`(Integer 0~100)、`stage`(String(64)：parse/chunk/embed/index/swap)、`error_message`(String(500))、`created_at`、`finished_at`(nullable)。
索引：`ix_jobs_kb`、`ix_jobs_status`。

## 3. 磁盘布局（data/，全部随备份卷）

```
data/
├── app.db                        # SQLite（或走 MySQL 时不存在）
├── secrets/                      # 0600 目录
│   ├── master.key                # 32B 主密钥（Fernet 用）
│   ├── jwt_private.pem           # RS256 私钥（PKCS8，0600）
│   └── jwt_public.pem
├── kbs/
│   └── <kb_id>/
│       ├── files/<doc_uuid>.<ext>          # 原文件（按 doc id 目录）
│       ├── index/{vocab.txt,matrix.npz,meta.json}   # 稀疏索引 v2
│       └── dense/{vectors.f16.npy,ids.npy,meta.json} # 稠密向量（float16 量化、mmap 加载，可选）
└── tmp/                          # 上传暂存与索引构建 .tmp-<uuid>/（完成后清理）
```

**文件命名铁律**：所有磁盘路径只由服务端生成的 id/uuid 拼成（`kb_id` 为整数、文件名 `uuid.ext` 且扩展名取自白名单映射而非用户输入）；写/读路径前经 `resolve()` 后校验前缀属于 `data/kbs/` 或 `data/tmp/`（路径穿越防护，SECURITY.md §8）。

## 4. 跨库兼容规则（SQLite ⇄ MySQL）

1. 建表只依赖 SQLAlchemy 方言共同子集：不用 MySQL 特有类型；JSON 用 TEXT；布尔用 Boolean 方言映射。
2. 批量写入统一 `insert(..., execution_options=)` 与 ORM bulk；`INSERT IGNORE`/`ON DUPLICATE` 语义用「查重 + 插入」或方言分支封装在 repo 层，service 不感知。
3. 排序分页统一 `ORDER BY id DESC` + `LIMIT/OFFSET`。
4. 连接池：SQLite 与 MySQL 统一使用 `QueuePool`（`pool_pre_ping=True`；MySQL `pool_size=10`，SQLite 用小池，多 worker 下更稳）。
5. 切库只需改 `DATABASE_URL` + 执行一次迁移；验收：同一测试套件在两库各跑通（t7 门禁，MySQL 用例可用 Docker 起库）。

## 5. 统计口径（/api/admin/stats 与 /metrics 共同口径）

- 文档数/块数：按 `documents.status='ready'` 聚合；问答数 = messages.role='assistant' 计数；索引大小 = 稀疏目录字节 + 稠密目录字节；任务队列 = jobs.status IN (pending, running)。
- /metrics 指标清单（Prometheus 文本，admin 鉴权）：`process_resident_memory_bytes`、`process_virtual_memory_bytes`、`kb_chunk_count{kb_id}`、`kb_index_size_bytes{kb_id}`、`kb_dense_size_bytes{kb_id}`、`jobs_active`、`jobs_queue_length`、`http_requests_total{route,status}`、`http_request_duration_seconds`（histogram）、`llm_requests_total{ok}`、`llm_latency_seconds`、`rate_limit_rejections_total`、`ws_connections_active`、`ocr_model_loaded`。
