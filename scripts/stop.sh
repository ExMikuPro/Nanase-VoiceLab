#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ! -f logs/service.json ]]; then echo 'Nanase VoiceLab 已停止'; exit 0; fi
exec .venv/bin/python scripts/service.py stop
