"""Google Calendar 読み取り用 MCP サーバー。stdio でのみ公開する。"""
from __future__ import annotations

from datetime import datetime

import google_auth_httplib2
import httplib2
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from mcp.server.fastmcp import FastMCP

from calendar_auth import SCOPES, configured_path

server = FastMCP("Google Calendar")


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("タイムゾーンを含む日時を指定してください。")
    return parsed


@server.tool()
def list_calendar_events(time_min: str, time_max: str, max_results: int = 10) -> dict:
    """指定期間の予定を取得する。日時はタイムゾーン付き ISO 8601 形式。"""
    try:
        start, end = _timestamp(time_min), _timestamp(time_max)
        if start >= end or (end - start).days > 366 or not 1 <= max_results <= 50:
            raise ValueError("期間または件数が不正です。")
        path = configured_path("CALENDAR_TOKEN_FILE", ".secrets/calendar-token.json")
        credentials = Credentials.from_authorized_user_file(str(path), SCOPES)
        if not credentials.has_scopes(SCOPES):
            raise ValueError("Calendar の読み取り権限がありません。")
        if not credentials.valid:
            if not credentials.refresh_token:
                raise ValueError("Calendar の再認証が必要です。")
            credentials.refresh(Request())
        transport = google_auth_httplib2.AuthorizedHttp(credentials, http=httplib2.Http(timeout=20))
        service = build("calendar", "v3", http=transport, cache_discovery=False)
        try:
            response = service.events().list(calendarId="primary", timeMin=time_min, timeMax=time_max,
                                             maxResults=max_results, singleEvents=True, orderBy="startTime").execute()
        finally:
            service.close()
        return {"events": [{"summary": item.get("summary", "(無題)"), "start": item.get("start"),
                            "end": item.get("end")} for item in response.get("items", [])]}
    except ValueError:
        raise ValueError("日時・件数または Calendar 認証を確認してください。") from None
    except Exception:
        raise RuntimeError("Calendar の予定を取得できませんでした。認証と接続を確認してください。") from None


if __name__ == "__main__":
    server.run(transport="stdio")
