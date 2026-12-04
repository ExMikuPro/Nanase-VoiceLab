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
import tempfile
import threading
import zipfile
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

import numpy as np
import soundfile as sf
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from filelock import FileLock
from pydantic import BaseModel, Field, StringConstraints

from . import narrator
from .config import DEFAULT, MODELS, OUTPUTS, ROOT, USE_CUDA, ffmpeg_path
from .reference_models import BASE, REVISIONS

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


class Cue(BaseModel, extra="allow"):
    id: Identifier
    text: Text
    ttsText: Text | None = None
    pauseAfter: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Scene(BaseModel, extra="allow"):
    id: Identifier
    chapter: str = ""
    cues: list[Cue] = Field(min_length=1)


class Script(BaseModel, extra="allow"):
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
    voiceId: Identifier | None = None
    instruct: Text | None = None
    model: str = DEFAULT
    voiceSeed: int | None = Field(default=None, strict=True, ge=0, le=2**32-1)


class CueEdit(BaseModel):
    cueId: Identifier
    text: Text
    mode: Literal["dialogue", "subtitle", "pronunciation"] = "dialogue"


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
    if request.voiceId is None:
        if request.model not in MODELS:
            raise ValueError("未知 VoiceDesign 模型")
        if not request.instruct:
            raise ValueError("请填写旁白声音指导")
    return script, manifest


def pause_frames(cue):
    if cue.pauseAfter is not None:
        return math.floor(cue.pauseAfter * FPS + 0.5)
    if cue.text[-1] in "。？！.?!":
        return 15
    return 9 if cue.text[-1] in "；：" else 7


def design_seed(model, instruct):
    # The same custom voice gets the same starting seed on repeat imports.
    return int.from_bytes(hashlib.sha256(f"{model}\0{instruct}".encode()).digest()[:4], "big")


