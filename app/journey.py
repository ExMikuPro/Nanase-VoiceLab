"""Build a Mio episode narration against its existing frame budget."""

import hashlib
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import zipfile
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from typing import Annotated

import numpy as np
import soundfile as sf
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints

from .config import DEFAULT, MODELS, OUTPUTS, ROOT

PROJECT = Path(
    os.getenv("MIO_JOURNEY_ROOT", ROOT.parent / "mio-compiler-journey")
).expanduser()
JOBS = OUTPUTS / "journey"
FPS = 30
RATE = 24000
SAMPLES_PER_FRAME = RATE // FPS
LANGUAGES = {"zh": "Chinese", "ja": "Japanese", "en": "English"}
Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Cue(BaseModel):
    id: Identifier
    text: Text
    pauseAfter: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Scene(BaseModel):
    id: Identifier
    chapter: str = ""
    cues: list[Cue] = Field(min_length=1)


class Script(BaseModel):
    episode: Identifier
    language: str
    pronunciations: dict[Text, Text] = {}
    scenes: list[Scene] = Field(min_length=1)


class Clip(BaseModel):
    id: Identifier
    durationFrames: int = Field(strict=True, gt=0)
    file: str = ""


class Manifest(BaseModel):
    fps: int
    clips: list[Clip] = Field(min_length=1)


class ImportRequest(BaseModel):
    script: Script | None = None
    manifest: Manifest | None = None
    instruct: Text
    model: str = DEFAULT
    voiceSeed: int | None = Field(default=None, strict=True, ge=0, le=2**32-1)


def load_project_json(episode, name):
    path = PROJECT / "src" / "video" / "episodes" / episode / name
    if not path.is_file():
        raise ValueError(
            f"找不到 {episode}/{name}。请将同一集的 script.json 和 audio-manifest.json 一起拖入。"
        )
    return json.loads(path.read_text(encoding="utf-8-sig"))


def resolve_inputs(request):
    script, manifest = request.script, request.manifest
    if script is None:
        if manifest is None:
            raise ValueError("需要台词 JSON 或音频清单")
        match = re.fullmatch(
            r"audio/([a-zA-Z0-9][a-zA-Z0-9_-]*)/[^/]+", manifest.clips[0].file
        )
        if not match:
            raise ValueError("无法识别集名，请同时拖入 script.json")
        script = Script.model_validate(load_project_json(match[1], "script.json"))
    if manifest is None:
        manifest = Manifest.model_validate(
            load_project_json(script.episode, "audio-manifest.json")
        )
    for clip in manifest.clips:
        parts = clip.file.split("/")
        if len(parts) == 3 and parts[0] == "audio" and parts[1] != script.episode:
            raise ValueError(
                f"{clip.id} 的时长清单属于 {parts[1]}，台本属于 {script.episode}"
            )
    if manifest.fps != FPS:
        raise ValueError("此视频项目的时间线为 30 fps，清单帧率与项目不一致")
    if request.model not in MODELS:
        raise ValueError("未知 VoiceDesign 模型")
    return script, manifest


def pause_frames(cue):
    if cue.pauseAfter is not None:
        return math.floor(cue.pauseAfter * FPS + 0.5)
    if cue.text[-1] in "。？！.?!":
        return 15
    return 9 if cue.text[-1] in "；：" else 7


def build_plan(request):
    script, manifest = resolve_inputs(request)
    language = LANGUAGES.get(script.language.replace("_", "-").lower().split("-")[0])
    if not language:
        raise ValueError(f"暂不支持台本语言 {script.language}")
    frames_by_id = {c.id: c.durationFrames for c in manifest.clips}
    if len(frames_by_id) != len(manifest.clips):
        raise ValueError("时长清单包含重复的台词 ID")
    if len({s.id.casefold() for s in script.scenes}) != len(script.scenes):
        raise ValueError("台本包含重复的场景 ID")
    words = script.pronunciations
    terms = "|".join(re.escape(k) for k in sorted(words, key=len, reverse=True))
    pattern = (
        re.compile(r"(?<![A-Za-z])(?:" + terms + r")(?![A-Za-z])") if terms else None
    )
    cues = []
    seen = set()
    offset = 0
    # Same frame arithmetic as episode-01/timeline.ts, including the final scene hold.
    for i, scene in enumerate(script.scenes):
        local = 36 if i == 0 else 33
        for j, cue in enumerate(scene.cues):
            if cue.id.casefold() in seen:
                raise ValueError(f"重复的台词 ID：{cue.id}")
            seen.add(cue.id.casefold())
            if cue.id not in frames_by_id:
                raise ValueError(f"{cue.id} 缺少 durationFrames，请提供配套时长清单")
            frames = frames_by_id[cue.id]
            spoken = (
                pattern.sub(lambda m: words[m[0]], cue.text) if pattern else cue.text
            )
            cues.append(
                {
                    "id": cue.id,
                    "sceneId": scene.id,
                    "chapter": scene.chapter,
                    "text": cue.text,
                    "ttsText": spoken,
                    "start": offset + local,
                    "durationFrames": frames,
                }
            )
            local += frames
            if j + 1 < len(scene.cues):
                local += pause_frames(cue)
        tail = 27 + {"scene12": 48, "scene13": 270}.get(scene.id, 0)
        # Intermediate scene tail includes 15 overlap frames, canceled by next scene's offset.
        offset += local + tail
    return {
        **({"voiceSeed": request.voiceSeed} if request.voiceSeed is not None else {}),
        "alignmentVersion": 2,
        "episode": script.episode,
        "language": language,
        "fps": FPS,
        "totalFrames": offset,
        "cues": cues,
        "model": request.model,
        "revision": MODELS[request.model]["revision"],
        "instruct": request.instruct,
    }


