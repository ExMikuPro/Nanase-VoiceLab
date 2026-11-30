"""Local VoiceDesign workspace backed by MLX-Audio's speech endpoint."""

import asyncio
import json
import logging
import os
import tempfile
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Annotated, Literal
from uuid import uuid4

import requests
import soundfile as sf
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from mlx_audio import server
from pydantic import BaseModel, StringConstraints
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse

from . import journey
from .audio_generator import get_model, unload_model
from .config import API_PORT, DEFAULT, LANGUAGES, MODELS, OUTPUTS, ROOT, profiles

API = f"http://127.0.0.1:{API_PORT}"
STATIC = ROOT / "app" / "static"
KEYS = {spec["repo"]: key for key, spec in MODELS.items()}
log = logging.getLogger(__name__)


class PinnedModels(server.ModelProvider):
    """Use pinned, verified snapshots with the upstream model provider interface."""

    def load_model(self, model_name):
        if model_name not in KEYS:
            raise HTTPException(400, "请选择 models.json 中的 VoiceDesign 模型")
        if model_name not in self.models:
            self.models.clear()
            try:
                self.models[model_name] = get_model(KEYS[model_name])
            except Exception:
                unload_model()
                raise
        return self.models[model_name]

    async def remove_model(self, model_name):
        removed = await super().remove_model(model_name)
        if removed:
            unload_model()
        return removed


class LocalRequests:
    """Serialize upstream speech/model requests through the last response chunk."""

    def __init__(self, app):
        self.app = app
        self.gpu = asyncio.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            origin = Headers(scope=scope).get("origin")
            ports = (API_PORT, int(os.environ["VOICELAB_BOUND_UI_PORT"]))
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


server.model_provider = PinnedModels()
app = FastAPI(docs_url=None, redoc_url=None, lifespan=server.app_lifespan)
app.add_middleware(LocalRequests)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount(
    "/audition-audio",
    StaticFiles(directory=OUTPUTS / "auditions", check_dir=False),
    name="audition-audio",
)
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

Nonempty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Take(BaseModel):
    character: str
    model: str
    language: Literal["Japanese", "Chinese", "English"]
    text: Nonempty
    instruct: Nonempty


@app.get("/")
def studio():
    return FileResponse(STATIC / "index.html")


@app.get("/lab/config")
def configuration():
    return {
        "models": list(MODELS),
        "default": DEFAULT,
        "languages": LANGUAGES,
        "profiles": profiles(),
    }


@app.get("/lab/history")
def history():
    records = []
    for file in sorted(OUTPUTS.glob("*/*.json"), key=lambda p: p.name, reverse=True):
        if file.with_suffix(".wav").is_file():
            records.append(json.loads(file.read_text()))
    return records


@app.get("/takes/{character}/{filename}")
def audio(character: str, filename: str):
    if (
        character not in profiles()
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


def request_speech(model, text, language, instruct, seed=None):
    payload = {
        "model": MODELS[model]["repo"],
        "input": text,
        "lang_code": language,
        "instruct": instruct,
        "response_format": "wav",
    }
    if seed is not None:
        payload["seed"] = seed
    return local_request("POST", "/v1/audio/speech", json=payload).content


app.include_router(journey.router(request_speech))


@app.post("/lab/takes")
def synthesize(take: Take):
    if take.character not in profiles() or take.model not in MODELS:
        raise HTTPException(400, "未知角色或模型")
    spec = MODELS[take.model]
    folder = OUTPUTS / take.character
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now().astimezone()
    name = now.strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid4().hex[:8]
    wav = folder / (name + ".wav")
    metadata = wav.with_suffix(".json")
    start = perf_counter()
    try:
        result = request_speech(take.model, take.text, take.language, take.instruct)
        elapsed = perf_counter() - start
        wav.write_bytes(result)
        info = sf.info(wav)
        if info.format != "WAV" or info.frames <= 0:
            raise ValueError("API 没有返回有效的 WAV")
        details = dict(
            **take.model_dump(),
            created=now.isoformat(),
            revision=spec["revision"],
            duration=info.duration,
            rate=info.samplerate,
            elapsed=elapsed,
            rtf=elapsed / info.duration,
            url=f"/takes/{take.character}/{wav.name}",
        )
        with tempfile.NamedTemporaryFile(
            "w", dir=folder, delete=False, suffix=".tmp"
        ) as tmp:
            json.dump(details, tmp, indent=2, ensure_ascii=False)
        os.replace(tmp.name, metadata)
        return details
    except Exception as e:
        wav.unlink(missing_ok=True)
        log.exception("生成失败")
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(502, str(e)) from e


@app.post("/lab/unload")
def release():
    for entry in local_request("GET", "/v1/models").json()["data"]:
        local_request("DELETE", "/v1/models", params={"model_name": entry["id"]})
    return {"released": True}


# Keep the official HTTP generation path, request schema and inference worker.
app.router.routes.extend(
    route
    for route in server.app.routes
    if route.path in ("/v1/audio/speech", "/v1/models")
)
