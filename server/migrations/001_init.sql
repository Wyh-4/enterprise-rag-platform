-- 001 初始建表：与 server/app/db/models.py（docs/DATA-MODEL.md）逐字段一致。
-- 语法：`-- @sqlite` 与 `-- @mysql` 分段标记方言专属 DDL；无标记语句两库通用。
-- 内置迁移器（db/session.py run_migrations）顺序执行并记录 schema_version。

-- @sqlite
CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username VARCHAR(32) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(16) NOT NULL DEFAULT 'member',
    is_active BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL,
    last_login_at DATETIME NULL
);

-- @mysql
CREATE TABLE users (
    id INT PRIMARY KEY AUTO_INCREMENT,
    username VARCHAR(32) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role VARCHAR(16) NOT NULL DEFAULT 'member',
    is_active TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL,
    last_login_at DATETIME NULL
);

CREATE UNIQUE INDEX uq_users_username ON users (username);

-- @sqlite
CREATE TABLE refresh_tokens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash VARCHAR(64) NOT NULL,
    kind VARCHAR(16) NOT NULL DEFAULT 'web',
    device_id VARCHAR(64) NULL,
    device_name VARCHAR(128) NOT NULL DEFAULT '',
    family_id VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    revoked_at DATETIME NULL,
    last_used_at DATETIME NULL,
    created_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE refresh_tokens (
    id INT PRIMARY KEY AUTO_INCREMENT,
    user_id INT NOT NULL,
    token_hash VARCHAR(64) NOT NULL,
    kind VARCHAR(16) NOT NULL DEFAULT 'web',
    device_id VARCHAR(64) NULL,
    device_name VARCHAR(128) NOT NULL DEFAULT '',
    family_id VARCHAR(64) NOT NULL,
    expires_at DATETIME NOT NULL,
    revoked_at DATETIME NULL,
    last_used_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_refresh_tokens_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_refresh_tokens_token_hash ON refresh_tokens (token_hash);
CREATE INDEX ix_refresh_tokens_user ON refresh_tokens (user_id);
CREATE INDEX ix_refresh_tokens_device ON refresh_tokens (device_id);
CREATE INDEX ix_refresh_tokens_family ON refresh_tokens (family_id);

-- @sqlite
CREATE TABLE knowledge_bases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(500) NOT NULL DEFAULT '',
    owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chunk_size INTEGER NOT NULL DEFAULT 500,
    chunk_overlap INTEGER NOT NULL DEFAULT 75,
    top_k INTEGER NOT NULL DEFAULT 5,
    rrf_w_sparse FLOAT NOT NULL DEFAULT 1.0,
    rrf_w_dense FLOAT NOT NULL DEFAULT 1.0,
    index_status VARCHAR(16) NOT NULL DEFAULT 'empty',
    last_indexed_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE knowledge_bases (
    id INT PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(100) NOT NULL,
    description VARCHAR(500) NOT NULL DEFAULT '',
    owner_id INT NOT NULL,
    chunk_size INT NOT NULL DEFAULT 500,
    chunk_overlap INT NOT NULL DEFAULT 75,
    top_k INT NOT NULL DEFAULT 5,
    rrf_w_sparse FLOAT NOT NULL DEFAULT 1.0,
    rrf_w_dense FLOAT NOT NULL DEFAULT 1.0,
    index_status VARCHAR(16) NOT NULL DEFAULT 'empty',
    last_indexed_at DATETIME NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT fk_kb_owner FOREIGN KEY (owner_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX uq_kb_name ON knowledge_bases (name);

-- @sqlite
CREATE TABLE kb_members (
    kb_id INTEGER NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (kb_id, user_id)
);

-- @mysql
CREATE TABLE kb_members (
    kb_id INT NOT NULL,
    user_id INT NOT NULL,
    role VARCHAR(16) NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (kb_id, user_id),
    CONSTRAINT fk_kbm_kb FOREIGN KEY (kb_id) REFERENCES knowledge_bases (id) ON DELETE CASCADE,
    CONSTRAINT fk_kbm_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- @sqlite
CREATE TABLE documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kb_id INTEGER NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    stored_name VARCHAR(255) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    file_kind VARCHAR(16) NOT NULL,
    mime_type VARCHAR(127) NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL DEFAULT 0,
    sha256 VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'processing',
    error_message VARCHAR(500) NOT NULL DEFAULT '',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    page_count INTEGER NOT NULL DEFAULT 0,
    ocr_used BOOLEAN NOT NULL DEFAULT 0,
    created_by INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE documents (
    id INT PRIMARY KEY AUTO_INCREMENT,
    kb_id INT NOT NULL,
    stored_name VARCHAR(255) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    file_kind VARCHAR(16) NOT NULL,
    mime_type VARCHAR(127) NOT NULL DEFAULT '',
    file_size INT NOT NULL DEFAULT 0,
    sha256 VARCHAR(64) NOT NULL,
    status VARCHAR(16) NOT NULL DEFAULT 'processing',
    error_message VARCHAR(500) NOT NULL DEFAULT '',
    chunk_count INT NOT NULL DEFAULT 0,
    page_count INT NOT NULL DEFAULT 0,
    ocr_used TINYINT(1) NOT NULL DEFAULT 0,
    created_by INT NULL,
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT fk_docs_kb FOREIGN KEY (kb_id) REFERENCES knowledge_bases (id) ON DELETE CASCADE,
    CONSTRAINT fk_docs_creator FOREIGN KEY (created_by) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_documents_kb ON documents (kb_id);
CREATE UNIQUE INDEX uq_documents_kb_sha256 ON documents (kb_id, sha256);

-- @sqlite
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kb_id INTEGER NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    heading_path TEXT NOT NULL DEFAULT '[]',
    page INTEGER NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE chunks (
    id INT PRIMARY KEY AUTO_INCREMENT,
    kb_id INT NOT NULL,
    doc_id INT NOT NULL,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    heading_path TEXT NOT NULL,
    page INT NOT NULL DEFAULT 0,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_chunks_kb FOREIGN KEY (kb_id) REFERENCES knowledge_bases (id) ON DELETE CASCADE,
    CONSTRAINT fk_chunks_doc FOREIGN KEY (doc_id) REFERENCES documents (id) ON DELETE CASCADE
);

CREATE INDEX ix_chunks_doc ON chunks (doc_id);
CREATE INDEX ix_chunks_kb ON chunks (kb_id);
CREATE UNIQUE INDEX uq_chunks_doc_index ON chunks (doc_id, chunk_index);

-- @sqlite
CREATE TABLE conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kb_id INTEGER NOT NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    title VARCHAR(120) NOT NULL DEFAULT '新会话',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE conversations (
    id INT PRIMARY KEY AUTO_INCREMENT,
    user_id INT NOT NULL,
    kb_id INT NOT NULL,
    title VARCHAR(120) NOT NULL DEFAULT '新会话',
    created_at DATETIME NOT NULL,
    updated_at DATETIME NOT NULL,
    CONSTRAINT fk_conv_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_conv_kb FOREIGN KEY (kb_id) REFERENCES knowledge_bases (id) ON DELETE CASCADE
);

CREATE INDEX ix_conversations_user ON conversations (user_id);

-- @sqlite
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    sources_json TEXT NOT NULL DEFAULT '[]',
    created_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE messages (
    id INT PRIMARY KEY AUTO_INCREMENT,
    conversation_id INT NOT NULL,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    sources_json TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_msg_conv FOREIGN KEY (conversation_id) REFERENCES conversations (id) ON DELETE CASCADE
);

CREATE INDEX ix_messages_conversation ON messages (conversation_id);

-- @sqlite
CREATE TABLE audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NULL REFERENCES users(id) ON DELETE SET NULL,
    username VARCHAR(32) NOT NULL DEFAULT '',
    action VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NOT NULL DEFAULT '',
    resource_id VARCHAR(64) NOT NULL DEFAULT '',
    ip VARCHAR(45) NOT NULL DEFAULT '',
    user_agent VARCHAR(255) NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '',
    success BOOLEAN NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL
);

-- @mysql
CREATE TABLE audit_logs (
    id INT PRIMARY KEY AUTO_INCREMENT,
    user_id INT NULL,
    username VARCHAR(32) NOT NULL DEFAULT '',
    action VARCHAR(64) NOT NULL,
    resource_type VARCHAR(32) NOT NULL DEFAULT '',
    resource_id VARCHAR(64) NOT NULL DEFAULT '',
    ip VARCHAR(45) NOT NULL DEFAULT '',
    user_agent VARCHAR(255) NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL,
    success TINYINT(1) NOT NULL DEFAULT 1,
    created_at DATETIME NOT NULL,
    CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_audit_created ON audit_logs (created_at);
CREATE INDEX ix_audit_user ON audit_logs (user_id);
CREATE INDEX ix_audit_action ON audit_logs (action);

-- @sqlite
CREATE TABLE settings (
    key VARCHAR(64) PRIMARY KEY,
    value TEXT NOT NULL DEFAULT '',
    is_secret BOOLEAN NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL,
    updated_by INTEGER NULL REFERENCES users(id) ON DELETE SET NULL
);

-- @mysql
CREATE TABLE settings (
    `key` VARCHAR(64) PRIMARY KEY,
    `value` TEXT NOT NULL,
    is_secret TINYINT(1) NOT NULL DEFAULT 0,
    updated_at DATETIME NOT NULL,
    updated_by INT NULL,
    CONSTRAINT fk_settings_updater FOREIGN KEY (updated_by) REFERENCES users (id) ON DELETE SET NULL
);

-- @sqlite
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kb_id INTEGER NULL REFERENCES knowledge_bases(id) ON DELETE CASCADE,
    kind VARCHAR(32) NOT NULL,
    target VARCHAR(64) NOT NULL DEFAULT '',
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    progress INTEGER NOT NULL DEFAULT 0,
    stage VARCHAR(64) NOT NULL DEFAULT 'queued',
    error_message VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    finished_at DATETIME NULL
);

-- @mysql
CREATE TABLE jobs (
    id INT PRIMARY KEY AUTO_INCREMENT,
    kb_id INT NULL,
    kind VARCHAR(32) NOT NULL,
    target VARCHAR(64) NOT NULL DEFAULT '',
    status VARCHAR(16) NOT NULL DEFAULT 'pending',
    progress INT NOT NULL DEFAULT 0,
    stage VARCHAR(64) NOT NULL DEFAULT 'queued',
    error_message VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL,
    finished_at DATETIME NULL,
    CONSTRAINT fk_jobs_kb FOREIGN KEY (kb_id) REFERENCES knowledge_bases (id) ON DELETE CASCADE
);

CREATE INDEX ix_jobs_kb ON jobs (kb_id);
CREATE INDEX ix_jobs_status ON jobs (status);
