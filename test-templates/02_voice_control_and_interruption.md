# 02. 音声会話制御テスト（約3分）

発話交代・相槌・割り込み・誤割り込み復帰・長時間沈黙の 5 つの音声制御と Langfuse テレメトリをまとめて確認するためのテンプレートです。

## そのまま使える質問スクリプト

### ステップ 1：長めの回答を引き出す（発話交代）
> "Could you slowly walk me through three simple stretches that seniors can do safely at home?"

- **確認**: 話し終わってから自然にターンが切り替わるか。

### ステップ 2：相槌を打つ（誤中断しないか）
- Agent がストレッチの説明を話している最中に、短く声を入れる：
> "Uh-huh."  
> （少し間をあけて）"Okay." / "I see."

- **期待挙動**: Agent の音声が止まらず、説明を最後まで話し続ける。

### ステップ 3：はっきり割り込む（割り込み制御）
- もう一度長めの質問をする：
> "Next, could you give me three detailed tips on staying hydrated during the day?"
- Agent が話し始めたら、途中で長めの文ではっきり被せる：
> "Hold on, actually never mind that—can we talk about dinner ideas for tonight instead?"

- **期待挙動**: Agent の音声がすぐ止まり、夕飯の相談に切り替わる。

### ステップ 4：短いノイズ・咳払いをして黙る（誤割り込み復帰）
- Agent が夕飯の提案を話している最中に、**「Uh」と短く声を出すか咳払いだけして、2〜3秒そのまま黙る**。

- **期待挙動**: 一瞬止まったあと、約 2 秒（`false_interruption_timeout`）以内に自動で話し再開する。

### ステップ 5：15秒以上の沈黙 → 復帰（長時間沈黙検出）
- Agent が話し終わって聞き取り状態になったら、**16〜20秒なにも話さずに待つ**。
- その後、普通に話しかける：
> "Sorry, I stepped away for a moment. I'm back now."

- **期待挙動**: 沈黙後にスムーズに会話復帰できる（`AWAY_CHECK_IN_ENABLED=true` 時は声かけが発話される）。

---

## Langfuse / 評価サイト (`/traces/[id]`) での確認ポイント
- [ ] **Turn-Taking & Endpointing** (`voice.turn_detection`): 判定方式・最終確定理由・`turn_id` が記録されているか
- [ ] **Backchannel Detection** (`voice.backchannel_detection`): `classification: backchannel`, `audio_output_disposition: continued`
- [ ] **Interruption Control** (`voice.interruption_control`): `candidate_to_stop_ms` と検知/判定/停止時刻が記録されているか
- [ ] **False Interruption Recovery** (`voice.false_interruption_recovery`): `resumed: true`, `pause_to_resume_ms`
- [ ] **Inactivity Detection** (`voice.inactivity_detection`): `transitioned_to_away: true` と復帰後の `cleared_at`
