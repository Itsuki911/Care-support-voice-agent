"""Google Calendar の Desktop OAuth 認可を手元のブラウザーで行う。"""
from __future__ import annotations

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

import os
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def configured_path(name: str, default: str) -> Path:
    path = Path(os.getenv(name) or default).expanduser()
    return path if path.is_absolute() else BASE_DIR / path


def save_token(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".calendar-token-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(value)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

SCOPES = ["https://www.googleapis.com/auth/calendar.events.readonly"]


def main() -> int:
    load_dotenv(BASE_DIR / ".env", override=False)
    source = configured_path("CALENDAR_CLIENT_SECRET_FILE", ".secrets/calendar-client-secret.json")
    target = configured_path("CALENDAR_TOKEN_FILE", ".secrets/calendar-token.json")
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(source), SCOPES)
        credentials = flow.run_local_server(host="localhost", port=0, access_type="offline", prompt="consent", timeout_seconds=180)
        save_token(target, credentials.to_json())
    except Exception:
        print("Calendar 認証に失敗しました。OAuth クライアント、同意画面、保存先を確認してください。")
        return 1
    print("Calendar の認証情報を保存しました。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
