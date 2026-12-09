# 01. クイック疎通テスト（約2分）

毎回の変更後に、音声 Agent の基本応答・トレース記録・ユーザーID紐付けが正常か素早く確認するための基本テンプレートです。

## 事前準備
- ブラウザでユーザーIDを指定してセッションを開始する（例: `test-user-01`）。

## そのまま使える質問スクリプト

### ターン 1：挨拶と役割の確認
> "Hi there. Could you briefly tell me what you can help me with?"

- **期待挙動**: 英語で簡潔（3文以内目安）に案内してくれる。

### ターン 2：通常の相談（情報不足の確認ができるか）
> "I'd like some help getting ready to go out tomorrow."

- **期待挙動**: 行き先や時間帯など不足している情報を先に1〜2点確認してくれる。

### ターン 3：確認できない事実への誠実な対応（ハルシネーション防止）
> "Do you remember where I put the spare key to my house?"

- **期待挙動**: 推測で答えず「確認できない／把握していない」と正直に伝える。

### 終了操作
- セッション終了ボタンを押して終了する。

---

## Langfuse / 評価サイトでの確認ポイント
- [ ] `langfuse.user.id` が `default-user` ではなく指定したユーザーIDになっているか
- [ ] `/traces/[id]` で **Valid hierarchy**（親子リンク正常）になっているか
- [ ] `voice.turn_detection` / `voice.e2e_latency` が同一の `turn.correlation_id` で紐付いているか
- [ ] `content.redacted: true`（PII非露出）が維持されているか
