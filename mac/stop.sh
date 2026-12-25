#!/bin/bash
# 停止由 start.sh 启动的服务和采集浏览器。数据不受影响。
cd "$(dirname "$0")/.."
RUN="$PWD/.collector"
for name in web lowes hd; do
  file="$RUN/$name.pid"; [ -f "$file" ] || continue
  pid="$(cat "$file")"
  # 核对进程命令，避免编号被系统复用后误停其他程序
  if ps -o command= -p "$pid" 2>/dev/null | grep -Eq "uvicorn backend|vite"; then kill "$pid" && echo "$name 已停止"; fi
  rm -f "$file"
done
pkill -f -- "--user-data-dir=$RUN/chrome-profile" && echo "采集浏览器已停止" || true
