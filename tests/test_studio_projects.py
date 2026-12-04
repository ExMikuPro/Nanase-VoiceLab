import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import studio_projects


class StudioProjectsTest(unittest.TestCase):
    def test_templates_are_saved_only_to_the_target_project(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(None, dict))
            with TestClient(app) as client:
                first = client.post("/lab/projects", json={"title": "原项目"}).json()
                second = client.post("/lab/projects", json={"title": "其他项目"}).json()
                path = f"/lab/projects/{first['id']}"
                file = Path(directory) / first["id"] / "project.json"
                del first["templates"]
                studio_projects.write(file, first)
                self.assertEqual(client.get(path).json()["templates"], [])

                fields = {
                    "name": "小夏", "language": "Chinese", "description": "清亮",
                    "emotions": ["温柔"], "pace": "放慢语速", "textures": ["带点笑意"],
                    "test_line": "我们走吧。",
                }
                response = client.post(path + "/templates", json=fields)
                self.assertEqual(response.status_code, 201)
                template = response.json()
                self.assertTrue(fields.items() <= template.items())
                client.patch(path, json={"title": "已改名"})
                self.assertEqual(client.get(path).json()["templates"], [template])
                self.assertEqual(client.get(f"/lab/projects/{second['id']}").json()["templates"], [])
                self.assertEqual(client.post(path + "/templates", json={
                    **fields, "description": " ",
                }).status_code, 422)

    def test_global_voice_profile_is_discoverable_alongside_legacy_profiles(self):
        from app import config, web

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            legacy = root / "characters" / "legacy"
            legacy.mkdir(parents=True)
            old_profile = {"name": "旧角色", "language": "Japanese", "description": "原音色"}
            studio_projects.write(legacy / "voice_profile.json", old_profile)
            with (
                patch.object(config, "ROOT", root), patch.object(web, "ROOT", root),
                patch.dict("os.environ", {"VOICELAB_BOUND_UI_PORT": "3001"}),
                TestClient(web.app, base_url="http://127.0.0.1") as client,
            ):
                fields = {
                    "name": "../新角色", "language": "Japanese", "description": "清亮",
                    "textures": ["贴近耳语"], "test_line": "おはよう。",
                }
                response = client.post("/lab/profiles", json=fields)
                self.assertEqual(response.status_code, 201)
                new = response.json()
                self.assertRegex(new["id"], r"^custom-[a-f0-9]{32}$")
                self.assertEqual(new["profile"]["name"], fields["name"])
                self.assertEqual(new["profile"]["textures"], fields["textures"])
                profiles = client.get("/lab/config").json()["profiles"]
                self.assertEqual(profiles, {"legacy": old_profile, new["id"]: new["profile"]})
                self.assertEqual(studio_projects.read(legacy / "voice_profile.json"), old_profile)
                self.assertEqual(studio_projects.read(
                    root / "characters" / new["id"] / "voice_profile.json"
                ), new["profile"])
                self.assertEqual(client.post("/lab/profiles", json={
                    **fields, "model": "unknown",
                }).status_code, 400)

    def test_project_appearance_persists_and_old_projects_get_defaults(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(None, dict))
            with TestClient(app) as client:
                appearance = {"icon": "headphones", "color": "#6b5876"}
                response = client.post("/lab/projects", json={"title": "试音", **appearance})
                self.assertEqual(response.status_code, 201)
                project_id = response.json()["id"]
                project_url = "/lab/projects/" + project_id
                file = Path(directory) / project_id / "project.json"
                self.assertTrue(appearance.items() <= studio_projects.read(file).items())
                self.assertTrue(appearance.items() <= client.get("/lab/projects").json()[0].items())

                renamed = client.patch(project_url, json={"title": "改名"}).json()
                self.assertTrue(appearance.items() <= renamed.items())
                edited = client.patch(project_url, json={
                    "title": "改外观", "icon": "mic", "color": "#3b5d70",
                }).json()
                self.assertEqual((edited["icon"], edited["color"]), ("mic", "#3b5d70"))
                for invalid in ({"icon": "unknown"}, {"color": "red"}):
                    self.assertEqual(client.patch(project_url, json={
                        "title": "无效修改", **invalid,
                    }).status_code, 422)
                self.assertEqual(client.get(project_url).json()["title"], "改外观")

                legacy = studio_projects.read(file)
                del legacy["icon"], legacy["color"]
                studio_projects.write(file, legacy)
                for payload in (client.get("/lab/projects").json()[0], client.get(project_url).json()):
                    self.assertEqual((payload["icon"], payload["color"]), ("folder", "#275a4c"))
                self.assertNotIn("icon", studio_projects.read(file))

    def test_auditions_require_approval_and_stay_in_the_project(self):
        calls = []

        def generate(folder, settings, line, reference, control=None):
            calls.append((line["name"], line["instruct"], reference))
            return {**line, "url": f"/lab/projects/{folder.name}/audio/{len(calls)}.wav"}

        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(generate, lambda: {"shione": {}}))
            with TestClient(app) as client:
                first = client.post("/lab/projects", json={"title": "对话一"}).json()
                second = client.post("/lab/projects", json={"title": "对话二"}).json()
                project_url = "/lab/projects/" + first["id"]
                settings = {"character": "shione", "model": "8bit", "language": "Chinese"}
                auditions = [{"name": name, "text": "你好。", "instruct": "日常声线"}
                             for name in ("小夏", "小柚")]
                lines = [{"name": "小柚", "text": "快过来。", "instruct": "惊喜"},
                         {"name": "小夏", "text": "我来了。", "instruct": "轻声",
                          "duration_seconds": 2.5}]
                response = client.post(project_url + "/batches", json={
                    **settings, "script": {"auditions": auditions, "lines": lines},
                })
                self.assertEqual(response.status_code, 202)
                project = client.get(project_url).json()
                self.assertEqual(project["voices"], {})
                batch = project["batches"][0]
                self.assertEqual(batch["status"], "review")
                self.assertEqual([call[0] for call in calls], ["小夏", "小柚"])

                approve = project_url + f"/batches/{batch['id']}/approve"
                self.assertEqual(client.post(approve).status_code, 202)
                self.assertEqual(client.post(approve).status_code, 409)
                project = client.get(project_url).json()
                self.assertEqual(project["batches"][0]["status"], "done")
                self.assertEqual(calls[2], ("小柚", "惊喜", project["voices"]["小柚"]))
                self.assertEqual(calls[3], ("小夏", "轻声", project["voices"]["小夏"]))

                follow_up = {**settings, "script": {"lines": lines[:1]}}
                other_url = "/lab/projects/" + second["id"]
                self.assertEqual(client.post(other_url + "/batches", json=follow_up).status_code, 400)
                self.assertEqual(client.post(project_url + "/batches", json=follow_up).status_code, 202)
                self.assertEqual(calls[4], calls[2])

    def test_project_file_operations_remove_deleted_sources_and_voice_references(self):
        def generate(folder, settings, line, reference, control=None):
            audio = folder / "audio"
            audio.mkdir(exist_ok=True)
            name = "line.wav" if reference else "audition.wav"
            (audio / name).write_bytes(name.encode())
            return {**line, "url": f"/lab/projects/{folder.name}/audio/{name}"}

        script = {
            "title": "原始提示",
            "auditions": [{"name": "小夏", "text": "你好。", "instruct": "温柔"}],
            "lines": [{"name": "小夏", "text": "出发吧。", "instruct": "期待"}],
        }
        source = json.dumps(script, ensure_ascii=False, indent=4) + "\n"
        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(generate, lambda: {"shione": {}}))
            with TestClient(app) as client:
                project = client.post("/lab/projects", json={"title": "对话"}).json()
                project_url = "/lab/projects/" + project["id"]
                batch_request = {"character": "shione", "model": "8bit", "language": "Chinese",
                                 "script": script, "source_json": source}
                rejected = client.post(project_url + "/batches", json={
                    **batch_request, "source_json": source.replace("温柔", "平静"),
                })
                self.assertEqual(rejected.status_code, 400)
                created = client.post(project_url + "/batches", json=batch_request)
                self.assertEqual(created.status_code, 202)
                batch_url = project_url + "/batches/" + created.json()["id"]
                self.assertEqual(client.get(batch_url + "/download").status_code, 409)
                self.assertEqual(client.post(batch_url + "/approve").status_code, 202)
                self.assertEqual(client.patch(project_url, json={"title": "新项目"}).json()["title"], "新项目")
                self.assertEqual(client.patch(batch_url, json={"title": "新组名"}).json()["title"], "新组名")
                self.assertEqual(client.get(batch_url + "/source").content, source.encode())
                library = client.get(project_url + "/files").json()["files"]
                source_entry = next(file for file in library if file["kind"] == "text")
                self.assertEqual(client.get(
                    project_url + f"/files/{source_entry['id']}/content"
                ).content, source.encode())
                self.assertEqual(sum(file["kind"] == "audio" for file in library), 2)
                archive = client.get(batch_url + "/download")
                self.assertEqual(archive.status_code, 200)
                with ZipFile(io.BytesIO(archive.content)) as bundle:
                    self.assertEqual(bundle.namelist(), ["001-小夏.wav"])
                    self.assertEqual(bundle.read("001-小夏.wav"), b"line.wav")
                voice = client.get(project_url).json()["voices"]["小夏"]["url"]
                removed = client.patch(project_url + "/files", json={
                    "operation": "delete", "ids": [source_entry["id"]],
                })
                self.assertEqual(removed.status_code, 200)
                self.assertEqual(client.get(batch_url + "/source").status_code, 404)
                self.assertEqual(client.get(voice).content, b"audition.wav")
                batch_state = client.get(project_url).json()["batches"][0]
                self.assertTrue(batch_state["source_deleted"])
                self.assertNotIn("source_json", batch_state["request"])
                self.assertEqual(batch_state["request"]["script"]["lines"], [])
                self.assertEqual(batch_state["script_line_count"], 1)
                self.assertEqual(client.delete(batch_url).status_code, 200)
                saved = client.get(project_url).json()
                self.assertEqual(saved["batches"], [])
                self.assertEqual(saved["voices"], {})
                self.assertEqual(saved["voice_versions"], {})
                self.assertEqual(client.get(voice).status_code, 404)
                self.assertEqual(list((Path(directory) / project["id"] / "audio").iterdir()), [])
                self.assertEqual(client.get(batch_url + "/source").status_code, 404)
                self.assertEqual(client.delete(project_url).status_code, 200)
                self.assertEqual(client.get(project_url).status_code, 404)
                self.assertEqual(client.get("/lab/projects").json(), [])
                self.assertFalse((Path(directory) / project["id"]).exists())
                self.assertFalse((Path(directory) / ".trash").exists())

    def test_reroll_adds_a_version_only_after_approval_and_can_restore_old_voice(self):
        seeds = []

        def generate(folder, settings, line, reference, seed_override=None, control=None):
            seeds.append(seed_override)
            audio = folder / "audio"
            audio.mkdir(exist_ok=True)
            filename = f"{len(seeds)}.wav"
            (audio / filename).write_bytes(b"voice")
            return {**line, "url": f"/lab/projects/{folder.name}/audio/{filename}"}

        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ), patch.object(studio_projects.secrets, "randbits", return_value=123):
            app = FastAPI()
            app.include_router(studio_projects.router(generate, lambda: {"shione": {}}))
            with TestClient(app) as client:
                project = client.post("/lab/projects", json={"title": "角色版本"}).json()
                path = "/lab/projects/" + project["id"]
                line = {"name": "小夏", "text": "你好。", "instruct": "轻声问候"}
                request = {"character": "shione", "model": "8bit", "language": "Chinese",
                           "script": {"auditions": [line]}}
                original = client.post(path + "/batches", json=request).json()
                self.assertEqual(client.post(path + f"/batches/{original['id']}/approve").status_code, 202)
                first = client.get(path).json()["voices"]["小夏"]
                regenerated = client.post(path + "/batches", json={**request, "reroll_audition": True}).json()
                review = client.get(path).json()
                self.assertEqual(review["voices"]["小夏"], first)
                self.assertEqual(review["voice_versions"]["小夏"], [first])
                self.assertEqual(seeds, [None, 123])
                self.assertEqual(client.post(path + f"/batches/{regenerated['id']}/approve").status_code, 202)
                confirmed = client.get(path).json()
                newer = confirmed["voices"]["小夏"]
                self.assertEqual(confirmed["voice_versions"]["小夏"], [first, newer])
                self.assertEqual(client.patch(path + "/voices", json={
                    "name": "小夏", "url": first["url"],
                }).status_code, 200)
                restored = client.get(path).json()
                self.assertEqual(restored["voices"]["小夏"], first)
                self.assertEqual(restored["voice_versions"]["小夏"], [first, newer])
                self.assertEqual(client.patch(path + "/voices", json={
                    "name": "其他角色", "url": newer["url"],
                }).status_code, 404)

    def test_project_library_bulk_actions_keep_file_contents_and_project_scope(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(None, dict))
            with TestClient(app) as client:
                first = client.post("/lab/projects", json={"title": "项目一"}).json()["id"]
                second = client.post("/lab/projects", json={"title": "项目二"}).json()["id"]
                files = f"/lab/projects/{first}/files"
                other = f"/lab/projects/{second}/files"
                uploads = []
                for name, content in [("剧本.json", b'{ "title": "one" }\n'), ("备忘.txt", b"notes\n")]:
                    response = client.post(files + "/upload", files={"file": (name, content)})
                    self.assertEqual(response.status_code, 201)
                    uploads.append(response.json()["id"])
                folder = client.post(files + "/folders", json={"name": "已整理"}).json()["id"]
                self.assertEqual(client.patch(other, json={"operation": "delete", "ids": uploads}).status_code, 404)
                invalid = client.patch(files, json={"operation": "move", "ids": [*uploads, "missing"], "folder": folder})
                self.assertEqual(invalid.status_code, 404)
                self.assertTrue(all(f["folder"] is None for f in client.get(files).json()["files"]))
                self.assertEqual(client.patch(files, json={
                    "operation": "move", "ids": uploads, "folder": folder,
                }).status_code, 200)
                self.assertEqual(client.patch(files, json={
                    "operation": "rename", "ids": uploads, "name": "分镜",
                }).status_code, 200)
                rows = client.get(files).json()["files"]
                self.assertEqual([(row["name"], row["folder"]) for row in rows],
                                 [("分镜-01.json", folder), ("分镜-02.txt", folder)])
                document = client.get(f"{files}/{uploads[0]}/content?preview=true")
                self.assertEqual(document.headers["content-type"], "text/plain; charset=utf-8")
                self.assertEqual(document.content, b'{ "title": "one" }\n')
                self.assertEqual(client.patch(files, json={"operation": "delete", "ids": uploads}).status_code, 200)
                self.assertEqual(client.get(files).json()["files"], [])
                self.assertEqual(list((Path(directory) / first / "uploads").iterdir()), [])
                self.assertEqual(client.get(f"{files}/{uploads[0]}/content").status_code, 404)
                self.assertEqual(client.get(f"{other}/{uploads[0]}/content").status_code, 404)

    def test_cancel_interrupts_current_take_and_keeps_completed_takes(self):
        second_started = Event()
        interrupt = Event()
        calls = []

        def generate(folder, settings, line, reference, control):
            calls.append(line["name"])
            if len(calls) == 2:
                with control.interrupt_with(interrupt.set):
                    second_started.set()
                    self.assertTrue(interrupt.wait(3))
                    control.check()
            return {**line, "url": f"/lab/projects/{folder.name}/audio/{len(calls)}.wav"}

        with tempfile.TemporaryDirectory() as directory, patch.object(
            studio_projects, "PROJECTS", Path(directory)
        ):
            app = FastAPI()
            app.include_router(studio_projects.router(generate, lambda: {"shione": {}}))
            with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as thread:
                project = client.post("/lab/projects", json={"title": "终止测试"}).json()["id"]
                project_url = "/lab/projects/" + project
                request = {
                    "character": "shione", "model": "8bit", "language": "Chinese",
                    "script": {"auditions": [
                        {"name": name, "text": "你好。", "instruct": "自然"}
                        for name in ("小夏", "小柚", "旁白")
                    ]},
                }
                pending = thread.submit(client.post, project_url + "/batches", json=request)
                self.assertTrue(second_started.wait(3))
                batch = client.get(project_url).json()["batches"][0]
                self.assertEqual(batch["status"], "running")
                result = client.post(project_url + f"/batches/{batch['id']}/cancel")
                self.assertEqual(result.status_code, 202)
                self.assertEqual(pending.result(timeout=3).status_code, 202)
                stopped = client.get(project_url).json()["batches"][0]
                self.assertEqual(stopped["status"], "cancelled")
                self.assertEqual([take["name"] for take in stopped["takes"]], ["小夏"])
                self.assertEqual(calls, ["小夏", "小柚"])
                retry = client.post(project_url + f"/batches/{batch['id']}/cancel")
                self.assertEqual(retry.json()["status"], "cancelled")

    def test_free_audition_library_organizes_and_permanently_removes_takes(self):
        from app import web

        with tempfile.TemporaryDirectory() as directory, patch.object(web, "OUTPUTS", Path(directory)):
            root = Path(directory) / "shione"
            root.mkdir()
            for index in range(1, 3):
                wav = root / f"take-{index}.wav"
                wav.write_bytes(b"voice")
                wav.with_suffix(".json").write_text(json.dumps({
                    "character": "shione", "text": f"试音 {index}", "created": f"2026-12-04T0{index}:00:00+09:00",
                    "url": f"/takes/shione/{wav.name}",
                }))
            with patch.dict("os.environ", {"VOICELAB_BOUND_UI_PORT": "3001"}), TestClient(
                web.app, base_url="http://127.0.0.1"
            ) as client:
                path = "/lab/take-files"
                rows = client.get(path).json()["files"]
                ids = [row["id"] for row in rows]
                folder = client.post(path + "/folders", json={"name": "选中片段"}).json()["id"]
                self.assertEqual(client.patch(path, json={
                    "operation": "move", "folder": folder, "ids": ids,
                }).status_code, 200)
                self.assertEqual(client.patch(path, json={
                    "operation": "rename", "name": "对白", "ids": ids,
                }).status_code, 200)
                history = client.get("/lab/history").json()
                self.assertEqual([row["folder"] for row in history], ["选中片段"] * 2)
                self.assertEqual([row["display_name"] for row in history], ["对白-01.wav", "对白-02.wav"])
                self.assertEqual(client.patch(path, json={
                    "operation": "delete", "ids": ids,
                }).status_code, 200)
                self.assertEqual(client.get("/lab/history").json(), [])
                self.assertEqual(client.get(path).json()["files"], [])
                self.assertEqual(list(root.iterdir()), [])
