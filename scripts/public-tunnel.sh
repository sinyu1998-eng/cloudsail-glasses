#!/usr/bin/env bash
# 云帆眼镜控制台 —— 公网固定入口（不依赖局域网）
#
# 用法：bash scripts/public-tunnel.sh
# 作用：1) 拉起后端 8000；2) 用 cloudflared 建一条公网 https 隧道；3) 打印公网地址。
# 注意：本机需开机联网，进程被杀后重跑本脚本，公网地址会变（免费版随机域名）。

set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$REPO/backend"
CF_BIN="${CF_BIN:-/tmp/cf/cloudflared}"
PORT="${PORT:-8000}"

if [ ! -x "$CF_BIN" ]; then
  echo "[1/3] 下载 cloudflared ..."
  mkdir -p /tmp/cf && cd /tmp/cf
  curl -sL --max-time 180 -o cf.tgz \
    "https://gh-proxy.com/https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-darwin-arm64.tgz"
  tar -xzf cf.tgz && chmod +x cloudflared && xattr -d com.apple.quarantine cloudflared 2>/dev/null
fi

echo "[2/3] 检查后端 :$PORT ..."
if curl -s --max-time 3 "http://127.0.0.1:$PORT/api/agent/config" >/dev/null 2>&1; then
  echo "      后端已在运行"
else
  echo "      启动后端 ..."
  ( cd "$BACKEND" && nohup python3 -m uvicorn main:app --host 0.0.0.0 --port "$PORT" \
      > /tmp/cloudsail-backend.log 2>&1 & )
  sleep 4
  curl -s --max-time 3 "http://127.0.0.1:$PORT/api/agent/config" >/dev/null \
    && echo "      后端就绪" || { echo "      后端启动失败，看 /tmp/cloudsail-backend.log"; exit 1; }
fi

echo "[3/3] 建立公网隧道 ..."
LOG=/tmp/cf-tunnel.log
: > "$LOG"
( nohup "$CF_BIN" tunnel --url "http://localhost:$PORT" --no-autoupdate > "$LOG" 2>&1 & )

for i in $(seq 1 30); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$LOG" | head -1)
  [ -n "${URL:-}" ] && break
  sleep 1
done

if [ -z "${URL:-}" ]; then
  echo "      隧道建立失败（常见原因：出口 IP 被 Cloudflare 限流 429）。看 $LOG"
  exit 1
fi

echo
echo "  公网地址： $URL"
echo "  验证：     curl -s $URL/api/agent/config"
