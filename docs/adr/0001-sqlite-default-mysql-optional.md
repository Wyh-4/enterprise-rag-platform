# 0001 — SQLite 为默认存储，MySQL 8 可选（经 SQLAlchemy）

平台是每家公司独立部署的单实例产品，单实例数据量预计为几千到几万文本块；我们决定默认使用 SQLite（WAL 模式，单文件 `data/app.db`），同时通过 SQLAlchemy 与 `DATABASE_URL` 保留 MySQL 8 切换能力。选择 SQLite 的理由是：零运维（备份=拷一个文件）、部署面最小（compose 无需附带数据库容器）、与「一家公司一个实例」的规模匹配；保留 MySQL 的理由是：部分公司已有 DBA 体系与既有 MySQL 集群，必须提供合规落点。

**Considered Options**：① 全 MySQL（沿袭旧系统 mysql-connector 直连）——被否决：单实例部署被拖入额外运维负担，且旧直连层无 ORM、难以扩展；② 全 SQLite——被否决：丢掉 MySQL 客户群体；③ SQLite 默认 + MySQL 可选——选中，代价是建表与查询必须留在两库共同子集（DATA-MODEL.md §4 的兼容规则即为该代价的显式化）。

**Consequences**：不得使用方言专属特性（JSON 存 TEXT、布尔走 Boolean 映射）；切库必须能跑同一套测试（t7 门禁）。
