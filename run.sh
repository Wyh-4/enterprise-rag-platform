#!/usr/bin/env bash
# ============================================================
# 企业知识库平台 - 启动 / 重启（幂等）
# 用法：bash run.sh [--build]
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

[ -f .env ] || { echo "[运行] 未找到 .env，请先执行 bash install.sh" >&2; exit 1; }

MODE=$(grep -E '^LOCAL_HTTPS=' .env | tail -1 | cut -d= -f2 || true)
if [ "$MODE" = "acme" ]; then
  DOMAIN=$(grep -E '^SITE_DOMAIN=' .env | tail -1 | cut -d= -f2 || true)
  [ -n "$DOMAIN" ] || { echo "[运行] LOCAL_HTTPS=acme 但 SITE_DOMAIN 为空" >&2; exit 1; }
fi

BUILD_ARGS=""
[ "${1:-}" = "--build" ] && BUILD_ARGS="--build"
docker compose up -d $BUILD_ARGS

# 等待健康
for i in $(seq 1 36); do
  APP_STATE=$(docker inspect --format '{{.State.Health.Status}}' ragkb-app-1 2>/dev/null || echo unknown)
  [ "$APP_STATE" = "healthy" ] && break
  sleep 5
done
if [ "$APP_STATE" = "healthy" ]; then
  if [ "$MODE" = "acme" ]; then
    DOMAIN=$(grep -E '^SITE_DOMAIN=' .env | tail -1 | cut -d= -f2 || true)
    echo "[运行] 就绪：https://$DOMAIN"
  else
    echo "[运行] 就绪：https://localhost"
  fi
else
  echo "[运行] 未在时限内健康，请查看日志：docker compose logs app" >&2
  exit 1
fi
