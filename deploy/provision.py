#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG 项目在服务器上的环境准备：
1) 解包到 /www/wwwroot/rag
2) 建库 xjy_rag + 专用账号
3) 修 schema 以兼容 MariaDB 5.5（DATETIME 不支持 CURRENT_TIMESTAMP 默认值）
4) 生成 .env（保留原有 DEEPSEEK_API_KEY，替换数据库段）
"""
import os
import re
import secrets
import string
import subprocess
import sys

APP = "/www/wwwroot/rag"
SOCKET = "/www/server/diary-mysql/run/mysql.sock"
DB = "xjy_rag"
USER = "rag_user"


def run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True, **kw)


print("=== 1. 解包 ===")
os.makedirs(APP, exist_ok=True)
res = run(["tar", "-xzf", "/root/rag-deploy.tar.gz", "-C", APP])
if res.returncode != 0:
    print("解包失败:", res.stderr[-400:]); sys.exit(1)
print("  文件数:", run(["bash", "-lc", "find %s -type f | wc -l" % APP]).stdout.strip())

print("=== 2. 建库与账号 ===")
pw = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(28))
sql = (
    "CREATE DATABASE IF NOT EXISTS `{db}` DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;\n"
    "GRANT SELECT,INSERT,UPDATE,DELETE,CREATE,DROP,INDEX,ALTER,REFERENCES ON `{db}`.* TO '{u}'@'localhost' IDENTIFIED BY '{p}';\n"
    "GRANT SELECT,INSERT,UPDATE,DELETE,CREATE,DROP,INDEX,ALTER,REFERENCES ON `{db}`.* TO '{u}'@'127.0.0.1' IDENTIFIED BY '{p}';\n"
    "FLUSH PRIVILEGES;\n"
).format(db=DB, u=USER, p=pw)
res = run(["mysql", "--socket=" + SOCKET, "-uroot"], input=sql)
if res.returncode != 0:
    print("建库失败:", res.stderr[-400:]); sys.exit(1)
print("  数据库 %s 与账号 %s 就绪" % (DB, USER))

print("=== 3. 修 schema（MariaDB 5.5 兼容）===")
schema_path = os.path.join(APP, "sql", "schema.sql")
schema = open(schema_path, encoding="utf-8").read()
before = schema
schema = re.sub(
    r"`create_time`\s+DATETIME\s+NOT NULL DEFAULT CURRENT_TIMESTAMP",
    "`create_time`       TIMESTAMP        NOT NULL DEFAULT CURRENT_TIMESTAMP",
    schema,
)
if schema == before:
    print("  未匹配到 create_time 定义，请人工确认")
else:
    open(schema_path, "w", encoding="utf-8").write(schema)
    print("  create_time: DATETIME → TIMESTAMP（5.5 只允许一个自动时间列，本表仅此一个）")

print("=== 4. 生成 .env ===")
env_path = os.path.join(APP, ".env")
env = {}
if os.path.exists(env_path):
    for line in open(env_path, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()

env.update({
    "DB_HOST": "127.0.0.1",
    "DB_PORT": "3307",
    "DB_USER": USER,
    "DB_PASSWORD": pw,
    "DB_NAME": DB,
    "DB_TABLE": "doc_chunks",
    "GRADIO_SERVER_NAME": "127.0.0.1",
    "GRADIO_SERVER_PORT": "7860",
    "GRADIO_SHARE": "false",
    "LOG_LEVEL": "INFO",
})

lines = ["# 由部署脚本生成：保留原有大模型配置，替换数据库段"]
for k, v in env.items():
    lines.append("%s=%s" % (k, v))
open(env_path, "w", encoding="utf-8").write("\n".join(lines) + "\n")
os.chmod(env_path, 0o600)
print("  .env 已写入（含 API Key，权限 600，未在此输出）")
print("  大模型: %s @ %s" % (env.get("LLM_MODEL", "?"), env.get("LLM_API_URL", "?")))
print("  数据库: %s:%s/%s" % (env.get("DB_HOST"), env.get("DB_PORT"), env.get("DB_NAME")))
print("  API Key 长度: %d" % len(env.get("DEEPSEEK_API_KEY", "")))

print("=== 5. 目录授权 ===")
run(["chown", "-R", "www:www", APP])
run(["chmod", "750", APP])
print("  属主 www:www")
print("完成")