def save_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def fit_audio(wav, frames):
    samples, rate = sf.read(io.BytesIO(wav), dtype="float32")
    if (
        rate != RATE
        or samples.ndim != 1
        or not len(samples)
        or not np.isfinite(samples).all()
    ):
        raise ValueError("模型返回的音频格式无效")
    loud = np.flatnonzero(
        np.abs(samples) > max(0.0001, 0.005 * float(np.max(np.abs(samples))))
    )
    if not len(loud):
        raise ValueError("模型返回了静音")
    # Keep consonant onsets and release tails. Only remove quiet margins.
    source = samples[
        max(0, loud[0] - round(0.035 * rate)) : loud[-1] + 1 + round(0.07 * rate)
    ]
    target = frames * SAMPLES_PER_FRAME
    audio = source
    tempo = 1.0
    for _ in range(5):
        if len(audio) <= target:
            break
        tempo *= len(audio) / target * 1.015
        count = max(1, math.ceil(math.log2(tempo)))
        chain = ",".join([f"atempo={tempo ** (1 / count):.9f}"] * count)
        args = [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "f32le",
            "-ar",
            str(rate),
            "-ac",
            "1",
            "-i",
            "pipe:0",
            "-af",
            chain,
            "-f",
            "f32le",
            "pipe:1",
        ]
        proc = subprocess.run(
            args,
            input=source.astype("<f4", copy=False).tobytes(),
            capture_output=True,
            check=True,
        )
        audio = np.frombuffer(proc.stdout, dtype="<f4")
    if not len(audio) or len(audio) > target or np.max(np.abs(audio)) < 0.0001:
        raise ValueError("完整语句无法放入时间窗，请检查台词与分配帧数")
    gain = min(
        10 ** (-21 / 20) / max(1e-9, float(np.sqrt(np.mean(audio**2)))),
        0.89 / float(np.max(np.abs(audio))),
    )
    fitted = np.zeros(target, dtype=np.float32)
    fitted[: len(audio)] = audio * gain
    return fitted, round(tempo, 4), round(len(source) / rate, 4)


