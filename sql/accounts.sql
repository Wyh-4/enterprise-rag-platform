-- ============================================================
-- 账号 / 个人知识库片段 / 对话历史 建表脚本
-- 由 rag.accounts.ensure_account_schema() 自动执行（幂等），一般无需手动跑。
-- 手动执行：mysql -u root -p <库名> < sql/accounts.sql
-- 说明：本脚本使用固定表名，不受 .env 的 DB_TABLE 影响。
-- ============================================================

CREATE TABLE IF NOT EXISTS `rag_users` (
    `id`            INT UNSIGNED    NOT NULL AUTO_INCREMENT COMMENT '用户主键',
    `username`      VARCHAR(64)     NOT NULL               COMMENT '登录名',
    `password_hash` VARCHAR(255)    NOT NULL               COMMENT 'PBKDF2 密码摘要',
    `role`          VARCHAR(16)     NOT NULL DEFAULT 'user' COMMENT '角色：user / admin',
    `is_active`     TINYINT(1)      NOT NULL DEFAULT 1      COMMENT '1 启用，0 禁用',
    `create_time`   DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '注册时间',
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
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                  ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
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
    `create_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
    `update_time` DATETIME        NOT NULL DEFAULT CURRENT_TIMESTAMP
                                  ON UPDATE CURRENT_TIMESTAMP COMMENT '最近更新时间',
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
    `create_time`     DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '写入时间',
    PRIMARY KEY (`id`),
    KEY `idx_message_conversation` (`conversation_id`),
    CONSTRAINT `fk_message_conversation` FOREIGN KEY (`conversation_id`)
        REFERENCES `rag_conversations` (`id`) ON DELETE CASCADE
) ENGINE = InnoDB DEFAULT CHARSET = utf8mb4 COLLATE = utf8mb4_unicode_ci
  COMMENT = '会话消息';