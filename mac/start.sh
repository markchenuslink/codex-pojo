#!/bin/bash
# 启动后端、前端和采集浏览器。首次运行会自动安装依赖。重复运行只补启动没在运行的部分。
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"; RUN="$ROOT/.collector"; PY="$ROOT/.venv/bin/python"
mkdir -p "$RUN/logs"

if [ ! -x "$PY" ]; then
  BASE="${PYTHON:-python3.12}"
  command -v "$BASE" >/dev/null || { echo "请先安装 Python 3.12，或用 PYTHON=路径 指定"; exit 1; }
  "$BASE" -m venv .venv
fi
if ! "$PY" -c "import fastapi,uvicorn,sqlalchemy,openpyxl,PIL,playwright,requests,dotenv,multipart" 2>/dev/null; then
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
  "$PY" -m pip install -r requirements-python.txt
fi
[ -d frontend/node_modules ] || npm --prefix frontend ci
CHROME="$("$PY" -c "from playwright.sync_api import sync_playwright as s
with s() as p: print(p.chromium.executable_path)")"
[ -x "$CHROME" ] || "$PY" -m playwright install chromium --no-shell

listening() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
launch() { # 名称 端口 命令...
  local name="$1" port="$2"; shift 2
  if listening "$port"; then echo "$name 端口 $port 已被占用，视为已在运行"; return; fi
  nohup "$@" >"$RUN/logs/$name.log" 2>&1 &
  echo $! >"$RUN/$name.pid"
  for _ in $(seq 40); do listening "$port" && { echo "$name 已启动"; return; }; sleep 0.5; done
  echo "$name 启动失败，见 $RUN/logs/$name.log"; exit 1
}
launch hd 8000 "$PY" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --no-access-log
launch lowes 8002 "$PY" -m uvicorn backend.lowes:app --host 127.0.0.1 --port 8002 --no-access-log
launch web 5173 "$ROOT/frontend/node_modules/.bin/vite" "$ROOT/frontend" --port 5173 --strictPort

PROFILE="$RUN/chrome-profile"
if pgrep -f -- "--user-data-dir=$PROFILE" >/dev/null; then
  echo "采集浏览器已在运行"
else
  rm -rf "$PROFILE/Default/Service Worker"   # 清旧扩展脚本缓存，否则更新后的 worker.js 不生效
  # 后两个参数保证锁屏或窗口被挡住时页面仍正常加载
  nohup "$CHROME" --user-data-dir="$PROFILE" --load-extension="$ROOT/chrome_collector" \
    --disable-backgrounding-occluded-windows --disable-renderer-backgrounding \
    --no-first-run --no-default-browser-check >"$RUN/logs/chrome.log" 2>&1 &
  echo "采集浏览器已启动"
fi
echo "打开 http://localhost:5173"
