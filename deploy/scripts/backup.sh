#!/usr/bin/env bash
# ============================================================
# 企业知识库平台 - 备份脚本（导出数据目录与配置）
# 用法：bash deploy/scripts/backup.sh [输出目录]
# 内容：data/（SQLite、文档原文件、索引、向量、secrets/）+ .env
# 警告：备份包含 JWT 密钥对与主密钥（secrets/）！请妥善保管备份文件，
#       泄露备份即泄露实例全部数据与凭据（SECURITY.md §9）。
# ============================================================
set -euo pipefail
cd "$(dirname "$0")/../.."   # 回到仓库根目录

OUT_DIR="${1:-./backups}"
STAMP=$(date +%Y%m%d-%H%M%S)
OUT_FILE="$OUT_DIR/ragkb-backup-$STAMP.tar.gz"

mkdir -p "$OUT_DIR"

[ -d data ] || { echo "[备份][错误] 未找到 data/ 目录（实例可能未初始化，先运行 install.sh）" >&2; exit 1; }

echo "[备份] 打包 data/ 与 .env → $OUT_FILE"
tar -czf "$OUT_FILE" data .env 2>/dev/null || {
  echo "[备份][错误] 打包失败（容器正在写库？建议先 docker compose stop）" >&2
  exit 1
}

SIZE=$(du -h "$OUT_FILE" | cut -f1)
echo "[备份] 完成：$OUT_FILE（$SIZE）"
echo "[备份][重要] 该备份包含 secrets/（JWT 密钥对 + 主密钥）与 .env，请按最高密级保管；"
echo "[备份]        恢复方法：bash deploy/scripts/restore.sh $OUT_FILE"
