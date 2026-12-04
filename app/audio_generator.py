"""Native MLX VoiceDesign. Reuse the loaded model within a Python process."""
import gc
import logging
import os
import resource
import tempfile
from pathlib import Path
from threading import RLock
from time import perf_counter

import mlx.core as mx
import numpy as np
import soundfile as sf
from mlx_audio.tts.utils import load_model

from .config import DEFAULT, LANGUAGES, ROOT, prepare
from .reference_models import BASE, DIALOGUE, model_path

lock = RLock()
_loaded = None
_key = None
log = logging.getLogger(__name__)


def memory():
    return {"mlx_active_bytes": mx.get_active_memory(), "mlx_peak_bytes": mx.get_peak_memory(),
            "macos_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def unload_model():
    global _key, _loaded
    with lock:
        _key = _loaded = None
        gc.collect()
        mx.clear_cache()


def get_model(key=DEFAULT):
    global _key, _loaded
    with lock:
        if _loaded is None or key != _key:
            try:
                path = model_path(key) if key in (BASE, DIALOGUE) else prepare(key)
                unload_model()
                started = perf_counter()
                model = load_model(path)
                if key == DIALOGUE:
                    if model.model_type != "breeze" or model.audio_tokenizer is None or model.tokenizer is None:
                        raise ValueError("Breeze 模型缺少文本或音频编码器")
                else:
                    expected = "base" if key == BASE else "voice_design"
                    if model.config.tts_model_type != expected or model.speech_tokenizer is None or model.tokenizer is None:
                        raise ValueError(f"Incomplete {expected} model or tokenizer")
                if key == BASE and (model.speaker_encoder is None or not model.speech_tokenizer.has_encoder):
                    raise ValueError("Base 模型缺少参考音色编码器")
                _key, _loaded = key, model
                log.info("Loaded %s in %.2fs %s", key, perf_counter() - started, memory())
            except Exception:
                log.exception("Could not load %s", key)
                raise
        return _loaded


def generate_voice(text, language, instruct, output, model=DEFAULT):
    """Generate one WAV and return its absolute path, preserving upstream sampling defaults."""
    if language not in LANGUAGES or not text.strip() or not instruct.strip():
        raise ValueError("Choose a supported language and supply text and a voice description")
    path = ROOT / Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with lock:
        engine = get_model(model)
        start = perf_counter()
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".wav", delete=False) as tmp:
            partial = Path(tmp.name)
        try:
            with sf.SoundFile(partial, mode="w", samplerate=engine.sample_rate, channels=1,
                              format="WAV", subtype="PCM_16") as wav:
                for part in engine.generate_voice_design(text=text, language=language, instruct=instruct):
                    if part.sample_rate != wav.samplerate:
                        raise ValueError("Model sample rate changed during synthesis")
                    wav.write(np.asarray(part.audio, dtype=np.float32))
                if not wav.frames:
                    raise ValueError("Model returned no audio")
                duration = wav.frames / wav.samplerate
            elapsed = perf_counter() - start
            os.replace(partial, path)
            log.info("%s synthesis=%.3fs audio=%.3fs RTF=%.3f %s", path, elapsed, duration,
                     elapsed / duration, memory())
            return path
        except Exception:
            log.exception("Synthesis failed for %s", path)
            raise
        finally:
            partial.unlink(missing_ok=True)


def generate_candidates(text, language, instruct, output, count=2, model=DEFAULT):
    if count < 1:
        raise ValueError("count must be positive")
    path = Path(output)
    return [generate_voice(text, language, instruct,
                           path.with_name(f"{path.stem}-{n:02}.wav"), model)
            for n in range(1, count + 1)]
