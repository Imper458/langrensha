#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
addr="http://127.0.0.1:8731"
ready() {
  curl --noproxy '*' -sf --max-time 2 "$addr/mark.svg" | grep -q 'viewBox="0 0 72 80"'
}
launch() {
  if [[ "${1:-}" != --no-open ]]; then
    open -a 'Google Chrome' "$addr" 2>/dev/null || open "$addr"
  fi
}
if ready; then
  echo "游戏已在运行 $addr"
  launch "${1:-}"
  exit 0
fi
if [[ ! -x .venv/bin/python ]]; then
  uv venv --no-project --python 3.12
  uv pip sync requirements.txt
fi
if [[ ! -s models/asr/model.int8.onnx ]]; then
  ./download_asr.sh || echo '本地语音识别未就绪，可使用浏览器识别或文字。'
fi
if [[ ! -s web/dist/index.html ]]; then
  npm --prefix web ci --no-audit --no-fund
  npm --prefix web run build
fi
echo "雾隐村 · 狼人杀  $addr"
echo "对局中请保留终端窗口，按 Ctrl+C 停止服务。"
if [[ "${1:-}" != --no-open ]]; then
  (
    for i in {1..80}; do
      if ready; then launch; break; fi
      sleep 0.15
    done
  ) &
fi
exec .venv/bin/python -m uvicorn game.server:app --host 127.0.0.1 --port 8731 --no-access-log --no-proxy-headers
