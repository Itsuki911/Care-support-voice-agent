"""Dataset Studio 専用 OAuth トークンをローカルへ保存する。"""

import os

from dotenv import load_dotenv
from google_auth_oauthlib.flow import InstalledAppFlow

from evaluations.dataset_storage import BASE_DIR, DRIVE_SCOPES, token_path
from gmail_auth import save_token


def main():
    load_dotenv(BASE_DIR / ".env", override=False)
    source = BASE_DIR / os.getenv("DATASET_DRIVE_CLIENT_FILE", ".secrets/dataset-drive-client.json")
    flow = InstalledAppFlow.from_client_secrets_file(str(source), DRIVE_SCOPES)
    auth = flow.run_local_server(host="localhost", port=0, access_type="offline", prompt="consent", timeout_seconds=180)
    save_token(token_path(), auth.to_json())
    print("Dataset Studio の Drive 認証情報を保存しました。")


if __name__ == "__main__":
    main()
