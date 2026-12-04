"""Expose the running VoiceLab HTTP API over MCP stdio."""

import asyncio
import os
from pathlib import PurePosixPath
from typing import Any
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from .config import API_PORT, OUTPUTS
from .lab_schema import (
    BatchRequest,
    Duration,
    ProjectLanguage,
    Script,
    Take,
    TakeLanguage,
    Text,
)

mcp = FastMCP("Nanase VoiceLab", log_level="WARNING")
POLL_INTERVAL_SECONDS = 1.0
POLL_TIMEOUT_SECONDS = 300
BATCH_RESULTS = frozenset({"review", "done", "error", "cancelled"})
REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=3.0)
TAKE_TIMEOUT = httpx.Timeout(600.0, connect=3.0)


def api_client() -> httpx.AsyncClient:
    address = os.getenv("NANASE_VOICELAB_URL", f"http://127.0.0.1:{API_PORT}").strip()
    try:
        url = httpx.URL(address)
    except httpx.InvalidURL as exc:
        raise ToolError("请将 NANASE_VOICELAB_URL 设为 VoiceLab 的 HTTP 服务地址。") from exc
    if url.scheme not in {"http", "https"} or not url.host:
        raise ToolError("请将 NANASE_VOICELAB_URL 设为 VoiceLab 的 HTTP 服务地址。")
    return httpx.AsyncClient(base_url=url, timeout=REQUEST_TIMEOUT, trust_env=False)


async def request(
    client: httpx.AsyncClient,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    timeout: httpx.Timeout = REQUEST_TIMEOUT,
) -> Any:
    try:
        response = await client.request(method, path, json=payload, timeout=timeout)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise ToolError(
            f"无法连接 VoiceLab（{client.base_url}）。请先在项目目录运行 ./scripts/run.sh，"
            "或检查 NANASE_VOICELAB_URL。"
        ) from exc
    except httpx.TimeoutException as exc:
        raise ToolError("等待 VoiceLab 响应超时。请在工作站查看任务或试音记录。") from exc
    except httpx.RequestError as exc:
        raise ToolError(f"VoiceLab 请求失败（{method} {path}）。请检查本地服务连接。") from exc

    try:
        data = response.json()
    except ValueError as exc:
        raise ToolError(f"VoiceLab 返回了无法读取的响应（HTTP {response.status_code}）。") from exc
    if not response.is_success:
        detail = data.get("detail", data) if isinstance(data, dict) else data
        if isinstance(detail, list):
            detail = "；".join(
                f"{'.'.join(map(str, item['loc']))} · {item['msg']}"
                if isinstance(item, dict) and {"loc", "msg"} <= item.keys() else str(item)
                for item in detail
            )
        raise ToolError(f"VoiceLab 请求失败（HTTP {response.status_code}）· {detail}")
    return data


def with_audio_url(client: httpx.AsyncClient, take: dict[str, Any]) -> dict[str, Any]:
    return {**take, "audio_url": str(client.base_url.join(take["url"].lstrip("/")))}


def batch_summary(client: httpx.AsyncClient, project_id: UUID, batch: dict[str, Any]) -> dict[str, Any]:
    takes = [with_audio_url(client, take) for take in batch["takes"]]
    return {
        "project_id": project_id.hex,
        "id": batch["id"],
        "title": batch["title"],
        "status": batch["status"],
        "current": batch.get("current"),
        "error": batch.get("error"),
        "take_count": len(takes),
        "takes": takes,
    }


@mcp.tool()
async def get_lab_config() -> dict[str, Any]:
    """读取可用模型 ID、自由试音语言和角色模板 profiles。先用此工具查询 character 和 model。"""
    async with api_client() as client:
        return await request(client, "GET", "/lab/config")


@mcp.tool()
async def list_projects() -> list[dict[str, Any]]:
    """列出配音项目及其 ID、名称和创建时间。"""
    async with api_client() as client:
        return await request(client, "GET", "/lab/projects")


