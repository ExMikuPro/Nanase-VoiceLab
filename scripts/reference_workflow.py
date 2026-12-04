"""Shared file checks, measurements and model snapshots for the reference CLI."""

import hashlib
import json
import logging
import os
import platform
import subprocess
import sys
import tempfile
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import mlx.core as mx
import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import LOGS, OUTPUTS, ROOT

OUT = OUTPUTS / "voice_clone"
REFERENCE = ROOT / "references/reference.wav"


logger = logging.getLogger(__name__)


def start_log(task):
    LOGS.mkdir(exist_ok=True)
    log = LOGS / f"voice_clone_{task}_{datetime.now():%Y%m%d_%H%M%S_%f}.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(log, encoding="utf-8")],
    )
    logger.info("log=%s argv=%s", log, sys.argv)
    return log


def gpu():
    if platform.machine() != "arm64" or not mx.metal.is_available():
        raise RuntimeError("需要原生 Apple Silicon Python 和可用的 Metal GPU")
    mx.set_default_device(mx.gpu)
    return {
        "device": str(mx.default_device()),
        **mx.device_info(),
        "arch": platform.machine(),
        "macos": platform.mac_ver()[0],
        "python": platform.python_version(),
        "packages": {
            k: version(k) for k in ("mlx", "mlx-metal", "mlx-audio", "soundfile")
        },
    }


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_text(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            f.write(value)
            f.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def write_json(path, data):
    write_text(
        path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    )


def read_text(path):
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise ValueError(f"空文本: {path}")
    return text


def reference_text(path, audio):
    if path.resolve().name != "reference.txt":
        raise ValueError("请使用已与音频核对的 reference.txt，草稿不能直接用于合成")
    text = read_text(path)
    if any(
        mark in text
        for mark in ("【待人工确认", "[待人工确认", "【听不清】", "[inaudible]")
    ):
        raise ValueError("参考文本包含待核对标记")
    review = audio.with_suffix(".transcript.draft.json")
    if review.exists() and json.loads(review.read_text())["audio_sha256"] != digest(
        audio
    ):
        raise ValueError("WAV 与上次转录的文件不同，请重新核对参考文本并移走旧草稿记录")
    return text


def audio_check(path):
    info = sf.info(path)
    if info.format not in {"WAV", "WAVEX", "RF64"}:
        raise ValueError(f"需要 WAV 音频: {path}")
    samples, rate = sf.read(path, dtype="float64", always_2d=True)
    if not samples.size or not np.isfinite(samples).all():
        raise ValueError(f"WAV 为空或包含非有限样本: {path}")
    block = max(1, round(rate * 0.02))
    starts = np.arange(0, len(samples), block)
    power = np.square(samples).mean(axis=1)
    rms = np.sqrt(np.add.reduceat(power, starts) / np.diff(np.r_[starts, len(samples)]))
    quiet = rms < 10 ** (-45 / 20)
    changes = np.flatnonzero(np.diff(np.r_[False, quiet, False])).reshape(-1, 2)
    pauses = [(int(a * block), min(int(b * block), len(samples))) for a, b in changes]
    quiet_samples = sum(b - a for a, b in pauses)
    bits = {
        "PCM_U8": 8,
        "PCM_16": 16,
        "PCM_24": 24,
        "PCM_32": 32,
        "FLOAT": 32,
        "DOUBLE": 64,
    }.get(info.subtype)
    positive_rail = (
        1 - 2 ** (1 - bits) if info.subtype.startswith("PCM") and bits else 1
    )
    rails = (samples >= positive_rail) | (samples <= -1)
    internal = [
        round((b - a) / rate, 3)
        for a, b in pauses
        if a > 0 and b < len(samples) and (b - a) / rate >= 0.15
    ]
    return {
        "path": str(path.resolve()),
        "sha256": digest(path),
        "sample_rate": rate,
        "channels": info.channels,
        "subtype": info.subtype,
        "bit_depth": bits,
        "duration_s": len(samples) / rate,
        "under_3s": len(samples) / rate < 3,
        "peak": float(np.abs(samples).max()),
        "full_scale_samples": int(rails.sum()),
        "quiet_s": quiet_samples / rate,
        "internal_pauses_s": internal,
    }


def music_screen(audio):
    cmd = [
        "swift",
        str(Path(__file__).with_name("classify_reference.swift")),
        str(audio),
    ]
    try:
        result = json.loads(subprocess.check_output(cmd, text=True, timeout=120))
        if not result["windows"]:
            raise ValueError("没有可供分类的音频窗口")
        outcome = (
            "检出疑似音乐" if result["music_peak"] >= 0.5 else "未触发明显音乐提示"
        )
        return {**result, "result": outcome}
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        logger.warning("背景音乐筛查需要人工试听: %s", exc)
        return {"result": "自动筛查不可用，待试听", "error": str(exc)}
