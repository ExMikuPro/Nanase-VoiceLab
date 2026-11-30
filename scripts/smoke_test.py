#!/bin/sh
""":"
exec "$(dirname "$0")/../.venv/bin/python" "$0" "$@"
":"""

import json
import logging
import subprocess
import sys
from pathlib import Path
from time import perf_counter

import mlx.core as mx
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.audio_generator import generate_voice, get_model, memory, unload_model
from app.config import DEFAULT, LOGS, MODELS, OUTPUTS, prepare

JAPANESE = "おはよう！今日は何をしようか？"
DESCRIPTION = (
    "A young Japanese female voice. Clear, bright and natural. Slightly high pitch. "
    "Cheerful and friendly. Natural Tokyo Japanese accent. Expressive but not exaggerated."
)


def main():
    logging.basicConfig(level=logging.INFO)
    model_path = prepare(DEFAULT)
    report = {
        "model": MODELS[DEFAULT]["repo"],
        "revision": model_path.name,
        "snapshot_bytes": sum(
            p.stat().st_size for p in model_path.rglob("*") if p.is_file()
        ),
    }
    start = perf_counter()
    rate = get_model().sample_rate
    report.update(load_seconds=perf_counter() - start, loaded_memory=memory(), tests=[])
    for language, line, desc, filename in [
        ("Japanese", JAPANESE, DESCRIPTION, "smoke_test.wav"),
        (
            "Chinese",
            "你好，今天也要加油哦。",
            "A warm, encouraging voice in natural Mandarin.",
            "smoke_zh.wav",
        ),
    ]:
        mx.reset_peak_memory()
        start = perf_counter()
        path = generate_voice(line, language, desc, OUTPUTS / filename)
        elapsed = perf_counter() - start
        samples, sample_rate = sf.read(path, dtype="float32")
        if not (
            sf.info(path).format == "WAV"
            and sample_rate == rate
            and samples.size
            and np.isfinite(samples).all()
            and np.abs(samples).max() > 0.001
        ):
            raise RuntimeError(f"Invalid audio: {path}")
        duration = len(samples) / sample_rate
        report["tests"].append(
            {
                "language": language,
                "text": line,
                "filename": filename,
                "seconds": elapsed,
                "audio_seconds": duration,
                "rtf": elapsed / duration,
                "rate": sample_rate,
                "bytes": path.stat().st_size,
                "memory": memory(),
            }
        )
        if language == "Japanese":
            subprocess.run(["afplay", str(path)], check=True)
            report["afplay"] = "exit 0"
    LOGS.mkdir(exist_ok=True)
    encoded = json.dumps(report, indent=2, ensure_ascii=False)
    (LOGS / "smoke.json").write_text(encoded + "\n")
    print(encoded)
    unload_model()


if __name__ == "__main__":
    main()
