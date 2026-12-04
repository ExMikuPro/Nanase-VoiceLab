"""Project-local speaker references and persistent dialogue batches."""

import json
import logging
import re
import secrets
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid4
from zipfile import ZipFile

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, StringConstraints, ValidationError
from starlette.background import BackgroundTask

from . import project_library
from .config import MODELS, OUTPUTS
from .generation_control import GenerationCancelled, GenerationControl
from .lab_schema import BatchRequest, Script, Text

PROJECTS = OUTPUTS / "studio-projects"
DEFAULT_PROJECT_APPEARANCE = {"icon": "folder", "color": "#275a4c"}
log = logging.getLogger(__name__)


class ProjectName(BaseModel):
    title: Annotated[Text, StringConstraints(max_length=100)]


class ProjectDetails(ProjectName):
    icon: Literal["folder", "mic", "chat", "filmstrip", "book-open", "headphones",
                  "music-note-2", "sparkle"] = DEFAULT_PROJECT_APPEARANCE["icon"]
    color: Literal["#275a4c", "#537360", "#3b5d70", "#8c5f45", "#a4433b",
                   "#6b5876"] = DEFAULT_PROJECT_APPEARANCE["color"]


class RoleTemplate(BaseModel, extra="forbid"):
    name: Annotated[Text, StringConstraints(max_length=100)]
    language: Literal["Japanese", "Chinese", "English"]
    description: Text
    pitch: str = ""
    timbre: str = ""
    pace: str = ""
    emotions: list[Text] = Field(default_factory=list)
    pronunciation: str = ""
    textures: list[Literal["贴近耳语", "带点笑意", "句尾上扬"]] = Field(default_factory=list)
    test_line: str = ""


class VoiceSelection(BaseModel):
    name: Text
    url: Text


def timestamp():
    return datetime.now().astimezone().isoformat()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            json.dump(value, tmp, ensure_ascii=False)
            tmp.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_project(file, batches=None):
    project = read(file)
    if "voice_versions" in project:
        return project
    if batches is None:
        batches = [read(path) for path in file.parent.glob("batch-*.json")]
    archived = [read(path) for path in (file.parent / ".trash").glob("batch-*.json")]
    versions = {}
    # Before versioning, an audition was approved when its batch entered formal synthesis or completed.
    for batch in sorted([*batches, *archived], key=lambda item: item["created"]):
        formal_stage = (batch.get("current") or "").startswith(("正式台词", "等待生成正式台词"))
        if batch["status"] == "done" or formal_stage or any(row["kind"] == "line" for row in batch["takes"]):
            for row in batch["takes"]:
                if row["kind"] == "audition":
                    versions.setdefault(row["name"], {})[row["url"]] = row
    for name, row in project["voices"].items():
        versions.setdefault(name, {}).setdefault(row["url"], row)
    project["voice_versions"] = {name: list(rows.values()) for name, rows in versions.items()}
    return project


def batch_source(request):
    source = request.get("source_json")
    return source if source is not None else json.dumps(request["script"], ensure_ascii=False, indent=2)


def remove_batch_source(batch):
    batch["source_deleted"] = True
    request = batch["request"]
    request.pop("source_json", None)
    if batch["status"] in ("done", "cancelled", "error"):
        if "script_line_count" not in batch:
            batch["script_line_count"] = len(request["script"]["lines"])
        request["script"] = {"auditions": [], "lines": []}