def generate_clip(speech, plan, cue):
    # Compare complete takes before considering any aggressive time compression.
    best = None
    best_penalty = float("inf")
    for attempt in range(3):
        options = {}
        if "voiceSeed" in plan:
            options["seed"] = (plan["voiceSeed"] + attempt) % (2**32)
        wav = speech(plan["model"], cue["ttsText"], plan["language"], plan["instruct"], **options)
        fitted, tempo, natural = fit_audio(wav, cue["durationFrames"])
        hop = RATE // 100
        windows = fitted[: len(fitted) // hop * hop].reshape(-1, hop)
        rms = np.sqrt(np.mean(windows**2, axis=1))
        voiced = np.flatnonzero(rms > 0.017)
        onset = voiced[0] / 100 if len(voiced) else len(fitted) / RATE
        penalty = max(0.0, onset - 0.20) * 10 + max(0.0, tempo - 1.4)
        if penalty < best_penalty:
            best = fitted, tempo, natural
            best_penalty = penalty
        if penalty == 0:
            break
    return best


def export_episode(folder, plan, clips):
    episode = plan["episode"]
    manifest = {
        "engine": "mlx-audio " + version("mlx-audio"),
        "model": MODELS[plan["model"]]["repo"],
        "revision": plan["revision"],
        "fps": FPS,
        "clips": clips,
    }
    save_json(folder / "audio-manifest.json", manifest)
    with sf.SoundFile(
        folder / "narration.wav", "w", RATE, 1, subtype="PCM_16"
    ) as track:
        for cue in plan["cues"]:
            offset = cue["start"] * SAMPLES_PER_FRAME
            track.write(np.zeros(offset - track.tell(), dtype="int16"))
            data, _ = sf.read(folder / "clips" / (cue["id"] + ".wav"), dtype="int16")
            track.write(data)
        track.write(
            np.zeros(
                plan["totalFrames"] * SAMPLES_PER_FRAME - track.tell(), dtype="int16"
            )
        )
    with zipfile.ZipFile(
        folder / "materials.tmp", "w", compression=zipfile.ZIP_DEFLATED, compresslevel=2
    ) as package:
        package.write(
            folder / "audio-manifest.json",
            f"src/video/episodes/{episode}/audio-manifest.json",
        )
        for clip in clips:
            package.write(
                folder / "clips" / (clip["id"] + ".wav"), "public/" + clip["file"]
            )
    (folder / "materials.tmp").replace(folder / "materials.zip")


def router(speech: Callable):
    routes = APIRouter()
    guard = threading.Lock()
    active = set()

    def run(folder, plan):
        state = {
            "status": "running",
            "done": 0,
            "total": len(plan["cues"]),
            "current": "",
        }
        try:
            clips = []
            for cue in plan["cues"]:
                ident = cue["id"]
                state.update(current=ident)
                save_json(folder / "status.json", state)
                file = folder / "clips" / (ident + ".wav")
                meta = file.with_suffix(".json")
                if meta.is_file() and file.is_file():
                    clip = read_json(meta)
                else:
                    data, tempo, natural = generate_clip(speech, plan, cue)
                    sf.write(file, data, RATE, subtype="PCM_16")
                    digest = hashlib.sha256(file.read_bytes()).hexdigest()
                    clip = {
                        "id": ident,
                        "file": f"audio/{plan['episode']}/{ident}.wav",
                        "durationSec": len(data) / RATE,
                        "durationFrames": cue["durationFrames"],
                        "ttsText": cue["ttsText"],
                        "sha256": digest,
                        "key": digest[:16],
                        "tempo": tempo,
                        "naturalSec": natural,
                    }
                    save_json(meta, clip)
                clips.append(clip)
                state["done"] = len(clips)
            export_episode(folder, plan, clips)
            state.update(
                status="complete",
                current="",
                accelerated=sum(c["tempo"] > 1.4 for c in clips),
            )
        except Exception as e:
            logging.getLogger(__name__).exception(
                "Journey narration failed at %s", state["current"]
            )
            state.update(status="failed", error=str(e))
        finally:
            with guard:
                save_json(folder / "status.json", state)
                active.discard(folder.name)

    @routes.get("/journey")
    def page():
        return FileResponse(ROOT / "app/static/journey.html")

    @routes.post("/lab/journey")
    def start(payload: ImportRequest):
        try:
            plan = build_plan(payload)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        if not shutil.which("ffmpeg"):
            raise HTTPException(503, "需要本机 ffmpeg 来对齐长句。")
        key = hashlib.sha256(
            json.dumps(plan, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:24]
        folder = JOBS / key
        with guard:
            if key not in active and not (folder / "materials.zip").is_file():
                if active:
                    raise HTTPException(409, "另一集旁白正在生成，请在完成后再次拖入。")
                (folder / "clips").mkdir(parents=True, exist_ok=True)
                save_json(folder / "plan.json", plan)
                save_json(
                    folder / "status.json",
                    {
                        "status": "running",
                        "done": 0,
                        "total": len(plan["cues"]),
                        "current": "",
                    },
                )
                active.add(key)
                threading.Thread(target=run, args=(folder, plan), daemon=True).start()
        return {"id": key}

    def job(key):
        if (
            not re.fullmatch(r"[a-f0-9]{24}", key)
            or not (JOBS / key / "plan.json").is_file()
        ):
            raise HTTPException(404, "找不到这次配音")
        return JOBS / key

    @routes.get("/lab/journey/{key}")
    def status(key: str):
        folder = job(key)
        with guard:
            state = read_json(folder / "status.json")
            if (folder / "materials.zip").is_file():
                state.update(status="complete", done=state["total"], current="")
            elif state["status"] == "running" and key not in active:
                state.update(
                    status="failed", error="服务已重启，重新拖入相同文件可继续生成"
                )
        return state

    @routes.get("/lab/journey/{key}/plan")
    def show_plan(key: str):
        return read_json(job(key) / "plan.json")

    @routes.get("/lab/journey/{key}/files/{name}")
    def download(key: str, name: str):
        folder = job(key)
        if (
            name not in {"narration.wav", "materials.zip", "audio-manifest.json"}
            or not (folder / "materials.zip").is_file()
        ):
            raise HTTPException(404)
        return FileResponse(folder / name, filename=name)

    @routes.get("/lab/journey/{key}/clips/{cue_id}")
    def preview(key: str, cue_id: Identifier):
        folder = job(key) / "clips"
        if not (folder / (cue_id + ".json")).is_file():
            raise HTTPException(404)
        return FileResponse(folder / (cue_id + ".wav"), media_type="audio/wav")

    return routes