@mcp.tool()
async def get_project(project_id: UUID) -> dict[str, Any]:
    """按项目 UUID 读取详情，包括已确认声线、声线版本、角色模板和配音组状态。"""
    async with api_client() as client:
        return await request(client, "GET", f"/lab/projects/{project_id.hex}")


@mcp.tool()
async def generate_take(
    text: Text,
    instruct: Text,
    character: Text,
    language: TakeLanguage,
    model: Text,
    duration_seconds: Duration | None = None,
) -> dict[str, Any]:
    """生成一条自由试音 WAV，返回 audio_url、本地 output_path 和实际时长 duration（秒）。

    text 是台词，instruct 是声音指导。character 和 model 使用 get_lab_config 返回的 ID。
    language 支持 Japanese、Chinese、English。duration_seconds 可选，范围 0.1–300 秒。
    """
    take = Take(text=text, instruct=instruct, character=character, language=language,
                model=model, duration_seconds=duration_seconds)
    async with api_client() as client:
        saved = await request(client, "POST", "/lab/takes", take.model_dump(exclude_none=True), TAKE_TIMEOUT)
        name = PurePosixPath(saved["url"]).name
        return {**with_audio_url(client, saved), "output_path": str(OUTPUTS / saved["character"] / name)}


@mcp.tool()
async def submit_project_batch(
    project_id: UUID,
    character: Text,
    language: ProjectLanguage,
    model: Text,
    script: Script,
    wait: bool = True,
) -> dict[str, Any]:
    """提交项目配音。script 可含 title，auditions 和 lines 至少一个有内容。

    project_id 来自 list_projects，character 和 model 使用 get_lab_config 返回的 ID。
    项目语言为 Chinese 或 English。wait 默认等待待确认、完成、失败或取消，最多等 300 秒。
    review 时可从 takes 试听 WAV，确认后调用 approve_project_batch。wait=False 立即返回组 ID。
    """
    if not script.auditions and not script.lines:
        raise ToolError("请至少提供一个角色试音或一条正式台词。")
    batch_request = BatchRequest(character=character, language=language, model=model, script=script)
    project_path = f"/lab/projects/{project_id.hex}"
    async with api_client() as client:
        batch = await request(client, "POST", f"{project_path}/batches",
                              batch_request.model_dump(exclude_none=True))
        if not wait or batch["status"] in BATCH_RESULTS:
            return batch_summary(client, project_id, batch)
        batch_id = batch["id"]
        try:
            async with asyncio.timeout(POLL_TIMEOUT_SECONDS):
                while batch["status"] not in BATCH_RESULTS:
                    project = await request(client, "GET", project_path)
                    current = next((item for item in project["batches"] if item["id"] == batch_id), None)
                    if current is None:
                        raise ToolError("项目中找不到这组配音。")
                    batch = current
                    if batch["status"] not in BATCH_RESULTS:
                        await asyncio.sleep(POLL_INTERVAL_SECONDS)
        except TimeoutError:
            return {**batch_summary(client, project_id, batch), "wait_timed_out": True,
                    "message": "已停止等待。任务仍由工作站处理，可调用 get_project 查看后续状态。"}
        except ToolError as exc:
            raise ToolError(f"配音组 {batch_id} 已提交，查询状态时出错。{exc}") from exc
        return batch_summary(client, project_id, batch)


@mcp.tool()
async def approve_project_batch(project_id: UUID, batch_id: UUID) -> dict[str, Any]:
    """确认已试听的 review 配音组并继续生成台词。通过 get_project 查看进度和生成的 WAV。"""
    async with api_client() as client:
        batch = await request(
            client, "POST", f"/lab/projects/{project_id.hex}/batches/{batch_id.hex}/approve"
        )
        return batch_summary(client, project_id, batch)


@mcp.tool()
async def unload_model() -> dict[str, Any]:
    """让工作的 VoiceLab 服务释放已加载的语音模型内存。"""
    async with api_client() as client:
        return await request(client, "POST", "/lab/unload")


if __name__ == "__main__":
    mcp.run(transport="stdio")
