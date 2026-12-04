"""File organization for project assets and free audition recordings."""

import mimetypes
import shutil
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

AUDIO = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif"}
TEXT = {".json", ".txt", ".md", ".csv", ".srt", ".vtt"}
SAFE_HEADERS = {"X-Content-Type-Options": "nosniff"}


class FolderName(BaseModel):
    name: str


class FileAction(BaseModel):
    ids: list[str] = Field(min_length=1)
    operation: Literal["move", "rename", "delete"]
    folder: str | None = None
    name: str | None = None


def checked_name(name):
    value = (name or "").strip()
    if (not value or len(value) > 160 or value in {".", ".."} or
            any(char in "/\\" or ord(char) < 32 or ord(char) == 127 for char in value)):
        raise HTTPException(400, "请使用 1 到 160 个字符的名称，名称中不能包含路径分隔符或控制字符。")
    return value


def kind_for(name):
    suffix = Path(name).suffix.lower()
    if suffix in AUDIO:
        return "audio"
    if suffix in IMAGES:
        return "image"
    if suffix in TEXT:
        return "text"
    return "file"


def library_state(folder, read):
    file = folder / "library.json"
    return read(file) if file.is_file() else {"folders": {}, "uploads": {}, "edits": {}}


def router(project_file, read_project, read, write, batch_source, lock, delete_generated):
    def locate(request):
        try:
            identifier = UUID(request.path_params["project_id"])
        except ValueError as exc:
            raise HTTPException(422, "无效的项目编号。") from exc
        return project_file(identifier).parent

    def generated_items(folder):
        items = {}
        batch_rows = [read(path) for path in folder.glob("batch-*.json")]
        project = read_project(folder / "project.json", batch_rows)

        def add_audio(row, name, detail, created):
            path = folder / "audio" / Path(row["url"]).name
            if not path.is_file():
                return
            key = f"audio-{path.name}"
            items.setdefault(key, {"id": key, "name": name, "detail": detail, "origin": "generated",
                                   "kind": "audio", "created": row.get("created", created),
                                   "size": path.stat().st_size, "path": path})

        for voice_name, versions in project["voice_versions"].items():
            for number, row in enumerate(versions, start=1):
                add_audio(row, f"{voice_name} - V{number}.wav", "角色声线", project["created"])
        for batch in batch_rows:
            title = batch["title"]
            if not batch.get("source_deleted"):
                source = batch_source(batch["request"])
                key = f"source-{batch['id']}"
                items[key] = {"id": key, "name": f"{title}.json", "detail": "原始提示", "origin": "generated",
                              "kind": "text", "created": batch["created"], "size": len(source.encode()),
                              "text": source, "batch_id": batch["id"]}
            for index, row in enumerate(batch["takes"], start=1):
                label = "试音" if row["kind"] == "audition" else "台词"
                add_audio(row, f"{row['name']} - {label} {index}.wav", title, batch["created"])
        return items

    return file_routes("/{project_id}/files", locate, generated_items, read, write, lock, delete_generated)


