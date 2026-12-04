"""Speech API for the single CUDA model process."""

import asyncio
import gc
import io
import logging
import secrets
import sys
from contextlib import closing
from pathlib import Path
from time import time
from typing import Literal

import numpy as np
import soundfile as sf
from fastapi import APIRouter, HTTPException, Response
from huggingface_hub import snapshot_download
from pydantic import BaseModel, Field

from .breeze_source import source_path
from .config import CACHE, CUDA_DESIGN, CUDA_DESIGN_REVISION, LANGUAGES, MODELS
from .reference_models import BASE, DIALOGUE, REVISIONS

router = APIRouter()
log = logging.getLogger(__name__)
revisions = {CUDA_DESIGN: CUDA_DESIGN_REVISION, BASE: REVISIONS[BASE], DIALOGUE: REVISIONS[DIALOGUE]}
languages = {"auto", *(item.lower() for item in LANGUAGES)}
loaded_name = None
loaded_model = None


class SpeechRequest(BaseModel):
    model: str
    input: str = Field(min_length=1)
    lang_code: str | None = None
    instruct: str | None = None
    ref_audio: str | None = None
    ref_text: str | None = None
    seed: int | None = Field(default=None, strict=True, ge=0, le=2**32 - 1)
    response_format: Literal["wav", "pcm", "mp3", "flac"] = "mp3"
    temperature: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    top_p: float | None = Field(default=None, gt=0, le=1)
    top_k: int | None = Field(default=None, ge=0)
    repetition_penalty: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    max_tokens: int | None = Field(default=None, gt=0)


def model_repo(model):
    if model in MODELS:
        model = MODELS[model]["repo"]
    if model not in revisions:
        raise HTTPException(400, "未知的本地语音模型")
    return model


def model_snapshot(repo):
    revision = revisions[repo]
    repository = repo.replace("/", "--")
    cached = CACHE / ("models--" + repository) / "snapshots" / revision
    if repo == DIALOGUE:
        files = ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json",
                 "model.safetensors.index.json", "model-00001-of-00002.safetensors",
                 "model-00002-of-00002.safetensors", "audio_tokenizer/config.json",
                 "audio_tokenizer/model.safetensors")
    else:
        files = ("config.json", "generation_config.json", "model.safetensors", "merges.txt",
                 "vocab.json", "tokenizer_config.json", "preprocessor_config.json",
                 "speech_tokenizer/config.json", "speech_tokenizer/model.safetensors",
                 "speech_tokenizer/preprocessor_config.json")
    options = {"cache_dir": CACHE}
    folders = [cached]
    if sys.platform == "win32":
        # A standard Windows account can download here without symlink privileges.
        local = CACHE / "mio-windows-cuda" / repository / revision
        options = {"local_dir": local}
        folders.insert(0, local)
    for folder in folders:
        if all((folder / name).is_file() for name in files):
            return folder
    return Path(snapshot_download(repo, revision=revision, token=False,
                                  allow_patterns=["*.json", "*.safetensors", "*.txt"], **options))


def cuda_device():
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("PyTorch CUDA is unavailable. Verify the NVIDIA driver and CUDA wheel.")
    if not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError("The CUDA backend requires native BF16 support.")
    return torch.cuda.get_device_name(0)


def load_model(repo):
    global loaded_name, loaded_model
    if repo == loaded_name:
        return loaded_model

    import torch

    device = cuda_device()
    unload_model()
    path = model_snapshot(repo)
    if repo == DIALOGUE:
        model = load_breeze(path)
    else:
        from qwen_tts import Qwen3TTSModel

        model = Qwen3TTSModel.from_pretrained(
            str(path), device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa"
        )
    loaded_name, loaded_model = repo, model
    log.info("Loaded %s on %s", repo, device)
    return loaded_model


def unload_model():
    global loaded_name, loaded_model
    loaded_name = loaded_model = None
    gc.collect()

    import torch

    torch.cuda.empty_cache()


def load_breeze(path):
    source = str(source_path())
    if source not in sys.path:
        sys.path.insert(0, source)
    from breeze_infer.runtime import load_runtime, update_generation_config_for_breeze
    from models.fast_streaming import FastBreezeStreamingRuntime, FastStreamingConfig

    tokenizer, model, codec = load_runtime(path, device="cuda:0", attn_implementation="eager")
    update_generation_config_for_breeze(model)
    config = FastStreamingConfig(max_new_tokens=1500, max_seq_len=2048, repetition_penalty=1.1)
    return tokenizer, model, codec, FastBreezeStreamingRuntime(model, codec, config, tokenizer=tokenizer)


