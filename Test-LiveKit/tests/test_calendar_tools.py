from __future__ import annotations

import asyncio

import pytest
from livekit.agents import ToolError

from approvals import ApprovalManager
from calendar_tools import CalendarTools


def test_calendar_server_switch_controls_agent_tools():
    from agent import TerminalAssistant

    calendar = CalendarTools(None)
    enabled = TerminalAssistant(instructions="test", calendar_tools=calendar)
    disabled = TerminalAssistant(instructions="test", calendar_tools=calendar, disabled_tools={"calendar_mcp"})
    assert "list_calendar_events" in {tool.id for tool in enabled.tools}
    assert "list_calendar_events" not in {tool.id for tool in disabled.tools}


def test_no_approval_ui_means_no_calendar_access(monkeypatch):
    monkeypatch.setattr("calendar_tools._run_client", lambda _: pytest.fail("must not execute"))
    with pytest.raises(ToolError):
        asyncio.run(CalendarTools(None).list_calendar_events("2026-01-01T00:00:00+09:00", "2026-01-02T00:00:00+09:00"))


def test_denied_approval_never_calls_mcp(monkeypatch):
    monkeypatch.setattr("calendar_tools._run_client", lambda _: pytest.fail("must not execute"))

    async def run():
        manager = ApprovalManager("test")
        task = asyncio.create_task(CalendarTools(manager).list_calendar_events("2026-01-01T00:00:00+09:00", "2026-01-02T00:00:00+09:00"))
        await asyncio.sleep(0)
        proposal = manager.snapshot()["proposal"]
        assert proposal["tool"] == "list_calendar_events"
        manager.decide("test", proposal["execution_id"], False)
        with pytest.raises(ToolError):
            await task

    asyncio.run(run())


def test_approved_request_calls_mcp(monkeypatch):
    seen = []
    monkeypatch.setattr("calendar_tools._run_client", lambda args: seen.append(args) or {"events": []})

    async def run():
        manager = ApprovalManager("test")
        task = asyncio.create_task(CalendarTools(manager).list_calendar_events("2026-01-01T00:00:00+09:00", "2026-01-02T00:00:00+09:00"))
        await asyncio.sleep(0)
        proposal = manager.snapshot()["proposal"]
        manager.decide("test", proposal["execution_id"], True)
        assert await task == {"events": []}
        assert seen == [proposal["arguments"]]

    asyncio.run(run())