def file_routes(prefix, locate, generated_items, read, write, lock, delete_generated, allow_upload=True):
    routes = APIRouter(prefix=prefix)

    def read_items(folder, state):
        items = generated_items(folder)
        for key, saved in state["uploads"].items():
            path = folder / "uploads" / key
            items[key] = {**saved, "id": key, "path": path, "origin": "upload"}
        for key, item in items.items():
            item.update(folder=None, trashed=False)
            item.update(state["edits"].get(key, {}))
        return items

    def save_state(folder, state):
        folder.mkdir(parents=True, exist_ok=True)
        write(folder / "library.json", state)

    @routes.get("")
    def list_files(request: Request):
        with lock:
            folder = locate(request)
            state = library_state(folder, read)
            items = read_items(folder, state)
        files = [{key: value for key, value in item.items() if key not in {"path", "text", "batch_id", "trashed"}}
                 for item in items.values() if not item["trashed"]]
        return {"folders": state["folders"], "files": files}

    @routes.post("/folders", status_code=201)
    def create_folder(request: Request, data: FolderName):
        name = checked_name(data.name)
        with lock:
            project = locate(request)
            state = library_state(project, read)
            if any(old.casefold() == name.casefold() for old in state["folders"].values()):
                raise HTTPException(409, "已有同名文件夹。")
            identifier = uuid4().hex
            state["folders"][identifier] = name
            save_state(project, state)
        return {"id": identifier, "name": name}

    def upload(request: Request, file: UploadFile = File(...), folder: str | None = None):
        name = checked_name((file.filename or "").replace("\\", "/").rsplit("/", 1)[-1])
        identifier = f"upload-{uuid4().hex}"
        with lock:
            project = locate(request)
            state = library_state(project, read)
            if folder is not None and folder not in state["folders"]:
                raise HTTPException(404, "找不到目标文件夹。")
            uploads = project / "uploads"
            uploads.mkdir(exist_ok=True)
            path = uploads / identifier
            try:
                with path.open("xb") as destination:
                    shutil.copyfileobj(file.file, destination)
                state["uploads"][identifier] = {
                    "name": name, "kind": kind_for(name), "extension": Path(name).suffix.lower(),
                    "detail": "上传文件", "created": datetime.now().astimezone().isoformat(),
                    "size": path.stat().st_size,
                }
                state["edits"][identifier] = {"folder": folder}
                save_state(project, state)
            except Exception:
                path.unlink(missing_ok=True)
                raise
        return {"id": identifier}

    if allow_upload:
        routes.add_api_route("/upload", upload, methods=["POST"], status_code=201)

    @routes.patch("")
    def change_files(request: Request, data: FileAction):
        keys = list(dict.fromkeys(data.ids))
        name = checked_name(data.name) if data.operation == "rename" else None
        with lock:
            project = locate(request)
            state = library_state(project, read)
            items = read_items(project, state)
            if any(key not in items or items[key]["trashed"] for key in keys):
                raise HTTPException(404, "部分文件已不在此列表中，请刷新后重试。")
            if data.operation == "move" and data.folder is not None and data.folder not in state["folders"]:
                raise HTTPException(404, "找不到目标文件夹。")
            if data.operation == "delete":
                selected = [items[key] for key in keys]
                generated = [item for item in selected if item["origin"] == "generated"]
                if generated:
                    delete_generated(project, generated)
                for key in keys:
                    if key in state["uploads"]:
                        items[key]["path"].unlink(missing_ok=True)
                        del state["uploads"][key]
                    state["edits"].pop(key, None)
                save_state(project, state)
                return {"updated": len(keys)}
            for index, key in enumerate(keys, start=1):
                edit = state["edits"].setdefault(key, {})
                if data.operation == "move":
                    edit["folder"] = data.folder
                else:
                    suffix = Path(items[key]["name"]).suffix
                    base = f"{name}-{index:02d}" if len(keys) > 1 else name
                    renamed = base if not suffix or base.lower().endswith(suffix.lower()) else base + suffix
                    edit["name"] = checked_name(renamed)
            save_state(project, state)
        return {"updated": len(keys)}

    @routes.get("/{key}/content")
    def content(request: Request, key: str, preview: bool = False):
        with lock:
            project = locate(request)
            item = read_items(project, library_state(project, read)).get(key)
            if item is None or item["trashed"]:
                raise HTTPException(404, "找不到文件。")
            if "path" in item and not item["path"].is_file():
                raise HTTPException(404, "找不到文件内容。")
        if preview and item["kind"] == "file":
            raise HTTPException(415, "此文件类型请下载后查看。")
        suffix = item.get("extension", Path(item["name"]).suffix.lower())
        media_type = {"text": "text/plain", "audio": mimetypes.guess_type("file" + suffix)[0],
                      "image": mimetypes.guess_type("file" + suffix)[0]}.get(item["kind"])
        if "text" in item:
            headers = SAFE_HEADERS.copy()
            if not preview:
                headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(item['name'], safe='')}"
            return Response(item["text"], media_type="text/plain" if preview else "application/json", headers=headers)
        if preview and item["kind"] in {"audio", "image"} and not media_type:
            raise HTTPException(415, "此文件类型请下载后查看。")
        return FileResponse(item["path"], media_type=media_type if preview else "application/octet-stream",
                            filename=None if preview else item["name"], headers=SAFE_HEADERS)

    return routes
