#!/usr/bin/env bash
# ============================================================
# RAG 知识库平台 - 共存模式 nginx 反代一键配置（幂等）
#
# 铁律（生产服务器 YOUR_SERVER_IP）：
#   - 绝不修改 personal.conf / fx.conf / EMQX / slug 相关配置；
#   - 只新增独立 conf 与独立容器端口；
#   - 改任何 nginx 配置前先 cp 到 .bak，nginx -t 通过才 reload。
#
# 用法（root）：
#   KB_DOMAIN=kb.example.com ACME_EMAIL=you@example.com \
#     bash nginx-coexist-setup.sh
#
# 步骤：写临时 HTTP conf（ACME）→ reload → acme.sh --webroot 签证书 →
#       部署正式 kb.conf → 备份 → nginx -t → reload。全程幂等，可重复执行。
# ============================================================
set -euo pipefail

KB_DOMAIN="${KB_DOMAIN:?必须设置 KB_DOMAIN，如 kb.example.com}"
ACME_EMAIL="${ACME_EMAIL:-admin@${KB_DOMAIN#*.}}"
NGINX_CONF_DIR="/etc/nginx/conf.d"
SSL_DIR="/etc/nginx/ssl"
WEBROOT="/www/wwwroot/YOUR_SERVER_IP"
ACME_HOME="/root/.acme.sh"
TMPL_DIR="$(cd "$(dirname "$0")/.." && pwd)"   # 脚本位于 deploy/scripts/，模板在 deploy/nginx/

log()  { echo "[setup] $*"; }
die()  { echo "[setup][错误] $*" >&2; exit 1; }

# 0. 前置检查
[ "$(id -u)" = "0" ] || die "请用 root 执行"
command -v nginx >/dev/null || die "未找到 nginx"
[ -x "$ACME_HOME/acme.sh" ] || die "未找到 acme.sh（$ACME_HOME）"
[ -f "$TMPL_DIR/nginx/coexist.conf" ] || die "模板不存在：$TMPL_DIR/nginx/coexist.conf"

# 1. 临时 HTTP-only conf：先让 80 端口的 ACME 校验可用（证书未签发前 443 块无法通过 nginx -t）
TMP_CONF="$NGINX_CONF_DIR/${KB_DOMAIN}.http.conf"
FINAL_CONF="$NGINX_CONF_DIR/${KB_DOMAIN}.conf"

log "写入临时 HTTP conf（仅 ACME 校验与跳转）"
cat > "$TMP_CONF" <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $KB_DOMAIN;
    location ^~ /.well-known/acme-challenge/ {
        root $WEBROOT;
        default_type text/plain;
    }
    location / { return 301 https://$KB_DOMAIN\$request_uri; }
}
EOF

reload_nginx() {
    nginx -t || { log "nginx -t 失败，恢复备份"; return 1; }
    systemctl reload nginx
    log "nginx reload 完成"
}
if ! reload_nginx; then
    rm -f "$TMP_CONF"
    nginx -t && systemctl reload nginx
    die "临时 conf 未通过校验，已回滚"
fi

# 2. 签发证书（HTTP-01 webroot，与现有 example.com 续期方式一致）
CERT="$SSL_DIR/$KB_DOMAIN.pem"
KEY="$SSL_DIR/$KB_DOMAIN.key"
if [ -s "$CERT" ] && [ -s "$KEY" ]; then
    log "证书已存在（$CERT），跳过签发"
else
    log "acme.sh 签发证书：$KB_DOMAIN（webroot $WEBROOT）"
    "$ACME_HOME/acme.sh" --issue -d "$KB_DOMAIN" -w "$WEBROOT" \
        --keylength ec-384 --accountemail "$ACME_EMAIL" || die "证书签发失败"
    log "安装证书到 $SSL_DIR"
    "$ACME_HOME/acme.sh" --install-cert -d "$KB_DOMAIN" \
        --cert-file "$CERT" --key-file "$KEY" \
        --reloadcmd "nginx -t && systemctl reload nginx" || die "证书安装失败"
fi
chmod 600 "$KEY" 2>/dev/null || true

# 3. 部署正式 kb.conf（含 443 反代）；先备份再替换，nginx -t 通过才 reload
TS="$(date +%Y%m%d%H%M%S)"
if [ -f "$FINAL_CONF" ]; then
    cp -a "$FINAL_CONF" "$FINAL_CONF.bak.$TS"
    log "已备份既有配置 → $FINAL_CONF.bak.$TS"
fi
log "生成正式配置 $FINAL_CONF"
sed -e "s/__KB_DOMAIN__/$KB_DOMAIN/g" -e "s#__ACME_WEBROOT__#$WEBROOT#g" \
    "$TMPL_DIR/nginx/coexist.conf" > "$FINAL_CONF"
rm -f "$TMP_CONF"

if ! reload_nginx; then
    log "回滚：恢复旧配置 $FINAL_CONF.bak.$TS"
    cp -a "$FINAL_CONF.bak.$TS" "$FINAL_CONF"
    nginx -t && systemctl reload nginx
    die "正式 conf 未通过校验，已回滚"
fi

# 4. 收尾提示
log "完成。验证：curl -I https://$KB_DOMAIN/ （app 未启动时应为 502，属正常）"
log "app 容器启动命令：docker compose -f compose.yaml -f deploy/compose.nginx-coexist.override.yaml up -d --build"
log "acme.sh 续期：已由既有 cron（acme.sh --cron）统一覆盖，续期后自动 nginx -t && reload"
