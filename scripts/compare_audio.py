"""Measure different-text samples and write a local A/B listening report."""

import argparse
import json
import logging
import re
from math import gcd
from pathlib import Path

import mlx.core as mx
import numpy as np
import soundfile as sf
from reference_workflow import (
    OUT,
    REFERENCE,
    audio_check,
    gpu,
    music_screen,
    reference_text,
    start_log,
    write_json,
    write_text,
)
from scipy.signal import correlate, resample_poly

from app.reference_models import ASR, BASE, REVISIONS, model_path

logger = logging.getLogger(__name__)


def acoustics(path, text):
    audit = audio_check(path)
    x, rate = sf.read(path, always_2d=True)
    div = gcd(rate, 8000)
    mono = resample_poly(x.mean(axis=1), 8000 // div, rate // div)
    pitches, times, low_ratios, centroids = [], [], [], []
    # YIN cumulative mean normalized difference, with equal overlap at every lag.
    lags = np.arange(1, 116)  # approximately 70–500 Hz at 8 kHz
    for i in range(0, len(mono) - 400 + 1, 80):
        frame = mono[i : i + 400]
        if np.mean(frame**2) < 10 ** (-45 / 10):
            continue
        base = frame[:280]
        powers = np.r_[0.0, np.cumsum(frame**2)]
        distance = np.maximum(
            0.0,
            np.dot(base, base)
            + powers[lags + 280]
            - powers[lags]
            - 2 * correlate(frame, base, mode="valid")[lags],
        )
        score = distance * lags / np.maximum(np.cumsum(distance), 1e-12)
        minima = (
            np.where(
                (score[1:-1] <= score[:-2])
                & (score[1:-1] < score[2:])
                & (score[1:-1] < 0.15)
                & (lags[1:-1] >= 16)
            )[0]
            + 1
        )
        if not minima.size:
            continue
        idx = minima[0]
        pitches.append(8000 / lags[idx])
        times.append((i + 200) / 8000)
        spectrum = (
            abs(np.fft.rfft((frame - frame.mean()) * np.hanning(len(frame)))) ** 2
        )
        freq = np.fft.rfftfreq(len(frame), 1 / 8000)
        total = spectrum.sum()
        low_ratios.append(float(spectrum[(freq >= 100) & (freq < 500)].sum() / total))
        centroids.append(float(np.dot(freq, spectrum) / total))
    tail_shift = None
    if times:
        age = times[-1] - np.asarray(times)
        earlier = np.asarray(pitches)[(age > 0.08) & (age <= 0.20)]
        later = np.asarray(pitches)[age <= 0.08]
        if earlier.size >= 3 and later.size >= 3:
            tail_shift = float(12 * np.log2(np.median(later) / np.median(earlier)))
    return {
        **audit,
        "tail_shift_semitones": tail_shift,
        "text": text,
        "han_per_s": len(re.findall(r"[\u3400-\u9fff]", text)) / audit["duration_s"],
        "f0_hz_p10_median_p90": np.percentile(pitches, [10, 50, 90]).tolist()
        if pitches
        else None,
        "voiced_low_band_ratio": float(np.median(low_ratios)) if pitches else None,
        "voiced_centroid_hz": float(np.median(centroids)) if pitches else None,
    }


def speaker_embeddings(paths):
    from mlx_audio.tts.models.qwen3_tts.config import Qwen3TTSSpeakerEncoderConfig
    from mlx_audio.tts.models.qwen3_tts.qwen3_tts import mel_spectrogram
    from mlx_audio.tts.models.qwen3_tts.speaker_encoder import Qwen3TTSSpeakerEncoder
    from mlx_audio.utils import load_audio

    snapshot = model_path(BASE)
    config = json.loads((snapshot / "config.json").read_text())[
        "speaker_encoder_config"
    ]
    encoder = Qwen3TTSSpeakerEncoder(Qwen3TTSSpeakerEncoderConfig(**config))
    weights = encoder.sanitize(mx.load(str(snapshot / "model.safetensors")))
    encoder.load_weights(list(weights.items()), strict=True)
    encoder.eval()
    vectors = []
    for path in paths:
        vector = np.asarray(
            encoder(mel_spectrogram(load_audio(str(path), sample_rate=24000))).astype(
                mx.float32
            )
        ).ravel()
        vectors.append(vector / np.linalg.norm(vector))
    return [float(np.dot(v, vectors[0])) for v in vectors]


def show(number, digits=1):
    return f"{number:.{digits}f}" if number is not None else "—"


def render(rows, music):
    ref, *clones = rows
    meta = clones[0]["generation"]
    hw = meta["hardware"]
    lines = [
        "# WAV 参考音色实验",
        "",
        "A 为在线参考，B 为同一参考与不同目标台词生成的本地样音。",
        "",
        "## 参考音频",
        "",
        f"{ref['duration_s']:.3f} 秒，{ref['sample_rate']} Hz，{ref['channels']} 声道，"
        f"{ref['subtype']}。峰值 {ref['peak']:.3f}，触及数字满幅的样本数 {ref['full_scale_samples']}。"
        f"低于 −45 dBFS 的帧共 {ref['quiet_s']:.2f} 秒。"
        + (
            "短于 3 秒，音色和语调覆盖可能有限。"
            if ref["under_3s"]
            else "超过本实验的 3 秒短参考提示线。"
        ),
        "",
        "背景音乐筛查使用本机 SoundAnalysis v1。"
        + music["result"]
        + "。"
        + (
            f"共 {music['windows']} 个窗口，音乐最高分 {music['music_peak']:.3f}，"
            f"语音最高分 {music['speech_peak']:.3f}，音乐提示阈值 0.50。弱伴奏仍需试听。"
            if "windows" in music
            else ""
        ),
        "",
        "参考台词 “" + ref["text"] + "”",
        "",
        "## 音色、音高与节奏",
        "",
        "|组别|样本|音色向量余弦|F0 P10 / 中位 / P90（Hz）|低频能量占比|频谱重心 Hz|汉字/秒|内部停顿（秒）|",
        "|---|---|---:|---|---:|---:|---:|---|",
    ]
    for i, row in enumerate(rows):
        pitch = " / ".join(show(v, 0) for v in (row["f0_hz_p10_median_p90"] or []))
        pauses = "、".join(show(s, 2) for s in row["internal_pauses_s"]) or "无"
        lines.append(
            f"|{'B' if i else 'A'}|{Path(row['path']).stem}|"
            f"{show(row.get('cosine'), 3) if i else '基准'}|{pitch or '—'}|"
            f"{show(row['voiced_low_band_ratio'], 3)}|{show(row['voiced_centroid_hz'], 0)}|"
            f"{row['han_per_s']:.2f}|{pauses}|"
        )
    lines += [
        "",
        (
            "音色列使用同一 Base 说话人编码器的向量余弦，值越大代表该编码器中的方向越接近。"
            "编码器也参与合成，分数没有经过独立说话人验证或听感校准，不能解释成相似百分比。"
        ),
        "",
        (
            "有声帧基频按 YIN 估计，P10–P90 描述音高起伏。低频列为有声帧 100–500 Hz 功率占比中位数，"
            "重心列为 0–4 kHz 功率谱重心中位数。二者辅助对听声线厚度和共鸣，元音、麦克风和台词也会影响数值。"
            "语速按台词汉字数除以含停顿的总时长估算。停顿取录音内部连续至少 150 ms 的低能量段，帧长 20 ms。"
        ),
        "",
        "## 普通话、语调与口语自然度",
        "",
    ]
    for row in clones:
        lines += [
            f"- **{Path(row['path']).stem}**　目标 “{row['text']}”"
            + (f"　ASR 回读 “{row['asr_text']}”" if "asr_text" in row else "")
        ]
    lines += [
        "",
        (
            "以最后一个可测有声帧为终点，对比前 80–200 ms 与末 80 ms 的基频中位数。"
            "正值为上行，负值为下行。尾音、声调和句式均会影响这个局部语调指标。"
        ),
        "",
        "；".join(
            f"{Path(r['path']).stem} {show(r['tail_shift_semitones'])} 半音"
            for r in rows
        )
        + "。",
    ]
    if "asr_text" in clones[0]:

        def norm(s):
            return "".join(c.lower() for c in s if c.isalnum())

        matches = sum(norm(r["text"]) == norm(r["asr_text"]) for r in clones)
        lines += [
            "",
            (
                f"忽略标点和空白后，{matches}/{len(clones)} 段回读与目标逐字一致。"
                "ASR 的异文可能来自合成或识别，识别一致也不足以判定声调、轻声和儿化都自然。"
            ),
        ]
    lines += [
        "",
        (
            "主观听感待记录。可先对听 A 和 B 的元音延续段，判断厚薄、鼻腔共鸣和气声；"
            "再比较两组的问句收尾、分句停顿和语气词衔接。不同台词没有共同的逐帧时间基准。"
        ),
        "",
        "## 硬件与推理性能",
        "",
        (
            f"{hw['device_name']} · {hw['memory_size'] / 2**30:.0f} GiB · {hw['device']} · macOS {hw['macos']} · "
            f"{hw['arch']} Python {hw['python']} · MLX {hw['packages']['mlx']} · MLX-Audio {hw['packages']['mlx-audio']}。"
        ),
        "",
        "|样本|模型 / 修订|模型加载 s|生成 s|音频 s|RTF|MLX 峰值 GiB|进程峰值 RSS GiB|",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in clones:
        m = row["generation"]
        lines.append(
            f"|{Path(row['path']).stem}|{m['model'].split('/')[-1]} @ {m['revision'][:10]}|"
            f"{m['load_s']:.2f}|{m['inference_s']:.2f}|{m['duration_s']:.2f}|{m['rtf']:.3f}|"
            f"{m['memory_after']['mlx_peak_bytes'] / 2**30:.2f}|"
            f"{m['memory_after']['macos_peak_rss_bytes'] / 2**30:.2f}|"
        )
    lines += [
        "",
        (
            "同一进程的行共享加载时间。生成耗时包含参考编码、解码和 WAV 写入；RTF 为生成耗时除以音频时长。"
            "MLX 与 RSS 均为进程累计峰值，两种计量不可相加。精确版本、逐段元数据与原始测量见同目录 JSON。"
        ),
    ]
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, default=REFERENCE)
    parser.add_argument(
        "--reference-text", type=Path, default=REFERENCE.with_suffix(".txt")
    )
    parser.add_argument("--output-dir", type=Path, default=OUT)
    parser.add_argument(
        "--asr", action="store_true", help="使用本地 Qwen3-ASR 回读所有 B 组台词"
    )
    args = parser.parse_args()
    start_log("compare")
    gpu()
    transcript = reference_text(args.reference_text, args.audio)
    rows = [acoustics(args.audio, transcript)]
    paths = [args.audio]
    for path in sorted(args.output_dir.glob("*.wav")):
        meta = json.loads(path.with_suffix(".json").read_text())
        row = acoustics(path, meta["text"])
        if (
            row["sha256"] != meta["output_sha256"]
            or rows[0]["sha256"] != meta["reference_audio_sha256"]
            or transcript != meta["ref_text"]
        ):
            raise ValueError(f"输入与生成记录不符: {path}")
        paths.append(path)
        rows.append({**row, "generation": meta})
    if len(rows) < 2:
        raise ValueError("未找到可比较的克隆 WAV")
    for row, cosine in zip(rows, speaker_embeddings(paths), strict=True):
        row["cosine"] = cosine
    if args.asr:
        from mlx_audio.stt import load

        recognizer = load(str(model_path(ASR)))
        for row in rows[1:]:
            row["asr_text"] = recognizer.generate(row["path"], language="Chinese").text
    music = music_screen(args.audio)
    write_json(
        args.output_dir / "comparison.json",
        {
            "music_screen": music,
            "speaker_encoder": BASE,
            "encoder_revision": REVISIONS[BASE],
            "asr_revision": REVISIONS[ASR] if args.asr else None,
            "samples": rows,
        },
    )
    report = args.output_dir / "experiment_report.md"
    write_text(report, render(rows, music))
    logger.info("已写入 %s", report)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logger.exception("对照实验失败")
        raise SystemExit(1)
