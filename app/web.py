"""Local voice workstation and loopback speech API."""

import asyncio
import hashlib
import io
import json
import logging
import os
import re
import socket
import subprocess
import tempfile
import wave
from contextlib import closing, suppress
from datetime import datetime
from http.client import HTTPConnection
from http.client import HTTPException as HTTPClientError
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Annotated
from uuid import uuid4

import requests
import soundfile as sf
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import UUID4
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse

from . import journey, narrator, project_library, studio_projects
from .config import (
    API_PORT,
    CUDA_DEFAULT,
    DEFAULT,
    LANGUAGES,
    MODELS,
    OUTPUTS,
    ROOT,
    USE_CUDA,
    ffmpeg_path,
    profiles,
)
from .generation_control import GenerationCancelled
from .lab_schema import Take, TakeLanguage
from .reference_models import BASE, DIALOGUE, MLX_BASE, REVISIONS

API = f"http://127.0.0.1:{API_PORT}"
STATIC = ROOT / "app" / "static"
log = logging.getLogger(__name__)


class LocalRequests:
    """Serialize upstream speech/model requests through the last response chunk."""

    def __init__(self, app):
        self.app = app
        self.gpu = asyncio.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            origin = Headers(scope=scope).get("origin")
            ports = (API_PORT, int(os.getenv("VOICELAB_BOUND_UI_PORT", str(API_PORT))))
            allowed = {
                f"http://{host}:{port}"
                for host in ("127.0.0.1", "localhost")
                for port in ports
            }
            if origin and origin not in allowed:
                return await PlainTextResponse("Local origins only", 403)(
                    scope, receive, send
                )
            path = scope["path"]
            if path in ("/v1/models", "/v1/audio/speech") and scope["method"] != "GET":
                async with self.gpu:
                    return await self.app(scope, receive, send)
        await self.app(scope, receive, send)


if USE_CUDA:
    from . import cuda_speech

    app = FastAPI(docs_url=None, redoc_url=None)
    app.include_router(cuda_speech.router)
else:
    from . import mlx_speech

    app = FastAPI(docs_url=None, redoc_url=None, lifespan=mlx_speech.server.app_lifespan)
    mlx_speech.attach(app)
app.add_middleware(LocalRequests)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount(
    "/audition-audio",
    StaticFiles(directory=OUTPUTS / "auditions", check_dir=False),
    name="audition-audio",
)
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

class ProfileRequest(studio_projects.RoleTemplate):
    model: str = DEFAULT


@app.get("/")
def studio():
    return FileResponse(STATIC / "index.html")


@app.get("/lab/config")
def configuration():
    return {
        "models": [CUDA_DEFAULT] if USE_CUDA else list(MODELS),
        "default": DEFAULT,
        "languages": LANGUAGES,
        "profiles": profiles(),
        "project_files": True,
        "take_files": True,
        "narrators": [
            {"id": voice_id, "name": voice.name, "url": f"/lab/voices/{voice_id}/preview"}
            for voice_id, voice in narrator.available_voices()
        ],
    }


@app.post("/lab/profiles", status_code=201)
def create_profile(data: ProfileRequest):
    if data.model not in MODELS:
        raise HTTPException(400, "未知语音模型")
    model = MODELS[data.model]
    profile = {
        **data.model_dump(exclude={"model"}),
        "status": "自定义角色模板",
        "model": model["repo"],
        "revision": model["revision"],
    }
    slug = "custom-" + uuid4().hex
    folder = ROOT / "characters" / slug
    folder.mkdir(parents=True)
    try:
        studio_projects.write(folder / "voice_profile.json", profile)
    except OSError:
        with suppress(OSError):
            folder.rmdir()
        raise
    return {"id": slug, "profile": profile}


def stored_takes():
    files = (
        file
        for character in (*profiles(), "clone")
        for file in (OUTPUTS / character).glob("*.json")
    )
    for file in sorted(files, key=lambda p: p.name, reverse=True):
        wav = file.with_suffix(".wav")
        if not wav.is_file():
            continue
        try:
            yield wav, studio_projects.read(file)
        except FileNotFoundError:
            continue


