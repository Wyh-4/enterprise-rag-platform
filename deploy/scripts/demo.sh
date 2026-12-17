#!/usr/bin/env bash
# ============================================================
# demo 一键导入（REQ-DEMO-D8）：注册演示账号 → 建库 → 上传样例 → 等索引 → 检索冒烟
# 用法（宿主机，服务已起）：
#   bash deploy/scripts/demo.sh                    # 基础样例（5 种格式）
#   bash deploy/scripts/demo.sh 5000               # 额外生成并导入 5000 段填充文本（≥5000 块实测）
# 环境变量：BASE_URL 默认 https://localhost；自签证书自动跳过校验
# ============================================================
set -euo pipefail
cd "$(dirname "$0")/../.."

BASE_URL="${BASE_URL:-https://localhost}"
PAD="${1:-0}"

PYTHON_BIN="${PYTHON_BIN:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN=python

if [ "$PAD" != "0" ] && [ -n "$PAD" ]; then
  [ -f deploy/samples.gen/pad.txt ] || "$PYTHON_BIN" deploy/scripts/gen_pad.py "$PAD"
  BASE_URL="$BASE_URL" "$PYTHON_BIN" deploy/scripts/demo_import.py --no-verify --pad "$PAD"
else
  BASE_URL="$BASE_URL" "$PYTHON_BIN" deploy/scripts/demo_import.py --no-verify
fi
