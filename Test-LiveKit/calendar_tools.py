"""Calendar MCP 呼び出しをセッションの承認で保護する。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from livekit.agents import ToolError, function_tool

from approvals import ApprovalManager

logger = logging.getLogger("care-support-voice-agent.calendar")


def _run_client(arguments: dict) -> dict:
    try:
        environment = Path(__file__).with_name("calendar-mcp") / ".venv"
        executable = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        result = subprocess.run(
            [str(executable), str(Path(__file__).with_name("calendar_mcp_client.py"))],
            input=json.dumps(arguments, ensure_ascii=False), text=True, encoding="utf-8",
            capture_output=True, timeout=45, check=True, env={**os.environ, "PYTHONUTF8": "1"},
        )
        data = json.loads(result.stdout)
        if not isinstance(data, dict) or not isinstance(data.get("events"), list):
            raise ValueError("Invalid MCP result")
        return data
    except subprocess.CalledProcessError as exc:
        stderr_head = (exc.stderr or "").strip().splitlines()[:2]
        logger.warning(
            "Calendar MCP client failed (returncode=%s): %s",
            exc.returncode,
            " | ".join(stderr_head)[:200],
        )
        raise ToolError("Calendar MCP に接続できません。認証と設定を確認してください。") from None
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("Calendar MCP invocation error (%s): %s", type(exc).__name__, str(exc)[:200])
        raise ToolError("Calendar MCP に接続できません。認証と設定を確認してください。") from None


class CalendarTools:
    def __init__(self, approvals: ApprovalManager | None) -> None:
        self.approvals = approvals

    @function_tool
    async def list_calendar_events(self, time_min: str, time_max: str, max_results: int = 10) -> dict[str, Any]:
        """Google Calendar の予定を期間指定で取得する。日時はタイムゾーン付き ISO 8601 形式。"""
        if self.approvals is None:
            raise ToolError("承認画面が接続されていないため Calendar を利用できません。")
        try:
            start = datetime.fromisoformat(time_min.replace("Z", "+00:00"))
            end = datetime.fromisoformat(time_max.replace("Z", "+00:00"))
            if start.utcoffset() is None or end.utcoffset() is None or start >= end or (end - start).days > 366 or not 1 <= max_results <= 50:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise ToolError("タイムゾーン付きの日時と正しい期間・件数を指定してください。") from None
        arguments = {"time_min": time_min, "time_max": time_max, "max_results": max_results}

        async def execute(frozen: dict) -> dict:
            return await asyncio.to_thread(_run_client, frozen)

        return await self.approvals.run("list_calendar_events", arguments, execute)
