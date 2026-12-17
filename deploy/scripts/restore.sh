#!/usr/bin/env bash
# ============================================================
# 企业知识库平台 - 恢复脚本（导入数据目录与配置）
# 用法：bash deploy/scripts/restore.sh <备份文件.tar.gz>
# 行为：先停止容器 → 现有 data/ 与 .env 改名备份（.pre-restore-<时间戳>）→ 解包 → 启动
# ============================================================
set -euo pipefail
cd "$(dirname "$0")/../.."   # 回到仓库根目录

BACKUP="${1:-}"
[ -n "$BACKUP" ] || { echo "用法：bash deploy/scripts/restore.sh <备份文件.tar.gz>" >&2; exit 1; }
[ -f "$BACKUP" ] || { echo "[恢复][错误] 备份文件不存在：$BACKUP" >&2; exit 1; }

echo "[恢复] 停止容器…"
docker compose stop 2>/dev/null || true

STAMP=$(date +%Y%m%d-%H%M%S)
if [ -d data ]; then
  mv data "data.pre-restore-$STAMP"
  echo "[恢复] 现有 data/ 已改名备份 → data.pre-restore-$STAMP"
fi
if [ -f .env ]; then
  mv .env ".env.pre-restore-$STAMP"
  echo "[恢复] 现有 .env 已改名备份 → .env.pre-restore-$STAMP"
fi

echo "[恢复] 解包 $BACKUP …"
tar -xzf "$BACKUP"

echo "[恢复] 启动容器…"
docker compose up -d

echo "[恢复] 完成。校验：docker compose ps；访问入口见 docs/deploy/DEPLOYMENT.md"
echo "[恢复] 若一切正常，可删除恢复前的备份：data.pre-restore-$STAMP 与 .env.pre-restore-$STAMP"
