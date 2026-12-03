#!/usr/bin/env bash
# 云帆控制台 · 自愈守护
#
# 在【你自己的终端】运行：bash scripts/keep-online.sh
# 用途：后端或公网隧道被系统回收后自动拉起，并把当前公网地址写入固定文件。
# 说明：平台托管的后台任务会按会话回收；由你自己的终端启动的进程不受该回收影响。
#       退出守护请按 Ctrl+C。最新地址随时可用 cat ~/.cloudsail-current-url 查看。
#
# 可选环境变量：PORT=8000  CHECK_INTERVAL=15  CF_BIN=/tmp/cf/cloudflared

set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
BACKEND="$REPO/backend"
CF_BIN="${CF_BIN:-/tmp/cf/cloudflared}"
PORT="${PORT:-8000}"
CHECK_INTERVAL="${CHECK_INTERVAL:-15}"
URL_FILE="${HOME}/.cloudsail-current-url"
BACKEND_LOG=/tmp/cloudsail-backend.log
TUNNEL_LOG=/tmp/cloudsail-tunnel.log

log() { printf '[%s] %s\n' "$(date '+%H:%M:%S')" "$*"; }

backend_ok() {
  curl -fsS --max-time 3 "http://127.0.0.1:${PORT}/api/agent/config" >/dev/null 2>&1
}

start_backend() {
  ( cd "$BACKEND" && nohup python3 -m uvicorn main:app --host 0.0.0.0 --port "$PORT" \
      > "$BACKEND_LOG" 2>&1 & )
  sleep 4
}

tunnel_pid() {
  pgrep -x cloudflared 2>/dev/null | head -1
}

start_tunnel() {
  : > "$TUNNEL_LOG"
  ( nohup "$CF_BIN" tunnel --url "http://localhost:${PORT}" --no-autoupdate \
      > "$TUNNEL_LOG" 2>&1 & )
  sleep 7
}

url_from_log() {
  grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$TUNNEL_LOG" 2>/dev/null | head -1
}

publish_url() {
  local u="$1"
  [ -z "$u" ] && return
  printf '%s\n' "$u" > "$URL_FILE"
  log "公网地址：$u"
  log "已写入 $URL_FILE （手机/眼镜端用这个地址）"
}

url_ok() {
  [ -n "$1" ] && curl -fsS --max-time 10 "$1/api/agent/config" >/dev/null 2>&1
}

if [ ! -x "$CF_BIN" ]; then
  echo "缺少 cloudflared：$CF_BIN"
  echo "先跑一次 bash scripts/public-tunnel.sh 完成下载，再启动本守护。"
  exit 1
fi

log "云帆自愈守护启动 | 后端 :$PORT | 检查间隔 ${CHECK_INTERVAL}s | Ctrl+C 退出"

while true; do
  # 1) 后端
  if ! backend_ok; then
    log "后端未响应，拉起 ..."
    start_backend
    if backend_ok; then log "后端就绪"; else log "后端启动失败，见 $BACKEND_LOG"; fi
  fi

  # 2) 公网链路：优先复用现有地址，不通才重启隧道
  u="$(url_from_log)"
  [ -z "$u" ] && u="$(cat "$URL_FILE" 2>/dev/null || true)"

  if url_ok "$u"; then
    saved="$(cat "$URL_FILE" 2>/dev/null || true)"
    [ "$u" != "$saved" ] && publish_url "$u"
  else
    log "公网链路不通，重启隧道 ..."
    p="$(tunnel_pid)"
    [ -n "$p" ] && kill "$p" 2>/dev/null
    sleep 2
    start_tunnel
    new_url="$(url_from_log)"
    if [ -n "$new_url" ]; then
      publish_url "$new_url"
    else
      log "隧道未拿到地址（常见：出口 IP 被限流 429），见 $TUNNEL_LOG"
    fi
  fi

  sleep "$CHECK_INTERVAL"
done