def build_plan(request, inputs=None):
    script, manifest = inputs or resolve_inputs(request)
    language = LANGUAGES.get(script.language.replace("_", "-").lower().split("-")[0])
    if not language:
        raise ValueError(f"暂不支持台本语言 {script.language}")
    frames_by_id = {c.id: c.durationFrames for c in manifest.clips}
    if len(frames_by_id) != len(manifest.clips):
        raise ValueError("时长清单包含重复的台词 ID")
    if len({s.id.casefold() for s in script.scenes}) != len(script.scenes):
        raise ValueError("台本包含重复的场景 ID")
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
            cues.append(
                {
                    "id": cue.id,
                    "sceneId": scene.id,
                    "chapter": scene.chapter,
                    "text": cue.text,
                    "ttsText": cue.ttsText if cue.ttsText is not None else cue.text,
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
        "alignmentVersion": 2,
        "seedPolicyVersion": 1,
        "episode": script.episode,
        "language": language,
        "fps": FPS,
        "totalFrames": offset,
        "cues": cues,
        **(narrator.settings(request.voiceId) if request.voiceId else {
            "model": request.model,
            "revision": MODELS[request.model]["revision"],
            "instruct": request.instruct,
            "voiceSeed": request.voiceSeed if request.voiceSeed is not None else design_seed(request.model, request.instruct),
        }),
    }


def save_json(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def editing_script(folder, plan):
    snapshot = folder / "script.json"
    if snapshot.is_file():
        return read_json(snapshot)
    # Older jobs persisted only their plan. Recover matching episode metadata when available.
    try:
        script = load_project_json(plan["episode"], "script.json")
    except (OSError, ValueError):
        script = {}
    scenes = {scene["id"]: scene for scene in script.get("scenes", [])}
    recovered = []
    for cue in plan["cues"]:
        if not recovered or recovered[-1]["id"] != cue["sceneId"]:
            scene = scenes.get(cue["sceneId"], {})
            recovered.append({**scene, "id": cue["sceneId"], "chapter": cue["chapter"], "cues": []})
        original = next((c for c in scenes.get(cue["sceneId"], {}).get("cues", [])
                         if c["id"] == cue["id"] and c["text"] == cue["text"]), {})
        recovered[-1]["cues"].append({**original, "id": cue["id"], "text": cue["text"]})
    lang = next(k for k, v in LANGUAGES.items() if v == plan["language"])
    return {**script, "episode": plan["episode"], "language": script.get("language", lang),
            "scenes": recovered}


def revise_cue(plan, script, edit, parent):
    cues = plan["cues"]
    cue = next((c for c in cues if c["id"] == edit.cueId), None)
    if cue is None:
        raise HTTPException(404, "找不到这句台词")
    caption = cue["text"] if edit.mode == "pronunciation" else edit.text
    spoken = cue["ttsText"]
    if edit.mode == "pronunciation":
        spoken = edit.text
    elif edit.mode == "dialogue" and caption != cue["text"]:
        spoken = caption
    if (caption, spoken) == (cue["text"], cue["ttsText"]):
        return False
    # Preserve the actual inter-cue gap even when the new punctuation changes.
    gaps = {c["id"]: (n["start"] - c["start"] - c["durationFrames"]) / FPS
            for c, n in zip(cues, cues[1:]) if c["sceneId"] == n["sceneId"]}
    cue.update(text=caption, ttsText=spoken)
    recorded = {c["id"]: c["ttsText"] for c in cues}
    for scene in script["scenes"]:
        for line in scene["cues"]:
            if line["id"] in gaps:
                line["pauseAfter"] = gaps[line["id"]]
            if line["id"] == edit.cueId:
                line["text"] = caption
            line["ttsText"] = recorded[line["id"]]
    root = plan.get("edit", {}).get("originalJob", parent)
    plan["edit"] = {"parentJob": parent, "originalJob": root, "cueId": edit.cueId}
    if edit.mode != "dialogue":
        plan["edit"]["mode"] = edit.mode
    return True


def fit_audio(wav, frames):
    return fit_audio_samples(wav, frames * SAMPLES_PER_FRAME)


def fit_audio_samples(wav, target):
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
    audio = source
    tempo = 1.0
    for _ in range(5):
        if len(audio) <= target:
            break
        tempo *= len(audio) / target * 1.015
        count = max(1, math.ceil(math.log2(tempo)))
        chain = ",".join([f"atempo={tempo ** (1 / count):.9f}"] * count)
        args = [
            ffmpeg_path() or "ffmpeg",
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
        raise ValueError("完整语句无法放入时间窗，请检查台词与目标时长")
    gain = min(
        10 ** (-21 / 20) / max(1e-9, float(np.sqrt(np.mean(audio**2)))),
        0.89 / float(np.max(np.abs(audio))),
    )
    fitted = np.zeros(target, dtype=np.float32)
    fitted[: len(audio)] = audio * gain
    return fitted, round(tempo, 4), round(len(source) / rate, 4)


def generate_clip(speech, plan, cue, reference=None):
    # Compare complete takes before considering any aggressive time compression.
    best = None
    best_penalty = float("inf")
    # Edits keep the winning take's exact seed, including when that take was a retry.
    locked = plan.get("edit", {}).get("seed")
    for attempt in range(1 if locked is not None else 3):
        seed = locked if locked is not None else (plan["voiceSeed"] + attempt) % (2**32)
        options = {"seed": seed}
        if reference:
            options["reference"] = reference
        wav = speech(plan["model"], cue["ttsText"], plan["language"], plan.get("instruct"), **options)
        fitted, tempo, natural = fit_audio(wav, cue["durationFrames"])
        hop = RATE // 100
        windows = fitted[: len(fitted) // hop * hop].reshape(-1, hop)
        rms = np.sqrt(np.mean(windows**2, axis=1))
        voiced = np.flatnonzero(rms > 0.017)
        onset = voiced[0] / 100 if len(voiced) else len(fitted) / RATE
        penalty = max(0.0, onset - 0.20) * 10 + max(0.0, tempo - 1.4)
        if penalty < best_penalty:
            best = fitted, tempo, natural, seed
            best_penalty = penalty
        if penalty == 0:
            break
    return best


def export_episode(folder, plan, clips):
    episode = plan["episode"]
    manifest = {
        "engine": "PyTorch CUDA " + version("torch") if USE_CUDA else "mlx-audio " + version("mlx-audio"),
        "model": plan["model"] if plan.get("voiceId") else MODELS[plan["model"]]["repo"],
        **({key: plan[key] for key in ("voiceId", "voiceName", "referenceAudioSha256",
                                        "referenceTextSha256")} if plan.get("voiceId") else {}),
        **({"voiceSeed": plan["voiceSeed"]} if "voiceSeed" in plan else {}),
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
        if plan.get("edit") or plan.get("seedPolicyVersion"):
            package.write(folder / "script.json", f"src/video/episodes/{episode}/script.json")
        for clip in clips:
            package.write(
                folder / "clips" / (clip["id"] + ".wav"), "public/" + clip["file"]
            )
    (folder / "materials.tmp").replace(folder / "materials.zip")


def mp3_materials(folder):
    """Build once from the completed WAV package, including its exact script version."""
    target = folder / "materials-mp3.zip"
    if target.is_file():
        return target
    with FileLock(folder / ".mp3-export.lock"):
        if target.is_file():
            return target
        episode = read_json(folder / "plan.json")["episode"]
        manifest_name = f"src/video/episodes/{episode}/audio-manifest.json"
        with tempfile.TemporaryDirectory(dir=folder) as staging:
            archive = Path(staging) / target.name
            with zipfile.ZipFile(folder / "materials.zip") as source, zipfile.ZipFile(archive, "w") as dest:
                manifest = json.loads(source.read(manifest_name))
                replaced = {manifest_name}
                for clip in manifest["clips"]:
                    name = "public/" + clip["file"]
                    replaced.add(name)
                    samples, rate = sf.read(io.BytesIO(source.read(name)), dtype="int16")
                    encoded = io.BytesIO()
                    # libsndfile writes gapless metadata. At 24 kHz mono, 0.2 selects 128 kbps.
                    sf.write(encoded, samples, rate, format="MP3", bitrate_mode="CONSTANT",
                             compression_level=0.2)
                    data = encoded.getvalue()
                    digest = hashlib.sha256(data).hexdigest()
                    clip.update(file=PurePosixPath(clip["file"]).with_suffix(".mp3").as_posix(),
                                sha256=digest, key=digest[:16])
                    dest.writestr("public/" + clip["file"], data)
                for info in source.infolist():
                    if info.filename not in replaced:
                        dest.writestr(info, source.read(info))
                dest.writestr(manifest_name, json.dumps(manifest, ensure_ascii=False, indent=2),
                              compress_type=zipfile.ZIP_DEFLATED)
            archive.replace(target)
    return target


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
            voice_id = plan.get("voiceId")
            fixed_reference = None
            for cue in plan["cues"]:
                ident = cue["id"]
                state.update(current=ident)
                save_json(folder / "status.json", state)
                file = folder / "clips" / (ident + ".wav")
                meta = file.with_suffix(".json")
                if meta.is_file() and file.is_file():
                    clip = read_json(meta)
                else:
                    reference = None
                    voice_meta = {}
                    if voice_id:
                        if fixed_reference is None:
                            voice = narrator.VOICES[voice_id]
                            if (plan["referenceAudioSha256"], plan["referenceTextSha256"]) != (
                                voice.audio_sha, voice.text_sha
                            ):
                                raise ValueError("任务中的旁白参考素材与当前版本不一致")
                            fixed_reference = narrator.reference(voice_id)
                        reference = fixed_reference
                    elif plan.get("edit"):
                        source = JOBS / plan["edit"]["originalJob"] / "clips" / file.name
                        original = read_json(source.with_suffix(".json"))
                        reference = (source, original["ttsText"])
                        voice_meta = {"model": BASE, "revision": REVISIONS[BASE],
                                      "referenceAudioSha256": original["sha256"]}
                    data, tempo, natural, seed = generate_clip(speech, plan, cue, reference)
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
                        "seed": seed,
                        **voice_meta,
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

    def launch(plan, script, parent=None):
        if not ffmpeg_path():
            raise HTTPException(503, "需要本机 ffmpeg 来对齐长句。")
        def plan_key():
            return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]

        with guard:
            key = plan_key()
            folder = JOBS / key
            snapshot = folder / "script.json"
            if snapshot.is_file() and read_json(snapshot) != script:
                # The same spoken lines can come from scripts with different unused terms.
                plan["scriptSha256"] = hashlib.sha256(json.dumps(script, sort_keys=True).encode()).hexdigest()
                key = plan_key()
                folder = JOBS / key
            if (folder / "materials.zip").is_file() and not (folder / "script.json").exists():
                save_json(folder / "script.json", script)
            if key not in active and not (folder / "materials.zip").is_file():
                if active:
                    raise HTTPException(409, "另一集旁白正在生成，请在完成后再次拖入。")
                (folder / "clips").mkdir(parents=True, exist_ok=True)
                if parent is not None:
                    for cue in plan["cues"]:
                        if cue["id"] == plan["edit"]["cueId"] and plan["edit"].get("mode") != "subtitle":
                            continue
                        for suffix in (".wav", ".json"):
                            name = cue["id"] + suffix
                            shutil.copyfile(parent / "clips" / name, folder / "clips" / name)
                save_json(folder / "script.json", script)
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

    @routes.post("/lab/journey")
    def start(payload: ImportRequest):
        try:
            inputs = resolve_inputs(payload)
            plan = build_plan(payload, inputs)
            script = inputs[0].model_dump(exclude_none=True)
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        return launch(plan, script)

    def job(key):
        if (
            not re.fullmatch(r"[a-f0-9]{24}", key)
            or not (JOBS / key / "plan.json").is_file()
        ):
            raise HTTPException(404, "找不到这次配音")
        return JOBS / key

    @routes.post("/lab/journey/{key}/edits")
    def edit_line(key: str, payload: CueEdit):
        parent = job(key)
        if not (parent / "materials.zip").is_file():
            raise HTTPException(409, "请等当前配音完成后再编辑")
        plan = read_json(parent / "plan.json")
        script = editing_script(parent, plan)
        if not revise_cue(plan, script, payload, key):
            return {"id": key}
        if payload.mode != "subtitle":
            clip = read_json(parent / "clips" / (payload.cueId + ".json"))
            if "voiceSeed" not in plan:
                plan["voiceSeed"] = design_seed(plan["model"], plan.get("instruct", ""))
            plan["edit"]["seed"] = clip.get("seed", plan["voiceSeed"])
            plan["edit"]["seedSource"] = "clip" if "seed" in clip else "batchFallback"
        return launch(plan, script, parent)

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

    @routes.get("/lab/journey/{key}/files/materials.zip")
    def download_materials(key: str, format: Literal["wav", "mp3"] | None = None):
        folder = job(key)
        path = folder / "materials.zip"
        if not path.is_file():
            raise HTTPException(404)
        if format == "mp3":
            try:
                path = mp3_materials(folder)
            except (OSError, sf.LibsndfileError, zipfile.BadZipFile) as exc:
                logging.getLogger(__name__).exception("MP3 export failed for %s", key)
                raise HTTPException(503, "无法导出 MP3，请检查素材文件、磁盘空间和本机 MP3 编码器") from exc
        filename = f"materials-{format}.zip" if format else "materials.zip"
        return FileResponse(path, media_type="application/zip", filename=filename)

    @routes.get("/lab/journey/{key}/files/{name}")
    def download(key: str, name: str):
        folder = job(key)
        if (
            name not in {"narration.wav", "audio-manifest.json"}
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
