"""Clone a confirmed WAV/transcript pair using one resident MLX Base model."""

import argparse
import logging
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from time import perf_counter

import mlx.core as mx
import numpy as np
import soundfile as sf
from mlx_audio.tts.utils import load_model
from reference_workflow import (
    OUT,
    REFERENCE,
    audio_check,
    gpu,
    read_text,
    reference_text,
    start_log,
    write_json,
)

from app.audio_generator import memory
from app.reference_models import BASE, REVISIONS, SMALL_BASE, model_path

logger = logging.getLogger(__name__)


@contextmanager
def output_lock(directory):
    # macOS flock also supports directory descriptors. A crash releases the lock.
    import fcntl

    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def synthesize(engine, audio, transcript, target, dest, common):
    started = perf_counter()
    text = read_text(target)
    with tempfile.TemporaryDirectory(dir=dest.parent) as staging:
        directory = Path(staging)
        partial = directory / "take.wav"
        with sf.SoundFile(
            partial,
            mode="w",
            samplerate=engine.sample_rate,
            channels=1,
            subtype="PCM_16",
        ) as out:
            for part in engine.generate(
                text=text,
                ref_audio=str(audio),
                ref_text=transcript,
                lang_code="Chinese",
            ):
                samples = np.asarray(part.audio, dtype=np.float32)
                if part.sample_rate != out.samplerate or samples.ndim != 1:
                    raise ValueError("模型返回了意外的音频形状或采样率")
                if not np.isfinite(samples).all():
                    raise ValueError("模型返回了非有限样本")
                out.write(samples)
            duration = out.frames / out.samplerate
        elapsed = perf_counter() - started
        generated = audio_check(partial)
        if not duration or generated["peak"] == 0:
            raise ValueError("模型返回空白音频")
        record = {
            **common,
            "target_file": str(target.resolve()),
            "text": text,
            "output": str(dest.resolve()),
            "generated_at": datetime.now().astimezone().isoformat(),
            "sample_rate": engine.sample_rate,
            "duration_s": duration,
            "inference_s": elapsed,
            "rtf": elapsed / duration,
            "memory_after": memory(),
            "output_sha256": generated["sha256"],
        }
        metadata = directory / "take.json"
        write_json(metadata, record)
        backup = directory / "previous.wav"
        if dest.is_file():
            os.link(dest, backup)
        os.replace(partial, dest)
        try:
            os.replace(metadata, dest.with_suffix(".json"))
        except OSError:
            if backup.exists():
                os.replace(backup, dest)
            else:
                dest.unlink()
            raise
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, default=REFERENCE)
    parser.add_argument(
        "--reference-text", type=Path, default=REFERENCE.with_suffix(".txt")
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text-file", type=Path)
    group.add_argument("--batch", type=Path)
    parser.add_argument("--model", choices=[BASE, SMALL_BASE], default=BASE)
    parser.add_argument("--output-dir", type=Path, default=OUT)
    args = parser.parse_args()
    log = start_log("generate")
    audit = audio_check(args.audio)
    transcript = reference_text(args.reference_text, args.audio)
    if audit["peak"] == 0:
        raise ValueError("参考 WAV 全部静音")
    files = [args.text_file] if args.text_file else sorted(args.batch.glob("*.txt"))
    if not files:
        raise ValueError("没有找到目标文本")
    jobs = {}
    for source in files:
        name = (
            "local_clone"
            if args.text_file or source.name == "target.txt"
            else source.stem
        )
        dest = args.output_dir / (name + ".wav")
        if dest.resolve() == args.audio.resolve() or dest in jobs:
            raise ValueError(f"输出路径冲突: {dest}")
        if source.resolve() == args.reference_text.resolve():
            raise ValueError("目标文本指向参考文本文件")
        jobs[dest] = source
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with output_lock(args.output_dir):
        hardware = gpu()
        snapshot = model_path(args.model)
        before = memory()
        started = perf_counter()
        engine = load_model(str(snapshot))
        mx.synchronize()
        loaded = perf_counter() - started
        if (
            engine.config.tts_model_type != "base"
            or engine.tokenizer is None
            or engine.speaker_encoder is None
            or engine.speech_tokenizer is None
            or not engine.speech_tokenizer.has_encoder
        ):
            raise ValueError("模型缺少 Base 参考克隆所需的配置、分词器或编码器")
        common = {
            "model": args.model,
            "revision": REVISIONS[args.model],
            "hardware": hardware,
            "load_s": loaded,
            "memory_before": before,
            "memory_loaded": memory(),
            "reference_audio": audit["path"],
            "reference_audio_sha256": audit["sha256"],
            "reference_text_file": str(args.reference_text.resolve()),
            "ref_text": transcript,
            "lang_code": "Chinese",
            "log": str(log),
        }
        logger.info("模型就绪 %s", common)
        results = []
        failures = []
        for dest, source in jobs.items():
            started = perf_counter()
            try:
                record = synthesize(
                    engine, args.audio, transcript, source, dest, common
                )
                results.append(record)
                logger.info(
                    "成功 %s 耗时 %.3fs 音频 %.3fs RTF %.3f",
                    dest,
                    record["inference_s"],
                    record["duration_s"],
                    record["rtf"],
                )
            except Exception as error:
                failures.append(
                    {
                        "input": str(source),
                        "error": repr(error),
                        "elapsed_s": perf_counter() - started,
                    }
                )
                logger.exception("生成失败 %s", source)
        write_json(
            log.with_suffix(".json"),
            {
                **common,
                "reference_check": audit,
                "results": results,
                "failures": failures,
            },
        )
        return int(bool(failures))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        logger.exception("无法启动克隆实验")
        raise SystemExit(1)
