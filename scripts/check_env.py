#!/bin/sh
""":"
exec "$(dirname "$0")/../.venv/bin/python" "$0" "$@"
":"""

import importlib
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import CACHE


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def main():
    if (
        sys.platform != "darwin"
        or platform.machine() != "arm64"
        or sys.prefix == sys.base_prefix
    ):
        raise RuntimeError("Native arm64 macOS virtual environment required")
    import mlx.core as mx

    importlib.import_module("mlx_audio.server")
    if not mx.metal.is_available():
        raise RuntimeError("Metal GPU unavailable")
    mx.set_default_device(mx.gpu)
    result = (mx.array([2, 3]) ** 2).sum().item()
    if result != 13:
        raise RuntimeError("GPU calculation failed")
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryFile(dir=CACHE):
        pass
    print(
        json.dumps(
            {
                "macos": platform.mac_ver()[0],
                "arch": platform.machine(),
                "rosetta": command("sysctl", "-in", "sysctl.proc_translated"),
                "python": sys.version,
                "executable": sys.executable,
                "gpu": str(mx.default_device()),
                "device": mx.device_info(),
                "disk_free_bytes": shutil.disk_usage(CACHE).free,
                "cache": str(CACHE),
                "packages": {
                    k: version(k)
                    for k in (
                        "mlx",
                        "mlx-metal",
                        "mlx-audio",
                        "transformers",
                        "huggingface-hub",
                        "soundfile",
                        "numpy",
                        "fastapi",
                        "uvicorn",
                    )
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