def take_file_id(path):
    return f"take-{path.parent.name}-{path.name}"


def take_library_folder(_request=None):
    return OUTPUTS / "take-library"


def take_library_items(_folder):
    items = {}
    for wav, row in stored_takes():
        key = take_file_id(wav)
        title = re.sub(r"[/\\\x00-\x1f\x7f]+", " ", row["text"]).strip()[:48] or wav.stem
        items[key] = {"id": key, "name": f"{title}.wav", "detail": row["character"],
                      "kind": "audio", "origin": "generated", "path": wav,
                      "created": row["created"], "size": wav.stat().st_size}
    return items


def delete_take_files(_folder, items):
    for item in items:
        wav = item["path"]
        wav.unlink(missing_ok=True)
        wav.with_suffix(".json").unlink(missing_ok=True)


app.include_router(project_library.file_routes(
    "/lab/take-files", take_library_folder, take_library_items, studio_projects.read,
    studio_projects.write, Lock(), delete_take_files, allow_upload=False,
))


@app.get("/lab/history")
def history():
    state = project_library.library_state(take_library_folder(), studio_projects.read)
    records = []
    for wav, row in stored_takes():
        edit = state["edits"].get(take_file_id(wav), {})
        if edit.get("name"):
            row["display_name"] = edit["name"]
        if edit.get("folder") in state["folders"]:
            row["folder"] = state["folders"][edit["folder"]]
        records.append(row)
    return records


@app.get("/takes/{character}/{filename}")
def audio(character: str, filename: str):
    if (
        (character != "clone" and character not in profiles())
        or Path(filename).name != filename
        or not filename.endswith(".wav")
    ):
        raise HTTPException(404)
    path = OUTPUTS / character / filename
    if not path.is_file():
        raise HTTPException(404)
    return FileResponse(path, media_type="audio/wav")


def local_request(method, route, **kwargs):
    # Keep text and audio on the loopback interface even on a Mac with proxy settings.
    with requests.Session() as session:
        session.trust_env = False
        response = session.request(method, API + route, timeout=(5, 1800), **kwargs)
        if not response.ok:
            raise HTTPException(502, response.text[:1200])
        return response


@app.get("/lab/voices/{voice_id}/preview")
def narrator_preview(voice_id: str):
    if voice_id not in narrator.VOICES:
        raise HTTPException(404)
    try:
        wav, _ = narrator.reference(voice_id)
    except ValueError as exc:
        raise HTTPException(503, str(exc)) from exc
    return FileResponse(wav, media_type="audio/wav")


def clone_speech(text, language, audio, transcript, seed=None):
    payload = {"model": BASE, "input": text, "lang_code": language, "response_format": "wav",
               "ref_audio": str(audio), "ref_text": transcript}
    if seed is not None:
        payload["seed"] = seed
    return local_request("POST", "/v1/audio/speech", json=payload).content


def speech_bytes(payload, control=None):
    if control is None:
        return local_request("POST", "/v1/audio/speech", json=payload).content

    control.check()
    stream_payload = {**payload, "stream": True, "streaming_interval": 0.5, "response_format": "pcm"}
    with closing(HTTPConnection("127.0.0.1", API_PORT, timeout=5)) as connection:
        connection.connect()
        sock = connection.sock
        sock.settimeout(1800)

        def disconnect():
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

        with control.interrupt_with(disconnect):
            try:
                connection.request("POST", "/v1/audio/speech", json.dumps(stream_payload),
                                   {"Content-Type": "application/json"})
                with connection.getresponse() as response:
                    if response.status >= 400:
                        raise HTTPException(502, response.read(1200).decode(errors="replace"))
                    samples = response.read()
            except (OSError, HTTPClientError):
                control.check()
                raise

    control.check()
    if not samples or len(samples) % 2:
        raise ValueError("语音模型返回了无效的 PCM 音频")
    wav = io.BytesIO()
    with wave.open(wav, "wb") as output:
        output.setparams((1, 2, journey.RATE, 0, "NONE", "not compressed"))
        output.writeframes(samples)
    return wav.getvalue()


