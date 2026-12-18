# WebSocket 实时通信协议（WS-PROTOCOL）

> 版本：1.0 ｜ 本文件是 `/api/ws` 通道的**唯一契约**：服务端（t3）、Web 端（t4）、桌面端（t5）三方实现必须与本文件逐字段一致；api.yaml 中 `/api/ws` 路径条目引用本文件。术语见 GLOSSARY.md。

## 1. 连接

- 端点：`wss://<实例域名>/api/ws`（生产必须 wss；本地开发 `ws://127.0.0.1:8000/api/ws`）。
- 鉴权（二选一，必须成功其一）：
  1. 查询参数：`/api/ws?token=<access_token>`；
  2. 连接后 **10 秒内**发送首条消息 `{"type":"auth","data":{"token":"<access_token>"}}`。
- 服务端响应 `auth_ok`（含 `user_id`、`role`、`server_time`）；失败发送 `auth_fail` 后以 close code **4401** 关闭。令牌过期/用户禁用：**4403** 关闭（客户端清令牌回登录页）。
- 心跳：客户端每 **25s** 发送 `{"type":"ping","data":{}}`，服务端回 `pong`（data 含 `server_time`）；服务端 **60s** 未收到任何消息即断开（close 1000 语义，客户端静默重连）。
- 断线重连：客户端指数退避 `1s→2s→4s→…→30s`（封顶）+ 随机抖动 ±20%，无限重试；重连成功后**重新发送 subscribe 并调用 REST 补齐断线期间状态**（见 §2）。

## 2. 可靠性语义（实现必须遵守）

1. **REST 是事实来源**：WS 只做通知。断线期间错过的事件不重放；客户端重连后必须按事件类型拉取 REST 补齐：
   - `job.progress` 错过 → `GET /api/admin/jobs?target=…`（或文档详情）取最终状态；
   - `doc.status` 错过 → `GET /api/kb/{id}/docs/{doc_id}`；
   - `kb.index` 错过 → `GET /api/kb/{id}` 的 index_status。
2. 事件可重复、可乱序：客户端按 `ts` 丢弃过期事件（`ts` 早于本地已应用的最新同类事件则不处理）。
3. 服务端不缓存消息（内存预算约束）：消息即发即弃，队列满（每连接 256 条）时丢弃最旧并记 metrics。

## 3. 消息信封与类型总表

所有消息 JSON 文本帧（一帧一条完整消息，不得跨帧拼接）：

```json
{ "type": "<type>", "data": { ... }, "ts": "2026-12-17T07:00:35Z" }
```

`type` 唯一标识语义；`data` 为对象；`ts` 为服务端 UTC 时间（客户端→服务端消息可省略）。

### 3.1 客户端 → 服务端

| type | data | 说明 |
|---|---|---|
| `auth` | `{token}` | 连接后首条鉴权（§1） |
| `ping` | `{}` | 心跳 |
| `subscribe` | `{topics: ["kb:<id>", "doc:<id>", …]}` | 订阅；**幂等**；未订阅前默认仅收本人级事件（job/notification 本人相关） |
| `unsubscribe` | `{topics: [...]}` | 退订，幂等 |

### 3.2 服务端 → 客户端

| type | data | 触发时机 |
|---|---|---|
| `auth_ok` | `{user_id, role, server_time}` | 鉴权成功 |
| `auth_fail` | `{reason}` | 鉴权失败（随后 4401） |
| `pong` | `{server_time}` | 心跳应答 |
| `job.progress` | `{job_id, kb_id, kind, target, status, progress(0-100), stage, message}` | 文档解析/索引构建进度变化（≥1% 步进或阶段切换时发） |
| `doc.status` | `{kb_id, doc_id, status, chunk_count?, error_message?}` | 文档状态机迁移（processing→ready/failed） |
| `kb.index` | `{kb_id, index_status, chunk_count?}` | 知识库索引状态迁移（stale→rebuilding→ready） |
| `notification` | `{level: "info"|"warning"|"critical", code, message, resource_type?, resource_id?}` | 任务完成/失败、索引就绪、磁盘/配额预警、管理员动作通知 |
| `presence` | `{user_id, username, online: true|false}` | 用户上线/离线（默认只发给 admin；admin 仪表用） |
| `server.shutdown` | `{reason}` | 服务端优雅停机预告（客户端静默重连等待） |

事件节流：`job.progress` 每连接每秒最多 5 条（服务端合并）。

## 4. 订阅与授权矩阵

| 事件 | 可见范围 |
|---|---|
| `job.progress` / `notification`（任务类） | 任务发起人 + 该知识库 editor/owner + admin |
| `doc.status` / `kb.index` | 该知识库全体成员（含 viewer）+ admin |
| `presence` | 仅 admin |
| 通知类（磁盘/配额/系统） | admin；用户本人相关（改密、设备撤销）只发本人 |

订阅非法主题（无权限知识库）→ 服务端静默忽略（不报错不泄露存在性）。

## 5. 与 SSE 的分工（勿混用）

| 场景 | 通道 |
|---|---|
| 问答 token 流（打字机）、sources、done/error | SSE（`POST /api/kb/{id}/chat`，格式见 api.yaml） |
| 上传/重建进度、通知、在线状态、心跳 | WS（本协议） |

桌面端与 Web 端使用同一套实现语义；桌面端断网重连后按 §2 补齐。

## 6. 测试契约（t7 验收要点）

1. 无令牌连接 → auth_fail + close 4401；10 秒不鉴权 → 服务端主动断开。
2. 心跳缺失 60s → 断开；25s ping → pong。
3. 上传文档 → 客户端收到 ≥3 条 job.progress（parse/chunk/index 阶段）与 doc.status=ready。
4. 断网重连 → 重订阅生效、REST 补齐后界面状态与事实一致。
5. 撤销设备令牌 → 该连接下次心跳后 close 4403。
6. 事件重复/乱序样本 → 客户端幂等处理不崩溃（单测）。
