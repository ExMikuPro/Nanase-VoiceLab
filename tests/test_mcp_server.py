import io
import json
import socket
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp.exceptions import ToolError

from app import mcp_server
from app.config import ROOT
from app.lab_schema import Script

TOOLS = {
    "get_lab_config", "list_projects", "get_project", "generate_take",
    "submit_project_batch", "approve_project_batch", "unload_model",
}
SETTINGS = {"character": "shione", "language": "Chinese", "model": "8bit"}


class VoiceLabMcpTest(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_registration_validation_and_offline_error(self):
        with socket.socket() as unserved:
            unserved.bind(("127.0.0.1", 0))
            address = f"http://127.0.0.1:{unserved.getsockname()[1]}"
            params = StdioServerParameters(
                command=sys.executable, args=["-m", "app.mcp_server"], cwd=ROOT,
                env={"NANASE_VOICELAB_URL": address},
            )
            async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                listing = await session.list_tools()
                self.assertEqual({tool.name for tool in listing.tools}, TOOLS)
                by_name = {tool.name: tool.inputSchema for tool in listing.tools}
                self.assertEqual(by_name["submit_project_batch"]["properties"]["wait"]["default"], True)
                self.assertTrue((await session.call_tool("get_project", {"project_id": "invalid"})).isError)
                invalid = {**SETTINGS, "text": "こんにちは", "instruct": "轻声", "duration_seconds": 301}
                self.assertTrue((await session.call_tool("generate_take", invalid)).isError)
                result = await session.call_tool("get_lab_config")
                self.assertTrue(result.isError)
                self.assertIn("请先在项目目录运行 ./scripts/run.sh", result.content[0].text)

    async def test_tools_use_the_real_http_routes(self):
        from app import studio_projects, web

        sound = io.BytesIO()
        with wave.open(sound, "wb") as wav:
            wav.setparams((1, 2, web.journey.RATE, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x01\x10" * (web.journey.RATE // 10))
        audio = sound.getvalue()
        base_url = "http://127.0.0.1:7860"

        def client():
            return httpx.AsyncClient(transport=httpx.ASGITransport(app=web.app), base_url=base_url)

        with tempfile.TemporaryDirectory() as directory:
            outputs = Path(directory)
            with (
                patch.dict("os.environ", {"VOICELAB_BOUND_UI_PORT": "7860"}),
                patch.object(web, "OUTPUTS", outputs),
                patch.object(studio_projects, "PROJECTS", outputs / "studio-projects"),
                patch.object(mcp_server, "OUTPUTS", outputs),
                patch.object(mcp_server, "api_client", client),
                patch.object(web, "request_speech", return_value=audio),
                patch.object(web, "speech_bytes", return_value=audio),
            ):
                async with client() as api:
                    created = await api.post("/lab/projects", json={"title": "MCP 对话"})
                    self.assertEqual(created.status_code, 201)
                    project_id = UUID(created.json()["id"])
                    schema = (await api.get("/openapi.json")).json()["components"]["schemas"]
                    tools = {tool.name: tool.inputSchema for tool in await mcp_server.mcp.list_tools()}
                    for name, request_type in (("generate_take", "Take"), ("submit_project_batch", "BatchRequest")):
                        tool_language = tools[name]["properties"]["language"]["enum"]
                        self.assertEqual(tool_language, schema[request_type]["properties"]["language"]["enum"])

                config = await mcp_server.get_lab_config()
                self.assertIn(SETTINGS["character"], config["profiles"])
                self.assertIn(config["default"], config["models"])
                self.assertEqual((await mcp_server.list_projects())[0]["id"], project_id.hex)
                take = await mcp_server.generate_take("こんにちは。", "轻声", "shione", "Japanese", "8bit", 0.2)
                self.assertAlmostEqual(take["duration"], 0.2)
                self.assertEqual(take["audio_url"], base_url + take["url"])
                self.assertTrue(Path(take["output_path"]).is_file())
                async with client() as api:
                    downloaded = await api.get(take["audio_url"])
                self.assertEqual(downloaded.content, Path(take["output_path"]).read_bytes())

                script = Script.model_validate({
                    "title": "相遇",
                    "auditions": [{"name": "小夏", "text": "你好。", "instruct": "清亮"}],
                    "lines": [{"name": "小夏", "text": "我们走吧。", "instruct": "轻快", "duration_seconds": 0.2}],
                })
                submitted = await mcp_server.submit_project_batch(project_id, script=script, **SETTINGS)
                self.assertEqual(submitted["status"], "review")
                self.assertEqual(submitted["take_count"], 1)
                self.assertTrue(submitted["takes"][0]["audio_url"].startswith(base_url + "/lab/projects/"))
                self.assertEqual((await mcp_server.get_project(project_id))["voices"], {})
                batch_id = UUID(submitted["id"])
                approved = await mcp_server.approve_project_batch(project_id, batch_id)
                self.assertEqual(approved["id"], batch_id.hex)
                project = await mcp_server.get_project(project_id)
                self.assertEqual(project["batches"][0]["status"], "done")
                self.assertEqual(project["batches"][0]["takes"][-1]["duration"], 0.2)
                self.assertIn("小夏", project["voices"])
                self.assertEqual(len(project["voice_versions"]["小夏"]), 1)
                with self.assertRaisesRegex(ToolError, "HTTP 409"):
                    await mcp_server.approve_project_batch(project_id, batch_id)

                with patch.object(web, "local_request") as upstream:
                    upstream.return_value.json.return_value = {"data": [{"id": "speech-model"}]}
                    self.assertEqual(await mcp_server.unload_model(), {"released": True})
                    upstream.assert_called_with("DELETE", "/v1/models", params={"model_name": "speech-model"})

    async def test_wait_false_and_poll_timeout_return_the_submitted_id(self):
        project_id, batch_id = uuid4(), uuid4().hex
        script = Script.model_validate({"lines": [{"name": "小夏", "text": "你好。", "instruct": "轻声"}]})
        calls = []
        project_path = f"/lab/projects/{project_id.hex}"

        def backend(request):
            calls.append((request.method, request.url.path))
            batch = {"id": batch_id, "title": "对话", "status": "queued", "takes": []}
            if request.method == "POST":
                payload = json.loads(request.content)
                self.assertEqual(payload["script"]["lines"][0], {"name": "小夏", "text": "你好。", "instruct": "轻声"})
                self.assertEqual(payload["character"], SETTINGS["character"])
                self.assertNotIn("wait", payload)
                return httpx.Response(202, json=batch)
            return httpx.Response(200, json={"batches": [{**batch, "status": "running"}]})

        def client():
            return httpx.AsyncClient(transport=httpx.MockTransport(backend), base_url="http://127.0.0.1")

        with patch.object(mcp_server, "api_client", client):
            submitted = await mcp_server.submit_project_batch(project_id, script=script, wait=False, **SETTINGS)
            self.assertEqual(calls, [("POST", f"{project_path}/batches")])
            self.assertEqual(submitted["id"], batch_id)
            with patch.object(mcp_server, "POLL_TIMEOUT_SECONDS", 0.15):
                running = await mcp_server.submit_project_batch(project_id, script=script, **SETTINGS)
            self.assertTrue(running["wait_timed_out"])
            self.assertEqual(running["id"], batch_id)
            self.assertEqual(running["status"], "running")