def request_speech(model, text, language, instruct, seed=None, reference=None, control=None):
    if reference:
        return clone_speech(text, language, *reference, seed=seed)
    if model == BASE or (USE_CUDA and model == MLX_BASE):
        return clone_speech(text, language, *narrator.reference(narrator.DEFAULT_VOICE), seed=seed)
    payload = {
        "input": text,
        "lang_code": language,
        "response_format": "wav",
    }
    payload.update(model=MODELS[model]["repo"], instruct=instruct)
    if seed is not None:
        payload["seed"] = seed
    return speech_bytes(payload, control)


app.include_router(journey.router(request_speech))


@app.post("/lab/takes")
def synthesize(take: Take):
    if take.character not in profiles() or take.model not in MODELS:
        raise HTTPException(400, "未知角色或模型")
    return save_take(take, OUTPUTS / take.character, f"/takes/{take.character}")


def normalize_reference_audio(raw_bytes: bytes, suffix: str, target_wav: Path):
    if not raw_bytes:
        raise HTTPException(400, "参考音频文件为空")
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(413, "参考音频不能超过 25 MB")
    if ffmpeg := ffmpeg_path():
        with tempfile.NamedTemporaryFile(suffix=suffix or ".audio", delete=False) as src:
            src_path = Path(src.name)
            src.write(raw_bytes)
        try:
            proc = subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error",
                    "-i", str(src_path),
                    "-ar", str(journey.RATE),
                    "-ac", "1",
                    "-c:a", "pcm_s16le",
                    str(target_wav),
                ],
                check=False,
                capture_output=True,
            )
            if proc.returncode != 0:
                detail = proc.stderr.decode(errors="replace").strip() or "无法解码参考音频"
                raise HTTPException(400, f"参考音频格式无效：{detail}")
        finally:
            src_path.unlink(missing_ok=True)
    else:
        try:
            samples, rate = sf.read(io.BytesIO(raw_bytes), dtype="float32")
        except Exception as exc:
            raise HTTPException(503, "需要本机 ffmpeg 来转换非 WAV 格式参考音频") from exc
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        if rate != journey.RATE:
            raise HTTPException(503, "需要本机 ffmpeg 来重采样参考音频到 24 kHz")
        sf.write(target_wav, samples, journey.RATE, subtype="PCM_16")
    info = sf.info(target_wav)
    if info.frames <= 0 or info.duration < 0.3:
        raise HTTPException(400, "参考音频时长过短，请提供至少 0.3 秒的人声")


@app.post("/lab/clone")
async def synthesize_clone(
    audio: Annotated[UploadFile, File(...)],
    ref_text: Annotated[str, Form(...)],
    text: Annotated[str, Form(...)],
    language: Annotated[TakeLanguage, Form(...)],
    candidate_group_id: Annotated[UUID4 | None, Form()] = None,
):
    transcript = ref_text.strip()
    target_text = text.strip()
    if not transcript:
        raise HTTPException(422, "请填写或拖入参考音频读出的台词")
    if not target_text:
        raise HTTPException(422, "请填写需要生成的新台词")
    raw_bytes = await audio.read()
    suffix = Path(audio.filename or "").suffix.lower()
    folder = OUTPUTS / "clone"
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    name = now.strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8]
    wav = folder / (name + ".wav")
    metadata = wav.with_suffix(".json")
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_ref:
        ref_wav = Path(tmp_ref.name)
    start = perf_counter()
    try:
        await run_in_threadpool(normalize_reference_audio, raw_bytes, suffix, ref_wav)
        result = await run_in_threadpool(clone_speech, target_text, language, ref_wav, transcript)
        elapsed = perf_counter() - start
        wav.write_bytes(result)
        info = sf.info(wav)
        if info.format != "WAV" or info.frames <= 0:
            raise ValueError("API 没有返回有效的 WAV")
        details = {
            "character": "clone",
            "name": "声音克隆",
            "language": language,
            "text": target_text,
            "instruct": f"参考文本：{transcript}",
            "created": now.isoformat(),
            "model": BASE,
            "revision": REVISIONS[BASE],
            "duration": info.duration,
            "rate": info.samplerate,
            "elapsed": elapsed,
            "rtf": elapsed / info.duration,
            "url": f"/takes/clone/{wav.name}",
        }
        if candidate_group_id is not None:
            details["candidate_group_id"] = str(candidate_group_id)
        with tempfile.NamedTemporaryFile("w", dir=folder, encoding="utf-8", delete=False, suffix=".tmp") as tmp:
            json.dump(details, tmp, indent=2, ensure_ascii=False)
        os.replace(tmp.name, metadata)
        return details
    except Exception as e:
        wav.unlink(missing_ok=True)
        log.exception("声音克隆生成失败")
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(502, str(e)) from e
    finally:
        ref_wav.unlink(missing_ok=True)


