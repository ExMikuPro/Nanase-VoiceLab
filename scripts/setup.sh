#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
platform="$(uname -sm)"
case "$platform" in
  'Darwin arm64'|'Linux x86_64') ;;
  *) echo '需要 Apple Silicon macOS 或 Linux x86-64。' >&2; exit 1 ;;
esac
command -v uv >/dev/null || { echo '缺少 uv。请安装用户级 uv 后重试。' >&2; exit 1; }
mkdir -p logs outputs/{shione,haruka}
uv sync --locked --python 3.12
if [[ "$platform" == "Linux x86_64" ]]; then
  .venv/bin/python -c 'from app.cuda_speech import cuda_device; print("NVIDIA CUDA:", cuda_device())'
else
  ./scripts/check_env.py
  .venv/bin/python -c 'from app.config import DEFAULT, prepare; print("已校验模型", prepare(DEFAULT))'
fi