def router(generate, profiles):
    routes = APIRouter(prefix="/lab/projects")
    lock = Lock()
    active = {}

    def project_file(project_id):
        file = PROJECTS / project_id.hex / "project.json"
        if not file.is_file():
            raise HTTPException(404, "找不到项目")
        return file

    def batch_file(folder, batch_id):
        file = folder / f"batch-{batch_id.hex}.json"
        if not file.is_file():
            raise HTTPException(404, "找不到配音组")
        return file

    def require_idle(project_id):
        if project_id.hex in active:
            raise HTTPException(409, "此项目正在生成，请等当前批次完成。")

    def archive_title(batch):
        return re.sub(r"[^\w .-]+", "_", batch["title"])[:100].strip(" .") or "配音组"

    def delete_generated(folder, items, removed_batch=None):
        require_idle(UUID(folder.name))
        audio = {item["path"].name for item in items if item["kind"] == "audio"}
        sources = {item["batch_id"] for item in items if item["kind"] == "text"}
        if audio:
            file = folder / "project.json"
            project = read_project(file)
            for name, versions in list(project["voice_versions"].items()):
                remaining = [row for row in versions if Path(row["url"]).name not in audio]
                if not remaining:
                    project["voice_versions"].pop(name)
                    project["voices"].pop(name, None)
                    continue
                project["voice_versions"][name] = remaining
                if project["voices"].get(name) not in remaining:
                    project["voices"][name] = remaining[-1]
            write(file, project)
        for file in [*folder.glob("batch-*.json"), *(folder / ".trash").glob("batch-*.json")]:
            if file == removed_batch:
                continue
            batch = read(file)
            takes = [row for row in batch["takes"] if Path(row["url"]).name not in audio]
            deleted_takes = len(takes) != len(batch["takes"])
            deleted_source = batch["id"] in sources
            if not (deleted_takes or deleted_source):
                continue
            batch["takes"] = takes
            if deleted_takes and batch["status"] == "review":
                batch.update(status="error", current=None, error="试音已删除，请重新生成需要确认的声线。")
            if deleted_source:
                remove_batch_source(batch)
            write(file, batch)
        for filename in audio:
            path = folder / "audio" / filename
            path.unlink(missing_ok=True)
            path.with_suffix(".json").unlink(missing_ok=True)

    def run(project, file, batch, request, control, audition_stage=False):
        settings = request.model_dump(include={"character", "model", "language"})
        try:
            if audition_stage:
                audition_options = {"seed_override": batch["audition_seed"]} if request.reroll_audition else {}
                for audition in request.script.auditions:
                    control.check()
                    batch.update(status="running", current=f"角色试音 · {audition.name}")
                    write(file, batch)
                    row = generate(file.parent, settings, audition.model_dump(), reference=None,
                                   control=control, **audition_options)
                    batch["takes"].append({**row, "kind": "audition"})
                    write(file, batch)
                control.check()
                batch.update(status="review", current="等待确认声线")
                return
            for index, line in enumerate(request.script.lines, start=1):
                control.check()
                batch.update(status="running", current=f"正式台词 {index} / {len(request.script.lines)} · {line.name}")
                write(file, batch)
                row = generate(file.parent, settings, line.model_dump(exclude_none=True),
                               reference=project["voices"][line.name], control=control)
                row["kind"] = "line"
                batch["takes"].append(row)
                write(file, batch)
            control.check()
            batch.update(status="done", current=None)
        except GenerationCancelled:
            batch.update(status="cancelled", current=None)
        except Exception as exc:
            log.exception("项目配音失败")
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            batch.update(status="error", error=f"{batch['current']}：{detail}")
        finally:
            with lock:
                try:
                    if batch.get("source_deleted"):
                        remove_batch_source(batch)
                    write(file, batch)
                finally:
                    active.pop(project["id"], None)

    def queue_batch(project, file, batch, request, background, audition_stage=False):
        control = GenerationControl()
        write(file, batch)
        active[project["id"]] = (batch["id"], control)
        background.add_task(run, project, file, batch, request, control, audition_stage)

    @routes.get("")
    def list_projects():
        with lock:
            projects = [DEFAULT_PROJECT_APPEARANCE | read(path)
                        for path in PROJECTS.glob("*/project.json")]
        return [{key: project[key] for key in ("id", "title", "created", "icon", "color")}
                for project in sorted(projects, key=lambda row: row["created"], reverse=True)]

    @routes.post("", status_code=201)
    def create_project(data: ProjectDetails):
        project = {**data.model_dump(), "id": uuid4().hex, "created": timestamp(),
                   "voices": {}, "voice_versions": {}, "templates": []}
        folder = PROJECTS / project["id"]
        folder.mkdir(parents=True)
        write(folder / "project.json", project)
        return project

    @routes.get("/{project_id}")
    def get_project(project_id: UUID):
        with lock:
            file = project_file(project_id)
            batches = [read(path) for path in file.parent.glob("batch-*.json")]
            project = read_project(file, batches)
            job = active.get(project["id"])
            for batch in batches:
                if job is not None and batch["id"] == job[0] and job[1].cancelled:
                    batch.update(status="stopping", current="正在终止生成")
                elif batch["status"] in ("queued", "running") and (job is None or batch["id"] != job[0]):
                    batch.update(status="error", error="服务重启时生成中断，已完成的音频仍可下载。")
        return {**DEFAULT_PROJECT_APPEARANCE, "templates": [], **project,
                "batches": sorted(batches, key=lambda row: row["created"], reverse=True)}

    @routes.post("/{project_id}/templates", status_code=201)
    def create_template(project_id: UUID, data: RoleTemplate):
        template = {**data.model_dump(), "id": uuid4().hex, "created": timestamp()}
        with lock:
            file = project_file(project_id)
            project = read(file)
            project.setdefault("templates", []).append(template)
            write(file, project)
        return template

    @routes.patch("/{project_id}/voices")
    def select_voice(project_id: UUID, data: VoiceSelection):
        with lock:
            file = project_file(project_id)
            require_idle(project_id)
            project = read_project(file)
            version = next((row for row in project["voice_versions"].get(data.name, [])
                            if row["url"] == data.url), None)
            if version is None or not (file.parent / "audio" / Path(version["url"]).name).is_file():
                raise HTTPException(404, "找不到这个声线版本的音频。")
            project["voices"][data.name] = version
            write(file, project)
        return version

    @routes.patch("/{project_id}")
    def rename_project(project_id: UUID, data: ProjectDetails):
        with lock:
            file = project_file(project_id)
            project = read(file)
            project.update(data.model_dump(exclude_unset=True))
            write(file, project)
        return DEFAULT_PROJECT_APPEARANCE | project

    @routes.delete("/{project_id}")
    def delete_project(project_id: UUID):
        with lock:
            folder = project_file(project_id).parent
            require_idle(project_id)
            shutil.rmtree(folder)
        return {"deleted": True}

    @routes.patch("/{project_id}/batches/{batch_id}")
    def rename_batch(project_id: UUID, batch_id: UUID, data: ProjectName):
        with lock:
            file = batch_file(project_file(project_id).parent, batch_id)
            require_idle(project_id)
            batch = read(file)
            batch["title"] = data.title
            write(file, batch)
        return batch

    @routes.delete("/{project_id}/batches/{batch_id}")
    def delete_batch(project_id: UUID, batch_id: UUID):
        with lock:
            folder = project_file(project_id).parent
            file = batch_file(folder, batch_id)
            batch = read(file)
            audio = {Path(row["url"]).name for row in batch["takes"]}
            delete_generated(folder, [{"kind": "audio", "path": folder / "audio" / name}
                                      for name in audio], removed_batch=file)
            file.unlink()
            metadata = folder / "library.json"
            if metadata.is_file():
                state = read(metadata)
                state["edits"].pop(f"source-{batch['id']}", None)
                for name in audio:
                    state["edits"].pop(f"audio-{name}", None)
                write(metadata, state)
        return {"deleted": True}

    @routes.get("/{project_id}/batches/{batch_id}/download")
    def download_batch(project_id: UUID, batch_id: UUID):
        with lock:
            folder = project_file(project_id).parent
            batch = read(batch_file(folder, batch_id))
            takes = [row for row in batch["takes"] if row["kind"] == "line"]
            if not takes:
                raise HTTPException(409, "此配音组还没有可下载的音频。")
            with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
                archive = Path(temp.name)
            try:
                with ZipFile(archive, "w") as bundle:
                    for index, row in enumerate(takes, start=1):
                        wav = folder / "audio" / Path(row["url"]).name
                        role = re.sub(r"[^\w-]+", "_", row["name"])[:40]
                        bundle.write(wav, f"{index:03d}-{role}.wav")
            except Exception:
                archive.unlink(missing_ok=True)
                raise
        return FileResponse(archive, media_type="application/zip", filename=f"{archive_title(batch)}.zip",
                            background=BackgroundTask(archive.unlink, missing_ok=True))

    @routes.get("/{project_id}/batches/{batch_id}/source")
    def download_source(project_id: UUID, batch_id: UUID):
        with lock:
            batch = read(batch_file(project_file(project_id).parent, batch_id))
            if batch.get("source_deleted"):
                raise HTTPException(404, "原始提示 JSON 已删除。")
        source = batch_source(batch["request"])
        filename = quote(f"{archive_title(batch)}.json")
        return Response(source, media_type="application/json",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"})

    @routes.get("/{project_id}/audio/{filename}")
    def audio(project_id: UUID, filename: str):
        path = project_file(project_id).parent / "audio" / filename
        if Path(filename).name != filename or path.suffix != ".wav" or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type="audio/wav")

    @routes.post("/{project_id}/batches", status_code=202)
    def start_batch(project_id: UUID, data: BatchRequest, background: BackgroundTasks):
        if data.character not in profiles() or data.model not in MODELS:
            raise HTTPException(400, "未知角色模板或试音模型")
        if not data.script.auditions and not data.script.lines:
            raise HTTPException(400, "请至少提供一个角色试音或一条正式台词。")
        if data.reroll_audition and (len(data.script.auditions) != 1 or data.script.lines):
            raise HTTPException(400, "重新试音时只提交一个角色的试音。")
        if data.source_json is not None:
            try:
                source_script = Script.model_validate_json(data.source_json)
            except ValidationError as exc:
                raise HTTPException(400, "无法读取提交的原始 JSON。") from exc
            if source_script != data.script:
                raise HTTPException(400, "原始 JSON 与本次配音内容不一致。")
        with lock:
            file = project_file(project_id)
            project = read(file)
            require_idle(project_id)
            audition_names = [audition.name for audition in data.script.auditions]
            if data.reroll_audition and audition_names[0] not in project["voices"]:
                raise HTTPException(404, "找不到已确认的角色声线。")
            if len(set(audition_names)) != len(audition_names):
                raise HTTPException(400, "每个角色在 auditions 中只能出现一次。")
            available = set(project["voices"]) | set(audition_names)
            missing = sorted({line.name for line in data.script.lines} - available)
            if missing:
                raise HTTPException(400, "以下角色缺少试音样本：" + "、".join(missing))
            batch_id = uuid4().hex
            batch = {"id": batch_id, "title": data.script.title or "对话配音",
                     "created": timestamp(), "status": "queued", "current": "等待生成",
                     "request": data.model_dump(exclude_none=True), "takes": []}
            if data.reroll_audition:
                batch["audition_seed"] = secrets.randbits(32)
            batch_path = file.parent / f"batch-{batch_id}.json"
            queue_batch(project, batch_path, batch, data, background, bool(data.script.auditions))
        return batch

    @routes.post("/{project_id}/batches/{batch_id}/cancel", status_code=202)
    def cancel_batch(project_id: UUID, batch_id: UUID):
        with lock:
            path = batch_file(project_file(project_id).parent, batch_id)
            job = active.get(project_id.hex)
            if job is not None and job[0] == batch_id.hex:
                job[1].stop()
                return {"status": "stopping"}
            status = read(path)["status"]
            if status in ("cancelled", "done", "review", "error"):
                return {"status": status}
            raise HTTPException(409, "这个配音组当前没有运行中的生成任务。")

    @routes.post("/{project_id}/batches/{batch_id}/approve", status_code=202)
    def approve(project_id: UUID, batch_id: UUID, background: BackgroundTasks):
        with lock:
            file = project_file(project_id)
            batch_path = batch_file(file.parent, batch_id)
            project = read_project(file)
            batch = read(batch_path)
            if project["id"] in active or batch["status"] != "review":
                raise HTTPException(409, "此批次目前无法确认声线。")
            request = BatchRequest.model_validate(batch["request"])
            for row in batch["takes"]:
                versions = project["voice_versions"].setdefault(row["name"], [])
                if all(version["url"] != row["url"] for version in versions):
                    versions.append(row)
                project["voices"][row["name"]] = row
            write(file, project)
            if request.script.lines:
                batch.update(status="queued", current="等待生成正式台词")
                queue_batch(project, batch_path, batch, request, background)
            else:
                batch.update(status="done", current=None)
                if batch.get("source_deleted"):
                    remove_batch_source(batch)
                write(batch_path, batch)
        return batch

    routes.include_router(project_library.router(project_file, read_project, read, write, batch_source, lock,
                                                delete_generated))
    return routes
