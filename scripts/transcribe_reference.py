"""Write a verbatim local ASR draft. Only a human supplies reference.txt."""

import argparse
import logging
from pathlib import Path
from time import perf_counter

from reference_workflow import (
    REFERENCE,
    audio_check,
    gpu,
    music_screen,
    reference_text,
    start_log,
    write_json,
    write_text,
)

from app.reference_models import ASR, REVISIONS, model_path

logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", type=Path, default=REFERENCE)
    parser.add_argument("--language", default="Chinese")
    args = parser.parse_args()
    start_log("asr")
    audit = audio_check(args.audio)
    audit["music_screen"] = music_screen(args.audio)
    logger.info("参考音频检查 %s", audit)
    confirmed = args.audio.with_name("reference.txt")
    if confirmed.exists():
        reference_text(confirmed, args.audio)
        logger.info("已有人工提供的参考文本 %s，跳过 ASR", confirmed)
        return
    from mlx_audio.stt import load

    device = gpu()
    snapshot = model_path(ASR)
    started = perf_counter()
    model = load(str(snapshot))
    loaded = perf_counter()
    result = model.generate(str(args.audio), language=args.language)
    elapsed = perf_counter() - loaded
    draft = args.audio.with_suffix(".transcript.draft.txt")
    # The installed ASR exposes chunk times, without per-word confidence.
    segments = result.segments or []
    empty = [s for s in segments if not s.get("text", "").strip()]
    text = result.text.strip()
    notes = [f"【待人工确认 {s['start']:.2f}–{s['end']:.2f} 秒】" for s in empty]
    if not text and not notes:
        notes.append("【待人工确认：未识别到台词】")
    write_text(draft, "\n".join(filter(None, [text, *notes])) + "\n")
    write_json(
        draft.with_suffix(".json"),
        {
            "status": "待人工逐字核对",
            "audio_sha256": audit["sha256"],
            "audio_check": audit,
            "model": ASR,
            "revision": REVISIONS[ASR],
            "hardware": device,
            "segments": segments,
            "load_s": loaded - started,
            "inference_s": elapsed,
            "language": args.language,
        },
    )
    logger.info("草稿 %s（待人工逐字核对）\n%s", draft, draft.read_text())


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logger.exception("参考音频转录失败")
        raise SystemExit(1)
