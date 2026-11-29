from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import calendar_mcp_server as calendar


def test_rejects_invalid_dates_before_accessing_google(monkeypatch):
    monkeypatch.setattr(calendar.Credentials, "from_authorized_user_file", lambda *args: pytest.fail("Google should not be contacted"))
    with pytest.raises(ValueError):
        calendar.list_calendar_events("2026-01-01T00:00:00", "2026-01-02T00:00:00")
    with pytest.raises(ValueError):
        calendar.list_calendar_events("2026-01-02T00:00:00+09:00", "2026-01-01T00:00:00+09:00")


def test_returns_minimum_fields_and_closes_service(monkeypatch):
    closed = []
    credentials = SimpleNamespace(has_scopes=lambda scopes: True, valid=True)
    monkeypatch.setattr(calendar.Credentials, "from_authorized_user_file", lambda *args: credentials)
    monkeypatch.setattr(calendar.google_auth_httplib2, "AuthorizedHttp", lambda *args, **kwargs: None)
    service = SimpleNamespace(
        events=lambda: SimpleNamespace(list=lambda **kwargs: SimpleNamespace(execute=lambda: {"items": [{"summary": "予定", "start": {"date": "2026-01-01"}, "end": {"date": "2026-01-02"}, "description": "private"}]})),
        close=lambda: closed.append(True),
    )
    monkeypatch.setattr(calendar, "build", lambda *args, **kwargs: service)
    result = calendar.list_calendar_events("2026-01-01T00:00:00+09:00", "2026-01-03T00:00:00+09:00")
    assert result["events"][0]["summary"] == "予定"
    assert "description" not in result["events"][0]
    assert closed == [True]


def test_server_exposes_tool_over_stdio():
    async def run():
        path = Path(calendar.__file__)
        parameters = StdioServerParameters(command=sys.executable, args=[str(path)])
        async with stdio_client(parameters) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.list_tools()
                assert [tool.name for tool in result.tools] == ["list_calendar_events"]
    asyncio.run(run())
