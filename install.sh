#!/usr/bin/env bash
# ============================================================
# 企业知识库平台 - Linux 一键安装（幂等：可重复执行）
# 用法：bash install.sh [--build]
#   --build   强制重建镜像（默认仅当镜像不存在时构建）
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

log()  { echo "[安装] $*"; }
die()  { echo "[安装][错误] $*" >&2; exit 1; }

# 1. 环境检查
command -v docker >/dev/null 2>&1 || die "未找到 docker，请先安装（推荐 Docker Engine 24+）"
docker compose version >/dev/null 2>&1 || die "未找到 docker compose 插件"
docker info >/dev/null 2>&1 || die "docker 守护进程未运行或无权限（试试 systemctl start docker）"

# 2. 配置（幂等：已存在 .env 不覆盖）
if [ ! -f .env ]; then
  cp .env.example .env
  log "已从 .env.example 生成 .env —— 请编辑："
  log "  内网自签模式：无需改动，直接下一步"
  log "  公网域名模式：SITE_DOMAIN=你的域名、LOCAL_HTTPS=acme、ACME_EMAIL=你的邮箱、LLM_API_KEY=你的密钥"
else
  log ".env 已存在，跳过生成（如需重置请先备份再删除）"
fi

# 3. 模式校验（Caddyfile 由 compose 按 LOCAL_HTTPS 自动选择，无需手动指定）
MODE=$(grep -E '^LOCAL_HTTPS=' .env | tail -1 | cut -d= -f2 || true)
if [ "$MODE" = "acme" ]; then
  DOMAIN=$(grep -E '^SITE_DOMAIN=' .env | tail -1 | cut -d= -f2 || true)
  [ -n "$DOMAIN" ] || die "LOCAL_HTTPS=acme 但 SITE_DOMAIN 为空：请先在 .env 填写已解析到本机的域名"
fi
log "HTTPS 模式：${MODE:-selfsigned}"

# 4. 构建并启动
BUILD_ARGS=""
[ "${1:-}" = "--build" ] && BUILD_ARGS="--build"
docker compose up -d $BUILD_ARGS
log "容器已启动，等待健康检查（首次启动需生成密钥与建库，约 1 分钟）…"

# 5. 健康检查（最多等 180 秒）
for i in $(seq 1 36); do
  APP_STATE=$(docker inspect --format '{{.State.Health.Status}}' ragkb-app-1 2>/dev/null || echo unknown)
  [ "$APP_STATE" = "healthy" ] && break
  sleep 5
done
if [ "$APP_STATE" = "healthy" ]; then
  MODE=$(grep -E '^LOCAL_HTTPS=' .env | tail -1 | cut -d= -f2 || true)
  if [ "$MODE" = "acme" ]; then
    DOMAIN=$(grep -E '^SITE_DOMAIN=' .env | tail -1 | cut -d= -f2 || true)
    log "完成：请访问 https://$DOMAIN"
  else
    log "完成：请访问 https://localhost （自签证书，浏览器提示属预期，信任步骤见 docs/deploy/DEPLOYMENT.md §3）"
  fi
  log "首个注册账号自动成为管理员；注册开关由 .env 的 REGISTRATION_OPEN 控制"
else
  log "app 未在时限内健康，请查看日志：docker compose logs app"
  exit 1
fi
