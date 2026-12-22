"""The MCP server an AI agent uses for a consultation (docs/AGENT.md).

The rider's rule: no video, frame, image or file path ever leaves through it.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from mcp import Client, StdioServerParameters
from openbikefit.adapters.mcp.server import create_server
from openbikefit.bootstrap import build_consultation, read_literature

WaitJob = Callable[[str], dict[str, Any]]

pytestmark = [pytest.mark.integration, pytest.mark.anyio]

SECRET = "test-secret"  # same as conftest.py
AUTH = {"Authorization": f"Bearer {SECRET}"}
TOOLS = {
    "list_sessions",
    "get_session",
    "list_approaches",
    "get_symptoms",
    "save_symptoms",
    "get_advice",
    "get_bike_history",
    "read_knowledge",
}
VIDEO_HINTS = (".mp4", ".mov", ".avi", ".mkv", ".webm", "videos", "recordings", "tracks")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def session_id(client: TestClient, wait_job: WaitJob, full_video: Path) -> str:
    r = client.post("/analyses", headers=AUTH, json={"video_path": str(full_video)})
    job = wait_job(r.json()["id"])
    assert job["status"] == "done", job
    return str(job["session_id"])


def _data_dir(tmp_path: Path) -> Path:
    return tmp_path / "data"  # where the client fixture's engine keeps its data


async def _call(client: Client, tool: str, args: dict[str, Any] | None = None) -> Any:
    result = await client.call_tool(tool, args or {})
    assert not result.is_error, result.content
    structured: Any = result.structured_content
    if isinstance(structured, dict) and set(structured) == {"result"}:  # pyright: ignore[reportUnknownArgumentType]
        return structured["result"]
    return structured


def _no_video(payload: Any, video: Path) -> None:
    text = json.dumps(payload).lower()
    assert str(video).lower().replace("\\", "\\\\") not in text
    assert video.name.lower() not in text
    for hint in VIDEO_HINTS:
        assert hint not in text, hint


async def test_tools_are_the_consultation_set(tmp_path: Path) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as client:
        tools = {t.name for t in (await client.list_tools()).tools}
    assert tools == TOOLS  # adding a tool means checking it against the video rule


async def test_consultation_on_a_recorded_session(
    tmp_path: Path, session_id: str, full_video: Path
) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as client:
        sessions = await _call(client, "list_sessions")
        assert sessions[0]["session"]["id"] == session_id
        assert sessions[0]["has_symptoms"] is False

        detail = await _call(client, "get_session")  # newest by default
        assert detail["session"]["id"] == session_id
        analysis = detail["captures"][0]["analysis"]
        assert "knee_bdc_flexion" in analysis["metrics"]
        assert "bdc_indices" not in analysis

        approaches = {p["id"] for p in await _call(client, "list_approaches")}
        assert {"comfort", "road-performance", "road-endurance"} <= approaches

        report = {"symptoms": [{"zone": "low_back", "intensity": 4, "triggers": ["long_rides"]}]}
        await _call(client, "save_symptoms", {"report": report})
        saved = await _call(client, "get_symptoms", {"session_id": session_id})
        assert saved["symptoms"][0]["zone"] == "low_back"

        advice = await _call(client, "get_advice", {"profile_id": "comfort"})
        assert advice["profile_id"] == "comfort"
        assert advice["hypotheses"]
        assert sum(step["now"] for step in advice["plan"]) <= 1

        rules = await _call(client, "read_knowledge", {"topic": "rules"})
        assert "low_back" in rules["zones"]

        payloads = [sessions, detail, advice, saved]
    for payload in payloads:
        _no_video(payload, full_video)


async def test_bike_history_gives_the_before_after(
    tmp_path: Path, client: TestClient, wait_job: WaitJob, full_video: Path
) -> None:
    bike = client.post("/bikes", headers=AUTH, json={"name": "Route"}).json()
    ids: list[str] = []
    for saddle in (720, 726):
        body = {"video_path": str(full_video), "bike_id": bike["id"]}
        job = wait_job(client.post("/analyses", headers=AUTH, json=body).json()["id"])
        ids.append(job["session_id"])
        settings = {"settings": {"saddle_height": saddle}}
        assert client.put(f"/sessions/{ids[-1]}/settings", headers=AUTH, json=settings).is_success

    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as mcp:
        history = await _call(mcp, "get_bike_history")  # the bike of the newest analysis
        detail = await _call(mcp, "get_session")
    older, newer = history["analyses"]
    assert older["comparison"] is None
    assert newer["comparison"]["previous"]["id"] == ids[0]
    assert newer["comparison"]["adjustment"] == {"saddle_height": 6.0}
    assert detail["comparison"]["adjustment"] == {"saddle_height": 6.0}
    assert detail["bike"]["name"] == "Route"
    assert "bdc_indices" not in json.dumps(history)
    for payload in (history, detail):
        _no_video(payload, full_video)


async def test_bike_history_needs_a_bike(tmp_path: Path, session_id: str) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as mcp:
        none = await mcp.call_tool("get_bike_history", {})
    assert none.is_error
    assert "bike" in str(none.content[0])


async def test_red_flag_gives_no_position_advice(tmp_path: Path, session_id: str) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as client:
        report = {
            "symptoms": [{"zone": "knee_front", "intensity": 5}],
            "red_flags": ["swelling_or_locking"],
        }
        await _call(client, "save_symptoms", {"report": report, "session_id": session_id})
        advice = await _call(client, "get_advice", {"session_id": session_id})
    assert advice["referral"] is True
    assert advice["plan"] == []


async def test_errors_reach_the_agent_as_text(tmp_path: Path) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as client:
        empty = await client.call_tool("get_session", {})
        unknown = await client.call_tool("get_advice", {"session_id": "nope"})
    assert empty.is_error
    assert unknown.is_error


async def test_knowledge_is_readable(tmp_path: Path) -> None:
    server = create_server(build_consultation(_data_dir(tmp_path)))
    async with Client(server) as client:
        literature = await client.call_tool("read_knowledge", {"topic": "literature"})
        prompts = {p.name for p in (await client.list_prompts()).prompts}
    assert literature.content[0].type == "text"
    assert "Holmes" in read_literature()
    assert prompts == {"fitting_consultation"}


async def test_agent_clients_can_launch_it_over_stdio(tmp_path: Path, session_id: str) -> None:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "openbikefit.mcp", "--data-dir", str(_data_dir(tmp_path))],
    )
    async with Client(params) as client:
        sessions = await _call(client, "list_sessions")
    assert sessions[0]["session"]["id"] == session_id


def test_the_app_tells_how_to_launch_it(client: TestClient, tmp_path: Path) -> None:
    agent = client.get("/agent", headers=AUTH).json()
    assert agent["server"] == "openbikefit"
    assert agent["command"] == sys.executable
    assert agent["args"] == ["-m", "openbikefit.mcp", "--data-dir", str(_data_dir(tmp_path))]
