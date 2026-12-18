#!/bin/sh
# ============================================================
# 容器入口：以 root 启动 → 修正 bind mount 数据目录属主 →
#            预生成密钥（避免多 worker 并发首启的 check-then-write 竞态）→
#            降权到 raguser 运行应用
# 背景：./data 由 compose 首次以 root 创建，容器内应用用户（uid 10001）无写权限；
#       本脚本保证任意宿主机（Linux 服务器 / Docker Desktop）下数据卷可写。
# ============================================================
set -e

DATA_DIR="${DATA_DIR:-/app/data}"
mkdir -p "$DATA_DIR"

# 仅当属主不是应用用户时才整树修正（避免每次启动对大目录全量 chown）
CURRENT_UID="$(stat -c '%u' "$DATA_DIR" 2>/dev/null || echo 0)"
if [ "$CURRENT_UID" != "10001" ]; then
    chown -R 10001:10001 "$DATA_DIR"
fi

# 预生成 JWT 密钥对与主密钥（幂等；串行执行避免多 worker 首启竞态）
runuser -u raguser -- python -c \
    "from server.app.core.config import get_settings; \
     from server.app.core.security import ensure_secrets; \
     get_settings().data_dir.mkdir(parents=True, exist_ok=True); \
     get_settings().kbs_dir.mkdir(parents=True, exist_ok=True); \
     get_settings().tmp_dir.mkdir(parents=True, exist_ok=True); \
     ensure_secrets(); print('secrets ready')"

# 预执行建库迁移（幂等；串行执行避免多 worker 首启建表竞态，t13 M3 实测复现）
runuser -u raguser -- python -c \
    "from server.app.db.session import init_engine, run_migrations; \
     init_engine(); run_migrations(); print('migrations ready')"

exec runuser -u raguser -- "$@"