def breeze_audio(engine, payload):
    from breeze_infer.runtime import set_all_seeds
    from breeze_infer.templates import (
        get_template,
        prepare_inputs,
        select_template_name,
    )

    tokenizer, model, codec, runtime = engine
    segment = {"id": "mio-voice", "text": payload.input, "speaker": "S0"}
    if payload.instruct:
        segment["instruction"] = payload.instruct
    if payload.ref_audio:
        segment.update(ref_audio_path=payload.ref_audio, ref_text=payload.ref_text)
    seed = payload.seed if payload.seed is not None else secrets.randbits(32)
    set_all_seeds(seed)
    template = get_template(select_template_name(segment))
    inputs = prepare_inputs(
        tokenizer, codec, model, [segment], template,
        guidance_scale=4.0 if payload.instruct else 1.0,
        guidance_scale_ref=None, guidance_scale_ins=None,
    )
    with closing(runtime.iter_audio_chunks(inputs, request_id=segment["id"], seed=seed)) as chunks:
        return [chunk.audio for chunk in chunks], runtime.sample_rate


def qwen_audio(engine, repo, payload):
    import torch

    if payload.seed is not None:
        torch.manual_seed(payload.seed)
    language = payload.lang_code or "auto"
    options = payload.model_dump(
        include={"temperature", "top_p", "top_k", "repetition_penalty"}, exclude_none=True
    )
    if payload.max_tokens is not None:
        options["max_new_tokens"] = payload.max_tokens
    if repo == BASE:
        samples, rate = sf.read(payload.ref_audio, dtype="float32", always_2d=True)
        return engine.generate_voice_clone(
            text=payload.input, language=language, ref_audio=(samples.mean(axis=1), rate),
            ref_text=payload.ref_text, **options,
        )
    return engine.generate_voice_design(
        text=payload.input, language=language, instruct=payload.instruct, **options,
    )


@router.get("/v1/models")
async def list_models():
    name = loaded_name
    data = [] if name is None else [
        {"id": name, "object": "model", "created": int(time()), "owned_by": "system"}
    ]
    return {"object": "list", "data": data}


@router.post("/v1/models")
async def add_model(model_name: str):
    repo = model_repo(model_name)
    await asyncio.to_thread(load_model, repo)
    return {"status": "success", "message": f"Model {model_name} added successfully"}


@router.delete("/v1/models", status_code=204)
async def remove_model(model_name: str):
    if model_repo(model_name) != loaded_name:
        raise HTTPException(404, f"Model '{model_name}' not found")
    await asyncio.to_thread(unload_model)
    return Response(status_code=204)


@router.post("/v1/audio/speech")
async def speech(payload: SpeechRequest):
    # Loopback callers can occupy Starlette's worker pool while they wait for speech.
    return await asyncio.to_thread(synthesize, payload)


def synthesize(payload):
    repo = model_repo(payload.model)
    if not payload.input.strip():
        raise HTTPException(400, "请输入台词")
    if payload.lang_code and payload.lang_code.lower() not in languages:
        raise HTTPException(400, "不支持的语音语言")
    has_reference = bool(payload.ref_audio)
    if (has_reference != bool(payload.ref_text and payload.ref_text.strip())
            or (repo == BASE and not has_reference)):
        raise HTTPException(400, "参考音频和参考文本必须同时提供")
    if has_reference and not Path(payload.ref_audio).is_file():
        raise HTTPException(400, "找不到参考音频")
    if repo == CUDA_DESIGN and (has_reference or not (payload.instruct and payload.instruct.strip())):
        raise HTTPException(400, "VoiceDesign 需要音色描述")

    engine = load_model(repo)
    if repo == DIALOGUE:
        chunks, rate = breeze_audio(engine, payload)
    else:
        chunks, rate = qwen_audio(engine, repo, payload)
    if not chunks:
        raise HTTPException(502, "语音模型没有返回音频")
    samples = np.concatenate(chunks)
    if not samples.size or not np.isfinite(samples).all():
        raise HTTPException(502, "语音模型返回了无效的音频")
    output = io.BytesIO()
    if payload.response_format == "pcm":
        sf.write(output, samples, rate, format="RAW", subtype="PCM_16", endian="LITTLE")
    else:
        sf.write(output, samples, rate, format=payload.response_format.upper())
    return Response(output.getvalue(), media_type=f"audio/{payload.response_format}")
