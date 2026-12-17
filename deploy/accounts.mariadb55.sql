-- ============================================================
-- 账号 / 个人知识库片段 / 对话历史 建表脚本
-- 由 rag.accounts.ensure_account_schema() 自动执行（幂等），一般无需手动跑。
--
-- 【本副本针对 MariaDB 5.5 调整，原文见 sql/accounts.sql.orig】
-- 5.5 的两个限制：
--   1) DATETIME 不支持 CURRENT_TIMESTAMP 作为默认值 → 改用 TIMESTAMP
--   2) 一张表只允许一个 TIMESTAMP 自动列 → 第二列 update_time 用触发器维护
-- ============================================================

CREATE TABLE IF NOT EXISTS `rag_users` (
    `id`            INT UNSIGNED    NOT NULL AUTO_INCREMENT COMMENT '用户主键',
    `username`      VARCHAR(64)     NOT NULL               COMMENT '登录名',
    `password_hash` VARCHAR(255)    NOT NULL               COMMENT 'PBKDF2 密码摘要',
    `role`          VARCHAR(16)     NOT NULL DEFAULT 'user' COMMENT '角色：user / admin',
    `is_active`     TINYINT(1)      NOT NULL DEFAULT 1      COMMENT '1 启用，0 禁用',
    `create_time`   TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '注册时间',
    `last_login`    DATETIME        DEFAULT NULL            COMMENT '最近登录时间',
    PRIMARY KEY (`id`),
    UNIQUE KEY `uk_username` (`username`)
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '系统用户';

CREATE TABLE IF NOT EXISTS `rag_user_snippets` (
    `id`          INT UNSIGNED    NOT NULL AUTO_INCREMENT COMMENT '片段主键',
    `user_id`     INT UNSIGNED    NOT NULL               COMMENT '所属用户',
    `title`       VARCHAR(120)    NOT NULL DEFAULT ''     COMMENT '标题',
    `source`      VARCHAR(255)    NOT NULL DEFAULT ''     COMMENT '来源说明',
    `content`     LONGTEXT        NOT NULL               COMMENT '片段正文',
    `create_time` TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` DATETIME        NOT NULL DEFAULT '1970-01-02 00:00:00' COMMENT '更新时间（触发器维护）',
    PRIMARY KEY (`id`),
    KEY `idx_snippet_user` (`user_id`),
    CONSTRAINT `fk_snippet_user` FOREIGN KEY (`user_id`)
        REFERENCES `rag_users` (`id`) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '用户个人知识库片段（仅管理，不参与公共检索）';

CREATE TABLE IF NOT EXISTS `rag_conversations` (
    `id`          INT UNSIGNED    NOT NULL AUTO_INCREMENT COMMENT '会话主键',
    `user_id`     INT UNSIGNED    NOT NULL               COMMENT '所属用户',
    `title`       VARCHAR(120)    NOT NULL DEFAULT '新会话' COMMENT '会话标题',
    `create_time` TIMESTAMP       NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` DATETIME        NOT NULL DEFAULT '1970-01-02 00:00:00' COMMENT '最近更新时间（触发器维护）',
    PRIMARY KEY (`id`),
    KEY `idx_conversation_user` (`user_id`),
    CONSTRAINT `fk_conversation_user` FOREIGN KEY (`user_id`)
        REFERENCES `rag_users` (`id`) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '用户问答会话';

CREATE TABLE IF NOT EXISTS `rag_messages` (
    `id`              INT UNSIGNED NOT NULL AUTO_INCREMENT COMMENT '消息主键',
    `conversation_id` INT UNSIGNED NOT NULL               COMMENT '所属会话',
    `role`            VARCHAR(16)  NOT NULL               COMMENT 'user / assistant',
    `content`         LONGTEXT     NOT NULL               COMMENT '消息正文',
    `create_time`     TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '写入时间',
    PRIMARY KEY (`id`),
    KEY `idx_message_conversation` (`conversation_id`),
    CONSTRAINT `fk_message_conversation` FOREIGN KEY (`conversation_id`)
        REFERENCES `rag_conversations` (`id`) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '会话消息';

-- ---- 触发器：补齐 5.5 不支持的 ON UPDATE CURRENT_TIMESTAMP ----
DROP TRIGGER IF EXISTS `trg_snippets_bi`;
CREATE TRIGGER `trg_snippets_bi` BEFORE INSERT ON `rag_user_snippets` FOR EACH ROW SET NEW.update_time = NOW();

DROP TRIGGER IF EXISTS `trg_snippets_bu`;
CREATE TRIGGER `trg_snippets_bu` BEFORE UPDATE ON `rag_user_snippets` FOR EACH ROW SET NEW.update_time = NOW();

DROP TRIGGER IF EXISTS `trg_conversations_bi`;
CREATE TRIGGER `trg_conversations_bi` BEFORE INSERT ON `rag_conversations` FOR EACH ROW SET NEW.update_time = NOW();

DROP TRIGGER IF EXISTS `trg_conversations_bu`;
CREATE TRIGGER `trg_conversations_bu` BEFORE UPDATE ON `rag_conversations` FOR EACH ROW SET NEW.update_time = NOW();
