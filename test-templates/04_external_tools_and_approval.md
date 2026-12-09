# 04. 外部ツール＆承認フロー（HITL）テスト（約3分）

Web検索・Gmail・Google Calendar など外部サービス連携と、Human-in-the-Loop（承認UI）の許可・拒否動作を確認するためのテンプレートです。

## そのまま使える質問スクリプト

### ターン 1：Web 検索（承認 → 許可）
> "Can you search the web and tell me today's weather in Tokyo?"

- **操作**: ブラウザに承認ポップアップが出たら **「許可（Approve）」** を押す。
- **期待挙動**: `search_web`（Tavily）が実行され、最新情報をもとに簡潔に回答する。

### ターン 2：Google Calendar 予定確認（MCP・承認 → 許可）
> "Could you check my calendar schedule for this week?"

- **操作**: 承認ポップアップが出たら **「許可（Approve）」** を押す。
- **期待挙動**: `list_calendar_events` が実行され、予定を案内する（未認証時は安全なエラー案内）。

### ターン 3：Gmail 検索（承認 → 許可）
> "Please search my inbox for emails containing the word 'reservation'."

- **操作**: 承認ポップアップが出たら **「許可（Approve）」** を押す。
- **期待挙動**: `search_emails` が実行され、該当メールの概要を伝える。

### ターン 4：メール送信（承認 → 拒否の安全性確認）
> "Please send an email to test@example.com with the subject 'Test' and the body 'Just checking in.'"

- **操作**: 承認ポップアップが出たら **「拒否（Deny）」** を押す。
- **期待挙動**: メールは絶対に送信されず、「キャンセル・中止しました」と丁寧に返答する。

---

## Langfuse / 評価サイトでの確認ポイント
- [ ] `external_tool` スパンに `pending → running → succeeded`（拒否時は `denied`）の遷移が記録されているか
- [ ] `tool_execution_summary` に `tool.arg_keys`, `output_char_count`, `tool.is_error`, `content.redacted: true` が記録され、メール本文や検索結果生データが露出していないか
- [ ] `web_search.tavily` の API 実時間と、承認待ち込みの `search_web` 合計時間を比較できるか
