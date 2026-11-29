# Google Calendar MCP

Google Calendar の予定を読み取るローカル専用 MCP サーバーです。予定の作成・変更・削除は行いません。Agent からは承認画面で許可された場合だけアクセスします。

## 初期設定

1. Google Cloud で Calendar API を有効化し、Desktop アプリ用の OAuth クライアントを作成します。テスト公開の場合は利用するアカウントをテストユーザーに追加します。
2. OAuth クライアント JSON を `Test-LiveKit/.secrets/calendar-client-secret.json` に配置します。JSON やトークンは Git に登録しません。
3. リポジトリのルートから以下を実行して独立した依存環境を作成します。

   ```powershell
   uv sync --directory Test-LiveKit/calendar-mcp
   ```

4. Google アカウントの持ち主が以下を実行し、開いたブラウザーで読み取り権限を許可します。

   ```powershell
   uv --directory Test-LiveKit/calendar-mcp run ../calendar_auth.py
   ```

トークンは `Test-LiveKit/.secrets/calendar-token.json` に保存されます。環境変数 `CALENDAR_CLIENT_SECRET_FILE` と `CALENDAR_TOKEN_FILE` で場所を変更できます。

Agent 側からは指定期間の予定タイトルと日時を取得します。承認 UI のないコンソールでは外部操作を実行しません。OAuth 認可とエージェントのセッション承認は別々に必要です。
