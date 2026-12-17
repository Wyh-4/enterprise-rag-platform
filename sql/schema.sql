-- ============================================================
-- xjy 站点语料 RAG 系统 —— 文档块表
-- 用法（由程序自动执行，一般无需手动跑）：
--   python scripts/build_index.py --reset
-- 手动执行：
--   mysql -u root -p < sql/schema.sql
-- 说明：{table} 为表名占位符（来自 .env 的 DB_TABLE），
--       由 rag/db.py 在执行前替换；手动执行时请自行改成实际表名。
-- ============================================================

CREATE TABLE IF NOT EXISTS `{table}` (
    `id`            BIGINT UNSIGNED  NOT NULL AUTO_INCREMENT COMMENT '自增主键',
    `doc_id`        INT UNSIGNED     NOT NULL DEFAULT 0      COMMENT '文档在语料中的序号',
    `chunk_index`   SMALLINT UNSIGNED NOT NULL DEFAULT 0     COMMENT '块在文档内的序号',
    `title`         VARCHAR(512)     NOT NULL DEFAULT ''     COMMENT '文档标题',
    `column_name`   VARCHAR(255)     NOT NULL DEFAULT ''     COMMENT '站点栏目',
    `publish_date`  DATE             NULL                    COMMENT '发布日期',
    `source_url`    VARCHAR(768)     NOT NULL DEFAULT ''     COMMENT '原文链接',
    `source`        VARCHAR(255)     NOT NULL DEFAULT ''     COMMENT '来源标注（栏目或域名）',
    `content`       MEDIUMTEXT       NOT NULL                COMMENT '文本块内容',
    `content_hash`  CHAR(64)         NOT NULL                COMMENT '内容 SHA-256',
    `create_time`   DATETIME         NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '入库时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_doc_chunk` (`doc_id`, `chunk_index`),
    KEY `idx_column` (`column_name`),
    KEY `idx_date` (`publish_date`),
    KEY `idx_content_hash` (`content_hash`)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = 'RAG 知识库文档块';

-- 升级说明：
-- 1. 旧版（无人机语料）表结构没有 doc_id / column_name / publish_date / source_url 列，
--    且唯一键是 content_hash。旧表请直接删掉重建：
--      python scripts/build_index.py --reset
-- 2. 每篇文档的 (doc_id, chunk_index) 唯一，因此重复导入同一语料是幂等的。
