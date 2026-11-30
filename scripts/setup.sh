#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
[[ "$(uname -sm)" == "Darwin arm64" ]] || { echo '需要原生 ARM64 macOS 终端。' >&2; exit 1; }
command -v uv >/dev/null || { echo '缺少 uv。请安装用户级 uv 后重试。' >&2; exit 1; }
mkdir -p logs outputs/{shione,haruka}
uv sync --locked --python 3.12
./scripts/check_env.py
.venv/bin/python -c 'from app.config import DEFAULT, prepare; print("已校验模型", prepare(DEFAULT))'
