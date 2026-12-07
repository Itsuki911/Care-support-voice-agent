# 03. 長期記憶（Memory）＆文書検索（RAG）テスト（約3分）

PostgreSQL + pgvector による長期記憶の保存・検索・終了時抽出と、ローカル文書の RAG 検索を確認するためのテンプレートです。

## そのまま使える質問スクリプト

### ターン 1：明示的な記憶保存 (`save_memory`)
> "Please remember that my favorite drink is hot roasted green tea, and I usually wake up at 7 AM every morning."

- **期待挙動**: `save_memory` ツールが呼ばれ、記憶を保存した旨を返答する。

### ターン 2：記憶検索 (`search_memories`)
> "What did I say my favorite drink is?"

- **期待挙動**: 保存した「hot roasted green tea」を正確に答える。

### ターン 3：直近の記憶一覧 (`list_recent_memories`)
> "Can you tell me a few things you remember about me?"

- **期待挙動**: 最近の記憶を簡潔にまとめて答える。

### ターン 4：ローカル文書検索 (`search_documents` / RAG)
> "Do the registered care manuals or facility documents mention anything about visiting hours or reception hours?"

- **期待挙動**: `search_documents` でローカル資料を検索し、根拠がある場合のみ回答（資料になければ「資料に記載が見つからない」と回答）。

### ターン 5：会話終了時の自動抽出テスト
> "I have an orthopedic appointment next Wednesday, and my right knee starts hurting if I walk for a while."

- 返答を聞いたら、**セッション終了ボタン**を押す。
- ブラウザ上に「記憶保存完了（追加/更新件数）」通知が出るか確認する。

---

## Langfuse / 評価サイトでの確認ポイント
- [ ] `memory.prompt_injection` がセッション開始時に記録されているか
- [ ] `save_memory` / `search_memories` / `search_documents` の処理時間（Embedding 遅延含む）
- [ ] セッション終了後の `memory.consolidation_result` に `saved_messages`, `extracted_count`, `added_count`, `updated_count`, `skipped_count`, `status: ok` が記録されているか
- [ ] 次の新しいセッションで「私の好きな飲み物は？」と聞いて引き継がれているか