def project_take(project_folder, settings, line, reference, seed_override=None, control=None):
    folder = project_folder / "audio"
    take = Take(**settings, **line)
    return save_take(take, folder, f"/lab/projects/{project_folder.name}/audio", reference, seed_override, control)


def save_take(take, folder, audio_url, reference=None, seed_override=None, control=None):
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    name = now.strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8]
    wav = folder / (name + ".wav")
    metadata = wav.with_suffix(".json")
    seed = seed_override
    if seed is None and take.name is not None:
        seed = int.from_bytes(hashlib.sha256(take.name.encode()).digest()[:4], "big")
    start = perf_counter()
    try:
        if reference is None:
            result = request_speech(take.model, take.text, take.language, take.instruct, seed=seed, control=control)
            model = CUDA_DEFAULT if USE_CUDA else take.model
            revision = MODELS[model]["revision"]
        else:
            reference_path = folder / Path(reference["url"]).name
            if not reference_path.is_file():
                raise HTTPException(409, f"找不到 {take.name} 的试音样本，请重新生成试音。")
            payload = {"model": DIALOGUE, "input": take.text, "lang_code": take.language,
                       "response_format": "wav", "instruct": take.instruct,
                       "ref_audio": str(reference_path), "ref_text": reference["text"], "seed": seed}
            result = speech_bytes(payload, control)
            model, revision = DIALOGUE, REVISIONS[DIALOGUE]
        elapsed = perf_counter() - start
        if take.duration_seconds is None:
            wav.write_bytes(result)
        else:
            target_samples = round(take.duration_seconds * journey.RATE)
            fitted, _, _ = journey.fit_audio_samples(result, target_samples)
            sf.write(wav, fitted, journey.RATE, subtype="PCM_16")
        if control is not None:
            control.check()
        info = sf.info(wav)
        if info.format != "WAV" or info.frames <= 0:
            raise ValueError("API 没有返回有效的 WAV")
        details = dict(
            **take.model_dump(mode="json", exclude={"model"}, exclude_none=True),
            created=now.isoformat(),
            model=model,
            revision=revision,
            duration=info.duration,
            rate=info.samplerate,
            elapsed=elapsed,
            rtf=elapsed / info.duration,
            url=f"{audio_url}/{wav.name}",
        )
        if seed is not None:
            details["seed"] = seed
        if reference is not None:
            details["reference_url"] = reference["url"]
        with tempfile.NamedTemporaryFile(
            "w", dir=folder, encoding="utf-8", delete=False, suffix=".tmp"
        ) as tmp:
            json.dump(details, tmp, indent=2, ensure_ascii=False)
        os.replace(tmp.name, metadata)
        return details
    except GenerationCancelled:
        wav.unlink(missing_ok=True)
        raise
    except Exception as e:
        wav.unlink(missing_ok=True)
        if control is not None:
            control.check()
        log.exception("生成失败")
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(502, str(e)) from e


app.include_router(studio_projects.router(project_take, profiles))


@app.post("/lab/unload")
def release():
    for entry in local_request("GET", "/v1/models").json()["data"]:
        local_request("DELETE", "/v1/models", params={"model_name": entry["id"]})
    return {"released": True}
