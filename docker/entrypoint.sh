#!/bin/sh
# ============================================================
# 容器启动脚本：等待 MySQL → （可选）构建知识库 → 启动应用
# 环境变量：
#   AUTO_BUILD_INDEX=true|false  是否在启动时自动灌入语料（幂等）
#   WAIT_DB_SECONDS              等待数据库的最长秒数，默认 120
# ============================================================
set -eu

AUTO_BUILD_INDEX="${AUTO_BUILD_INDEX:-true}"
WAIT_DB_SECONDS="${WAIT_DB_SECONDS:-120}"

echo "[entrypoint] DB target: ${DB_HOST:-db}:${DB_PORT:-3306}/${DB_NAME:-my_vector_db}"

if [ "$AUTO_BUILD_INDEX" = "true" ]; then
    echo "[entrypoint] waiting for MySQL (max ${WAIT_DB_SECONDS}s) ..."
    python - "$WAIT_DB_SECONDS" <<'PY'
import os
import sys
import time

import mysql.connector

deadline = time.time() + int(sys.argv[1])
config = {
    "host": os.getenv("DB_HOST", "db"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "connection_timeout": 5,
}

while time.time() < deadline:
    try:
        conn = mysql.connector.connect(**config)
        conn.close()
        print("[entrypoint] MySQL is ready")
        raise SystemExit(0)
    except Exception as exc:  # noqa: BLE001
        print(f"[entrypoint] not ready yet: {exc}", flush=True)
        time.sleep(3)

print("[entrypoint] MySQL still unreachable, starting app anyway", file=sys.stderr)
raise SystemExit(1)
PY

    echo "[entrypoint] building knowledge base (idempotent) ..."
    python scripts/build_index.py || echo "[entrypoint] WARNING: build_index failed, continuing"
fi

echo "[entrypoint] starting: $*"
exec "$@"
