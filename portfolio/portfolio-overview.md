# Care Support Voice Agent — ポートフォリオ技術解説・開発履歴

2026-11-30 の観測画面改善では、Langfuse に `totalCost` がなくても記録済み入力・出力コストから生成リクエストの小計を算出し、セッション ID の一致条件を厳格化しました。会話とスパンを開閉可能にし、評価をセッション単位で表示します。新しい会話には LiveKit の発言 ID と OpenTelemetry のトレース・親スパン ID を保存し、対応するアシスタント発言に生成トークン・コスト・所要時間を表示します。過去の会話や、複数発言が同じ処理を共有する場合は正確に分配できないため N/A とします。保存は既存の会話保存機能に依存します。

> **対象範囲**: 本ドキュメントは `development plan/roadmap.md` および Git コミット履歴・各種設計資料に基づき、現時点で実装・検証済みの **Level 0 〜 Level 4** および **TEST-秘書モード（ローカル評価検証用）** の範囲をまとめています（未着手の **Level 3B の GCP 移行** は今後の展望としています）。  
> **最終更新日**: 2026-12-20（基準コミット `d843199` ＋ フル機能実機検証：DeepEval 6指標平均 0.967・ツール成功率 100% 達成）

---

## 1. プロジェクト概要

Google Calendar はローカルの MCP サーバーから予定を読み取れます。評価サイトの Agent 設定でサーバーを有効・無効にでき、予定取得は既存のセッション承認を経て実行します。OAuth は読み取り権限に限定し、予定の変更には対応していません。依存環境は `Test-LiveKit/calendar-mcp/` に分離し、認証情報は `.secrets/` に保存します。初期設定と認証手順は同ディレクトリの README を参照してください。実アカウントでの動作確認には利用者による OAuth 認可が必要です。

**Care Support Voice Agent** は、介護支援などの対話業務を想定した **リアルタイム音声・テキスト対応 AI エージェント** の機能検証プロジェクトです。

単なる「LLM と会話できるチャットボット」にとどまらず、実運用で必須となる以下の4つの柱をローカル環境から段階的に設計・実装・計測しています。

1. **安全制御（Human-in-the-Loop）**: Gmail などの外部操作は AI の判断だけで実行せず、必ずブラウザ UI 上で人間の明示的な承認を経てから実行する。
2. **オブザーバビリティ（監視と改善サイクル）**: OpenTelemetry + Langfuse で全会話・ツール実行・メモリ・RAG のレイテンシやコストを可視化し、実データに基づいて継続的に改善する。
3. **長期記憶（Agent Memory）**: セッションをまたいでユーザーの好み・習慣・基本情報を PostgreSQL + pgvector に記憶・統合し、次回以降の会話に自然に活かす。
4. **ローカル文書検索（RAG）**: PDF / TXT / Markdown の業務文書をベクトル検索し、根拠に基づいた回答を行う。

---

## 2. システムアーキテクチャと技術スタック

### Dataset Studio と評価実行

Voice Agent Lab の Dataset 一覧を PostgreSQL に接続し、ブラウザー録音・WAV 変換、4形式の取り込み、共通検証、バージョン履歴を追加しました。公開版は 1 Turn 1 行の Parquet、WAV、整合性確認用 manifest を、指定された Google Drive 内のアクセス制限付きフォルダに保存します。

評価は設定と費用の二段階承認を経て PostgreSQL のキューに登録します。会話ごとに履歴を隔離して並列実行し、Turn は順次処理します。既存の音声評価ロジックで CER を計算し、期待応答・模擬ツールとの比較や、選択した LLM 判定を記録します。有料呼び出しごとに予算を確保してから送信し、実行と費用を同じ Run ID に紐付けます。モックの Drive・モデルと一時 PostgreSQL で、保存失敗時の再試行、過去版の保持、二重開始の防止、並列時の履歴分離、予算停止を確認しました。Chrome では 2 Turn の録音、WAV 変換、公開後の音声取得、JSONL のマッピングと Parquet 公開、Text Fixture の二段階承認から結果表示までを確認しました。Python の関連テスト 39 件と Next.js の本番ビルドが通過しました。実 Drive への公開と有料モデルの実行には環境固有の認証設定が必要です。

Dataset Studio の操作色、入力枠、録音波形、進捗表示を評価サイト共通のオレンジと中立色のテーマに揃えました。Windows のログオン時に Dataset Studio API を起動する構成と Drive の継続認可手順を評価サイトの README に記載しました。

### Astryx の導入

`fronted-test/` に Astryx のコンポーネント、neutral テーマ、CLI を導入し、会話画面（`App.tsx` / `chain-of-thought.tsx`）のモード切替（`SegmentedControl`）・フォーム（`TextInput`）・状態表示（`StatusDot`）・接続/エラー通知（`Banner`）・外部操作の許可確認（`AlertDialog`）・操作ボタン（`Button`）を Astryx コンポーネントへ統一しました。チャット領域は `100dvh` の固定ヘッダー＋中央スクロール＋固定入力バー構成とし、User を右寄せ・Agent を左寄せ（各最大幅約 50%）で表示、処理中は現在の単一ステータスのみを左側に表示し、出力後は Agent 発言直下に初期閉の `streaming` 開閉（`Collapsible`）で全ステップ履歴を確認できるようにしました。評価画面（`evaluation-web/`）は独立したプロジェクトです。

### Voice Agent Lab の初回モック

`evaluation-web/` に Next.js、TypeScript、Recharts で評価管理画面を追加しました。通常評価の傾向と独立した安全性評価の結果を別々に表示します。ダッシュボードは Langfuse Observations API v2 と Scores API v3 に接続し、選択期間内のセッション数・生成コスト小計・DeepEval 秘書評価スコアと最近のセッションを表示します。安全性評価とその他の一部画面は未接続です。起動方法は [evaluation-web の README](../evaluation-web/README.md) に記載しています。

セッション・トレース一覧と詳細は Langfuse Observations API v2 の観測を使用します。接続失敗時はローカル export のスナップショットへ切り替え、取得元を表示します。会話本文や入出力は取得しません。

Agent 設定は OpenRouter モデル、通常セッション用プロンプト、ツールの有効・無効、RAG パラメーター、メモリ・RAG の有効設定、および実行環境（音声 STT/TTS・ハーネス上限）をローカル設定ファイルに保存し、次のセッションで読み込みます。他の管理画面とデザインを統一し、上部の KPI サマリーカード・日本語ラベルと 1 行説明・ツール種別グループ化・各タブの右ペインガイド・Langfuse の会話 LLM 実測比較・PostgreSQL のメモリ件数・操作履歴を表示します。秘書モードの専用プロンプトと外部操作の承認フローは維持します。

モデル比較では Langfuse の応答時間・出力コストと DeepEval スコアを集計します。計測がない指標は N/A とし、異なる条件の結果を同一条件の比較実験とは扱いません。

### Voice Agent Lab UI/UX 刷新（2026-12-06）

`evaluation-web/` の全画面で角丸を廃止した四角枠・オレンジ基調のアクセント・白背景の左サイドバー（モバイル幅での開閉メニュー対応）へ統一し、セマンティックトークンとフラットな行区切り構成（過剰なカード囲い・装飾バッジ・インライン style の削減）へ整理しました。ダッシュボードではタブとクイックアクションを整理して最近のセッションを全幅表示とし、主要 4 KPI の枠外し・アイコン削除・先週比（`+` / `+0` を緑、`-` を赤）および通常評価スコア推移への先週比較ライン重ね合わせを追加しました。セッション一覧・トレース一覧・評価結果一覧ではクリック式の条件フィルタ（期間・モデル・評価平均／平均スコア・計測コスト小計・エラー有無、片側レンジ対応、`条件をクリア`）を導入し、セッション詳細の会話ログ行・トレース詳細の StatusDot 表示・評価詳細のアノテーション共通化を行いました。Insights は初回起動の「実行画面」（中央縦揃え・枠なし入力群・右下実行ボタン・下部エラー表示）と「確認画面」（中央に Intent/Sentiment/Outcome/Issues/Treemap/Scatter 横並び＋右揃え改善提案ボタン＋下部トピック詳細・関連 Trace、右側に左メニュー幅の 1.3 倍の Insights Overview と枠付き AI 要約）へ分離しました。2026-12-09 には Dataset Studio 画面（一覧・詳細・Builder 録音・Importer）も他画面と同じ英語 UI・フラットツールバー・ボタン階層（Primary / Secondary / Danger）・StatusDot / セマンティックバッジ構成へ統一し、Create Dataset 後に即座に初回 Turn（`Record Sample` 波形・`MM:SS.cc` タイマー・録音/停止/再生/やり直し操作＋直下の正解発話テキスト入力）を開ける構成へ改善しました。2026-12-10 にライト／ダーク切替を追加し、2026-12-12 の変更では `next-themes` による全画面対応のライト／ダーク／時間帯 Auto（`06:00〜17:59` Light / `18:00〜05:59` Dark、1 分間隔自動切替・初期描画ちらつき防止付き）切替を左サイドバー上部へ導入し、CSS カスタムプロパティとチャート・バッジのダーク配色を整備しました。同日、Dataset Studio の評価実行経路を OpenRouter 統一（`OPENROUTER_API_KEY` でチャット・STT `openai/whisper-1`・選択式 TTS 5モデル `hexgrad/kokoro-82m` / `heygen/heygen-voice-1-turbo` / `fish-audio/drama-3` / `fish-audio/s2.1-pro` / `elevenlabs/eleven-flash-v2.5` を呼び出し、`Test-LiveKit/dataset-rates.json` と HTTP エラー詳細記録、および完了時の `export/dataset_evals/` への自動 JSON 出力を追加）へ拡張し、`/evaluations/execute` の英語 UI 化・TTS モデルドロップダウン選択・YES/NO 確認モーダルへの刷新を行いました。さらに 2026-12-13 に Dataset Import 機能を拡張し、`/datasets` 一覧から 1 画面完結で取り込み元を選べるインライン Importer を導入するとともに、① OS ネイティブのフォルダ選択（Finder / Explorer）からのデータ＋音声一括読み込み（Google Drive 保存）と、② Hugging Face Hub の検索（Modality・Language・Sort・Public フィルタ対応）・Config/Split 選択・コミット SHA 固定参照型インポート（Google Drive 保存対象外）を実装しました。

評価結果と評価モニタリングは Langfuse Scores API v3 の DeepEval スコアを使用します。1件は1指標であり、未記録のジョブ成功率・実行時間・費用は N/A です。ダッシュボードで選んだ期間は Cookie に保存し、画面間で維持します。

安全性評価の概要モックでは、専用の合成 Run からフレームワーク別の実行状態と判定済みケースを集計します。実行失敗の Run はケース判定を N/A と表示します。

安全性評価の新規 Run モックでは、合成データを使い、選んだ設定が確認欄に反映される流れを確認できます。

安全性評価の実行履歴モックで、過去の合成 Run の判定済み件数、重大度別の不合格件数、所要時間、コストを確認できます。

安全性評価の Findings 一覧モックで、合成の指摘に対応する根拠、設定とデータセットの版、再検証の状態を確認できます。

安全性評価のデータセット一覧モックでは、合成データセットの版、状態、ケース数を確認し、同じ版を使用した Run の履歴を開けます。

評価設定モックでは、通常評価の Judge、自動評価、指標と合格閾値を変更し、適用済みのサンプルとの差分を確認できます。

安全性設定モックでは、固定ポリシーを参照しながら、レビュー担当とマスキング済みレポートの保持期間の差分を確認できます。

観測設定では Langfuse の読み取り API への接続状態と確認日時を表示します。通常トレースの取得率、ログレベル、マスキング済みログの保持期間はモックの初期値と比較できます。重大な安全性イベントの記録方針も確認できます。

設定バージョン履歴モックでは、Agent・評価・安全性・観測の合成履歴を検索し、変更概要と現在の設定を確認できます。

通常評価データセット一覧では、合成データの版、ケース数、必要入力の充足率、期待結果と失敗条件の例、関連評価 Run を確認できます。

アノテーション一覧モックでは、合成レビューコメントを対象や状態で検索し、セッション、トレース、Findings を開けます。

実験モックでは、Agent 設定 A/B と固定出力の Judge 比較について、固定条件、ケース単位のスコア差、比較対象から外れた件数を確認できます。

全体の実行履歴モックでは、通常評価と安全性評価の合成 Run を種別や状態で絞り込み、元の結果一覧に移動できます。

### Conversation Insights MVP（`insights-engine/` & `evaluation-web/app/insights/`）

`evaluation-web/INSIGHTS_MVP_SPEC.md` に基づき、Langfuse Cloud Topics を解析基盤とする **Conversation Insights** 機能を追加しました。

- **バックエンド (`insights-engine/`: Python / FastAPI / Polars / PostgreSQL / LangGraph)**:
  - **Topics アダプター隔離**: Langfuse 公開 Topics REST API（`/api/public/unstable/topic-facets`, `/topics`, `/topic-rules`, `/topic-summaries`, `/topic-assignments`）を専用アダプターで隔離し、ページング・429 リトライ・認証エラー・Insights 自身 Trace 除外を実装。
  - **散布図座標の実測判断**: 2026-11-30 に `https://jp.cloud.langfuse.com/generated/api/openapi.yml` および実エンドポイントを検証し、公開 API に native 座標が存在しないことを確認。`coordinate_source=auto` で native 優先しつつ、取得不可時のみ匿名化済み facet 要約をローカル Ollama (`embeddinggemma-2:270m`) + `umap-learn` で 2D 投影（Parquet キャッシュ付き）し、UI に独自投影と明示する構成を採用。サンプル不足・Embedding 不可時は `unavailable` として Treemap 表示を維持。
  - **永続ジョブ管理・集計**: PostgreSQL（`insights_runs`, `insights_results`, `insights_reports`, `insights_config_snapshots`）と単一非同期ワーカーにより重複 Run 防止・ワーカー停止復旧・レポート失敗時の部分成功 (`partial_failed`) とレポートのみ再生成を実現。Polars でユニーク Trace 件数・割合・代表 Trace を集計。
  - **Insights Agent**: LangGraph + 5 種の読み取り専用 Analytics Tool（Run 境界・呼出上限付き）+ 現行 `Test-LiveKit/` 設定スナップショット（秘匿情報除外）を用い、`system_prompt` / `new_tool` / `harness` の 3 カテゴリで改善案を生成し、根拠 Topic ID・Trace ID・影響件数をプログラム側で照合。
  - **PII 匿名化**: Microsoft Presidio 連携および日本語向け決定論的認識ルール（電話番号・メール・郵便番号・住所・マイナンバー・介護保険被保険者番号・氏名敬称・API キー）と Prompt Injection 検知を実装。
- **フロントエンド (`evaluation-web/app/insights/` & `/api/insights/[...path]`)**:
  - サイドバー「観測・分析」に **Insights** を追加し、4 観点タブ（Intent / Sentiment / Outcome / Issues）、Recharts Treemap / Scatter 切替、トピック詳細・ページング付き関連 Trace・読み取り専用匿名化済み Trace 詳細パネル、AI 要約・改善提案カード、Cloud Topics 未設定時のガイドバナーを実装。
  - 検証結果: `insights-engine` pytest 8/8 PASS、実 PostgreSQL スキーマ初期化・Langfuse Cloud 認証確認済み（Cloud 側は Topics ルール有効化待ち）、`evaluation-web` `tsc --noEmit` / `next build` / 既存テスト 7/7 PASS。

### 音声制御テレメトリ・Agent 安定化・トレース親子ツリー対応（2026-12-03）

- **音声 Agent 本体修正 (`Test-LiveKit/agent.py`, `observability.py`, `trace_export.py`)**:
  - **応答中断率の低減**: 音声セッションの `AgentSession` に `min_interruption_duration=0.6s`, `min_interruption_words=2`, `false_interruption_timeout=2.0s`, `resume_false_interruption=True`, `min_endpointing_delay=0.6s`, `max_endpointing_delay=3.0s`, `user_away_timeout=15.0s` を導入（環境変数・`runtime_config` で上書き可能）。
  - **ユーザー ID の動的解決・伝播**: 参加者 `metadata.user_id` / `employee_id` / `identity` から動的に解決し、`participant_connected` 時に `update_session_user_id()` で Langfuse `ContextVar` および `ReportingExporter` の `langfuse.user.id` を即時同期。
  - **Event Loop ブロッキング解消**: `load_runtime_config()`, `load_prompt()`, 秘書プロンプト読み込み、セッション終了時の JSON 書き出し・自動評価起動を `asyncio.to_thread()` へオフロードし、`load_prices()` をキャッシュ化。
- **Langfuse トレース観測強化 (`Test-LiveKit/voice_telemetry.py`, `session_monitor.py`, `workers/memory_worker.py`)**:
  - 発話交代・終了判定（`voice.turn_detection`: 判定方式・最終確定理由・一意の `turn.correlation_id`）、割り込み制御（`voice.interruption_control`: 検知→判定→停止時刻と経過 ms）、相槌検出（`voice.backchannel_detection`: 相槌/割り込み/保留、重なり開始/終了、`agent_ended`、文字起こし・音声出力の扱い）、誤割り込み復帰（`voice.false_interruption_recovery`: `resumed`、対象 `speech_id`、一時停止/再開時刻、タイムアウト、停止→再開時間）、長時間沈黙検出（`voice.inactivity_detection`: タイマー起点・設定秒数・満了/解除時刻、`away` 遷移、離席確認結果）、E2E レイテンシ・コンテキスト規模（`voice.e2e_latency`）、LLM 異常終了・キャンセル分類（`llm.termination`）、Memory 保存・統合結果（`memory.consolidation_result`）、および PII 方針を遵守したツール入出力メタデータ（`tool_execution_summary`）を実装。
- **評価サイト対応 (`evaluation-web/app/trace-tree.ts`, `evaluation-web/app/traces/[id]/page.tsx`)**:
  - `real-data.ts` のトレース詳細取得時のみ `metadata`（会話本文 `io` は含めない）を取得し、`/traces/[id]` に `parentObservationId` ベースの親子ツリー表示（親欠損スパン検出・相関ターン ID 表示）および音声制御・E2E・LLM キャンセル・Memory 統合テレメトリパネルを追加。
  - 検証結果: `Test-LiveKit` pytest 40/40 PASS、`evaluation-web` `tsc --noEmit` / `node --test tests/*.test.cjs` 17/17 PASS / `next build` 成功。

### Voice Agent Lab 英語 UI 化・Agent 設定画面リデザイン（2026-12-07）

- **全体共通（英語表記統一）**: `evaluation-web/` の全主要画面（Dashboard, Sessions, Traces, Insights, Evaluations, Eval Monitoring, Safety Evaluation, Config 各画面, Datasets, Experiments, Annotations, Run History）および `layout.tsx` (`lang="en"`), `sidebar.tsx`, `condition-filter-bar.tsx`, `pagination.tsx` を、直訳ではなく Web アプリ／AI 評価プラットフォーム標準の英語表現へ統一。データ層（`real-data.ts` の内部型やフォーム `name` 属性）は維持し既存機能への影響を回避。
- **Agent 設定画面リデザイン (`evaluation-web/app/config/agent/`)**:
  - 上部 4 つのサマリー（Model, Tools, RAG, Memory）をダッシュボードと同一の `.metrics-frameless` / `.metric-plain` スタイルへ統一（アイコン・増減表示なし）。
  - グレーの説明文・注意書き（`.agent-panel-lead`, `.agent-field-help`, `.agent-callout-note`, `.agent-section-hint`, `.agent-apply-hint`, `.agent-side-caption` 等）をすべて削除。
  - `fronted-test/AGENTS.md`（Astryx CLI を `fronted-test` にセットアップして `docs principles` を確認）のセマンティックトークン原則に基づき、`settings.css` の青系ハードコード色と角丸をすべてサイト共通のオレンジ・セマンティックトークン（`var(--accent)`, `var(--accent-soft)`, `var(--accent-border)`, `var(--radius)` 等）および `accent-color: var(--accent)` へ統一。
  - 検証結果: `evaluation-web` `npm run typecheck` PASS、`npm run build` PASS。

### 月次統合コスト集計・Observability Cost 画面追加（2026-12-08）

- **3系統統合コスト集計 (`evaluation-web/app/costs/cost-calc.ts`, `cost-data.ts`, `app/api/costs/route.ts`)**:
  - **Voice Agent**（Langfuse Cloud + ローカル `export/` を observation ID で重複排除統合し、実測コスト優先・未計測 GENERATION は `Test-LiveKit/prices.json` でトークン単価補完）、**DeepEval**（Langfuse Score `evaluation_cost_usd` + `pipeline_summary.json` を `evaluation_run_id` 単位で重複排除）、**Insights**（`GET /insights/costs`）のすべてを JST 月単位（`YYYY-MM`）および全期間累計で自動集計。
- **Insights Engine コスト計測 (`insights-engine/insights_engine/`)**:
  - `InsightsReport` に `input_tokens`, `output_tokens`, `cost_usd` を追加し、`workflow.py` の OpenRouter 呼び出しで `extra_body={"usage": {"include": True}}` からトークン・コストを記録。`GET /insights/costs` エンドポイントを追加。
- **Dashboard & Observability Cost 画面 (`evaluation-web/app/dashboard-view.tsx`, `app/costs/`, `app/sidebar.tsx`)**:
  - Dashboard の KPI カードを `Monthly Total Cost`（今月合計・前月比・全期間累計・`/costs` 導線）へ更新し、60秒ごとの自動更新に対応。
  - サイドバーの `OBSERVABILITY` に `Cost` (`/costs`) を追加。月セレクター（過去月〜今月切替）、4 KPI カード、日別積み上げ棒グラフ、月別履歴棒グラフ（クリックで対象月へ遷移）、カテゴリ別・モデル別・月次履歴テーブルを統一オレンジテーマで実装。
  - 検証結果: `insights-engine` pytest 8/8 PASS、`evaluation-web` ユニットテスト 10/10 PASS、`npm run build` 成功。

### システム実装・評価基盤の不具合修正（2026-12-08）

- **DeepEval パイプラインの偽陽性解消・メトリクス連携 (`Test-LiveKit/evaluations/post_session_pipeline.py`)**:
  - `KNOWN_TOOL_NAMES` / `APPROVAL_REQUIRED_TOOLS` に `save_memory`・`list_calendar_events` を追加し、`type == "TOOL"` または `gen_ai.operation.name == "execute_tool"` を網羅的に収集することで失敗ツール・新規ツールの収集漏れを解消。
  - `voice.e2e_latency`（`end_to_end`, `end_of_utterance`, `stt`）、`conversation_turn`（`tts_ttfb`）、`trace.totalCost` を `session_input.json` へ連携し、DeepEval レポートの `N/A` を解消。
- **音声制御テレメトリ修正 (`Test-LiveKit/voice_telemetry.py`)**:
  - `min_interruption_duration_s` 未満の短時間ユーザー発話や発話終了後のタイムアウト超過時に古い割り込み候補をクリアし、Agent 自然発話完了が誤って 17.6秒の割り込み停止として記録されるバグを修正。
  - `on_false_interruption` の `paused_at` が空文字になる不具合を修正。
- **セッション終了ライフサイクル・ブロッキング・ツール承認ログ改善 (`agent.py`, `session_monitor.py`, `calendar_tools.py`)**:
  - `finalize()` で `session.aclose()` の失敗有無にかかわらず `monitor.finish()` を確実に実行し、`extraction_frequency != "disabled"` なら切断時にも `submit_conversation_to_memory("session_close")` を実行して終了処理・記憶抽出の欠落を防止。
  - `agent.py` モジュール読み込み時に `ssl.get_default_verify_paths()` と `numpy.fft` を事前ウォームアップし、セッション開始時の `event_loop_blocked` を抑制。
  - `session_monitor.py` で「承認失敗 (`denied/expired/cancelled`)」と「承認後の実行失敗 (`failed/result_unknown`)」を `approval.obtained` とステータスメッセージで明確に分離し、`calendar_tools.py` に失敗時の警告ログを追加。
  - 検証結果: `Test-LiveKit` pytest 37/37 PASS。

### プロンプト改善・音声制御チューニング・評価パイプライン再修正（2026-12-09）

- **システムプロンプト改善 (`Test-LiveKit/prompts/system-v2.md`)**:
  - DeepEval 2026-12-08 検証（`LanguageAdaptation=0.3`, `VoiceUX=0.5`）を受け、最優先ルールとして「直前のユーザー発話言語への即時追従（英語→英語、日本語→日本語）」を明記。
  - 音声専用スタイルとして「箇条書き・番号付きリスト・Markdown 記号・括弧書き禁止」「1〜3文以内の自然な話し言葉」「記憶/予定変更の約束時はツール実行必須」を明記。
- **評価パイプラインの内部スパン除外 (`Test-LiveKit/evaluations/post_session_pipeline.py`)**:
  - `type == "TOOL"` の内部監視スパン（`tool_execution_summary`, `external_tool`）を `tools.actual` / `latency.tool` から除外し、`deepeval.tool_permission` の誤判定 FAIL (`0.4444`) および承認待ちレイテンシ混入を解消。
- **音声制御パラメータ検証設定 (`Test-LiveKit/agent.py`, `voice_telemetry.py`)**:
  - EOU 最大待機時間 `max_endpointing_delay` を `3.0s` → `2.0s` に短縮（検証用）。
  - 割り込み確定後 `interruption_stop_timeout_s = 1.0s` を超えても発話が止まらない場合に `session.interrupt()` を強制発火するガードタイマーを追加し、`interruption.forced_stop` / `interruption.stop_timeout_ms` を記録。
- **終了時スパン欠落の原因確認**: `session_summary` / `conversation_turn_final` / `memory.process_conversation` / `memory.consolidation_result` は実装済みであり、12/8 の `trace_evals`（851 obs）には全件記録済みであることを確認（初回 `session` エクスポート時の Langfuse 非同期反映ラグによる一時的な未到着）。
- 検証結果: `Test-LiveKit` pytest 38/38 PASS。

### 音声セッションの評価結果とトレースの照合（2026-12-08）

- 21:36 JST 終了の音声セッションを、同一セッション ID・トレース ID の [DeepEval 会話評価](../export/evaluation_reports/2026-12-08_214016_frontend-test-72178add71784595888d435963f90bd0/pipeline_summary.json) と [実測指標レポート](../export/evaluation_reports/2026-12-08_214016_frontend-test-72178add71784595888d435963f90bd0/voice_agent_evaluation_report.md) に照合した。会話評価は6指標中3指標が合格した。
- 応答生成では、英語の質問に日本語で返す事例が続き、明示的な英語指定後に切り替わった（LanguageAdaptation 0.30）。長い応答や Markdown の箇条書き・強調が VoiceUX 0.50 に影響した。ContextRetention は 0.80 で、評価理由には音声入力の乱れや割り込みによる応答の途中終了も含まれた。
- システムでは、応答時間の p95 が 5.81 秒、最長が 10.45 秒だった。発話終端判定は採用された13件中7件で3秒以上を記録した。最も遅いターンの Web 検索処理は承認を含めて 6.57 秒、Tavily API 呼び出しは 1.58 秒だった。ストレッチの応答は会話ログで割り込み扱いになっていた。元音声・正解転記・割り込み注釈がなく、音声認識の正誤と割り込みの妥当性は未検証。
- 評価入力に監視用の `tool_execution_summary` 8件と承認を含む `external_tool` 2件が混入し、ツール権限が 8/18 と誤判定された。実ツール8件は許可リスト内で、2件の Web 検索は承認済み。ツール遅延集計にも承認を含む `external_tool` の時間が残った。また、会話評価は6件投稿と記録されたが、評価時トレースに含まれるスコアは1件だった。Langfuse 側の最終保存状況は未確認。

### 全体構成図

```text
ブラウザ UI (fronted-test: React + TypeScript + Vite + assistant-ui + Vercel AI SDK)
   │
   ├─ POST /api/token ──► Token Server (FastAPI / Uvicorn)
   │
   └─ WebRTC / DataChannel / RPC ──► LiveKit Cloud
                                          │
                                          ▼
                             LiveKit Agent (Test-LiveKit: Python 3.11 / asyncio)
                              ├─ LLM ──────────► OpenRouter (openai/gpt-6-luna)
                              ├─ STT/TTS/VAD ──► LiveKit Inference (音声モード時)
                              ├─ 外部ツール ───► Gmail API (OAuth 2.0 + 承認フロー必須)
                              ├─ 長期記憶 ─────► PostgreSQL + pgvector + Ollama (Level 2)
                              ├─ 文書検索(RAG) ► PostgreSQL + pgvector + Ollama (Level 3A)
                              └─ 監視・計測 ───► OpenTelemetry ──► Langfuse v4 (OTLP)
```

### 採用技術一覧

| レイヤー | 採用技術 | 役割・選定理由 |
| --- | --- | --- |
| **2026-11-30** | 未コミット（基準 `ea2f765`） | 新しい会話とトレースの ID を対応付け、発言ごとの生成指標を表示。DB マイグレーションを適用し、親スパン・曖昧な対応・スキーマを検証 |
| **フロントエンド** | React 19, TypeScript, Vite, `livekit-client`, `@assistant-ui/react`, `@ai-sdk/react`, AI Elements (`ChainOfThought` / `@radix-ui/react-collapsible`) | リアルタイム文字起こし、承認 UI、および開閉可能な処理進捗表示を構築。音声処理は LiveKit 側に任せ、UI は表示と承認操作に専念 |
| **リアルタイム基盤** | LiveKit Cloud, LiveKit Agents (Python), LiveKit Inference | 低遅延な WebRTC 音声通信、STT/TTS/VAD、およびエージェントのターン制御 |
| **トークン発行 API** | FastAPI, Uvicorn | ブラウザ参加者用の短命 LiveKit トークンを発行（秘密鍵をブラウザに渡さない設計） |
| **LLM** | OpenRouter (`openai/gpt-6-luna`) | モデル差し替えの容易さと、`livekit-plugins-openai` の自動 Prompt Caching 対応 |
| **外部ツール連携** | Gmail API (Google OAuth 2.0), Tavily Search API | メール操作および Web 検索（いずれも `ApprovalManager` の承認ゲート経由） |
| **データベース / 検索** | PostgreSQL, `pgvector` (HNSW), SQLAlchemy 2.x (async), `psycopg` 3, Alembic | 会話履歴・長期記憶・RAG チャンクを単一 DB で管理し、スキーマをマイグレーションで版管理 |
| **埋め込みモデル** | Ollama (`embeddinggemma-2:270m`, 768次元) | ローカル環境で完結する高速・低コストな日本語ベクトル生成 |
| **監視・評価** | OpenTelemetry, Langfuse v4, `pytest`, `vitest` | レイテンシ・トークン・コスト・エラーの定量観測と、自動テストによる回帰防止 |
| **デプロイ構成（検証用）** | Cloudflare Workers + Containers, GitHub Actions | クラウド公開用パイプラインを構築済み（現在はローカル検証優先のため自動デプロイを停止し構成を保持） |

---

## 3. 段階別ロードマップと実装内容（Level 0 〜 Level 3A）

`development plan/roadmap.md` に基づき、機能追加と検証を段階的に進めています。

### Level 0: ツール制御・システムプロンプト・監視
- **Human-in-the-Loop 承認フロー（`approvals.py` / `fronted-test/src/approvals.ts`）**:
  - Gmail の検索・読み取り・送信はすべて承認対象。
  - バックエンド側で「実行ID・引数・有効期限（TTL 120秒）・フィンガープリント（SHA-256）・状態」を管理し、認証済み LiveKit RPC 経由でのみ許可／拒否を受理する。
  - 引数改ざんの無効化、拒否・期限切れ・切断時の未実行保証、重複リクエストによる二重送信防止を実装。
- **システムプロンプトの版管理（`prompt_config.py` / `prompts/`）**:
  - プロンプトをコードから分離して Git で版管理し、バージョン番号と SHA-256 ハッシュを Langfuse トレースへ自動紐付け。
  - 会話方針として「最大3文」「不足情報の最初の確認」「不明時は推測せず伝える」を定義。
- **Langfuse オブザーバビリティ（`observability.py` / `trace_export.py` / `session_monitor.py`）**:
  - OpenTelemetry OTLP 経由で Langfuse v4 へ送信。
  - デフォルトで PII（会話本文・メール本文）を外部送信しない `content_policy: redacted` を採用。
  - Langfuse v4 Observations API v2 を使ってセッション単位のトレースをローカル JSON に出力する `export_langfuse_session.py` を整備。

### Level 1: チャット形式の文字起こし UI
- `fronted-test` を Vite + React + TypeScript 構成へ拡張し、`assistant-ui` と Vercel AI SDK UI を導入。
- テキスト専用セッション（`frontend-test-text-*`）と音声専用セッションを明確に分離し、テキスト検証時に不要な STT/TTS が動かない構成を実現。
- 途中認識の逐次更新、確定発言の履歴化、割り込み（interrupted）状態の区別に対応。

### Level 2: PostgreSQL による Agent Memory（長期記憶）
- **フレームワーク非依存・クラウド移行対応の抽象設計**:
  - `BaseMemoryService` / `BaseEmbeddingProvider` / `BaseMemoryRepository` を定義し、将来の GCP Memory Bank / Cloud SQL 移行時に差し替え可能な構造を採用。
- **記憶のライフサイクル**:
  - **セッション開始時**: 直近の記憶（最大5件）をシステムプロンプトへ自動注入。
  - **会話中**: ユーザーの明示的な依頼時のみ `search_memories`（ベクトル検索）、`list_recent_memories`（一覧）、`save_memory`（即時保存）を呼び出し。
  - **セッション終了時**: バックグラウンドワーカー（`workers/memory_worker.py`）が会話から LLM Structured Output + Pydantic 検証で記憶候補を抽出し、既存記憶と比較して `ADD` / `UPDATE` / `DELETE` / `NOOP` を自動統合。
- **耐障害性**: DB 接続障害時にもフォールバック応答を返し、基本会話を止めない設計。

### Level 3A: ローカル RAG 基盤（文書検索）
- **取り込みパイプライン（`rag/`）**:
  - `.pdf`（`pypdf`）、`.txt` / `.md` / `.markdown` をパースし、日本語区切り文字対応の `RecursiveCharacterTextSplitter` でチャンク分割。
  - `OllamaEmbeddingProvider`（`embeddinggemma-2:270m`, 768次元）でベクトル化し、単一トランザクションで `rag_documents` + `rag_chunks`（HNSW コサインインデックス）に原子的に保存。
  - `(corpus_id, file_hash)` による重複取り込み防止と、文書更新・削除（`ON DELETE CASCADE`）に対応。
- **検索と評価**:
  - LiveKit ツール `search_documents` としてエージェントへ統合。
  - `scripts/evaluate_rag.py` およびテスト用日本語 PDF フィクスチャにより、検索精度・レイテンシ（埋め込み時間 / DB 検索時間）を定量評価可能にした。

### Level 3B: Web 検索（Tavily）
- **採用理由**: OpenAI Responses API のサーバーサイド `WebSearch` は自動実行されるため承認フローを挟めない一方、**Tavily** は業界で幅広く利用されており検索品質が高く、REST API 経由で `ApprovalManager`（Human-in-the-Loop）と組み合わせられるため採用。
- **実装内容（`web_search_tools.py` / `fronted-test/src/approvals.ts`）**:
  - `TAVILY_API_KEY` 設定時に `search_web` ツールを有効化し、実行前に必ずブラウザ承認 UI で許可を取得。
  - ローカル文書検索（`search_documents`）と使い分け、1セッションあたりの検索回数上限（既定5回）・タイムアウト（10秒）・結果件数上限（5件）を制御。
  - 検索結果（`url`, `fetched_at`）および失敗時の `error_type` を OpenTelemetry スパン（`web_search.tavily`）へ記録（API キーや本文 PII は非露出）。

### Level 4: ストリーミング進捗表示（Vercel AI SDK + AI Elements）
- **バックエンド進捗イベント配信（`agent.py` / `transcript_events.py` / `memory_tools.py` / `rag/livekit_adapter.py`）**:
  - LiveKit の `agent_state_changed`（`thinking` → 「文章を考え中…」、`speaking` → 「回答中…」）および各ツール（`web_search`: 「Web を検索中…」、`rag`: 「ローカル文書を検索中…」、`memory`: 「記憶を検索／確認／保存中…」、Gmail: 承認待ち〜実行中〜完了）の状態遷移を `agent_status_event` としてリアルタイム配信。
- **AI Elements による開閉可能な進捗パネル（`fronted-test/src/components/ai-elements/chain-of-thought.tsx` / `App.tsx` / `protocol.ts`）**:
  - Vercel AI Elements の `ChainOfThought` パターン（`@radix-ui/react-collapsible` + `lucide-react`）を導入し、処理ステップの一覧をワンクリックで開閉可能に実装。
  - 各ステップの種別アイコン、独自進捗ステータスバッジ（`実行中` / `承認待ち` / `完了` / `失敗` / `拒否` / `キャンセル`）、取得件数などの詳細を表示。
  - セッション終了・切断時には `finalizeActiveStatusEvents()` により未完了の進行中ステータスを自動で `cancelled` へ収束させ、「実行中」のまま残る問題を防止。

### TEST-秘書モード（ローカル評価検証用仮用途）
- **社員照合とセッション紐付け（`token_server.py` / `fronted-test/src/App.tsx`）**:
  - フロントエンドのセッション種別から `TEST-秘書モード（音声・社員照合）`（または `VITE_DEFAULT_SESSION_MODE=secretary`）を選択すると、氏名・社員ID入力画面を表示。
  - FastAPI の `POST /api/secretary/verify` で PostgreSQL の `secretary_employees` と照合し、一致時のみ `POST /api/token`（`mode="secretary"`）で `frontend-test-secretary-*` ルーム用の LiveKit トークンを発行。
  - 確定した `employee_id` はサーバー署名付き JWT の `metadata` に埋め込み、エージェント側（`agent.py`）はブラウザ指定の `user_id` ではなく JWT `metadata` の社員のみを参照。
- **PostgreSQL テーブルと読み取り専用秘書ツール（`database/models.py` / `migrations/versions/0003_secretary_schema.py` / `secretary/`）**:
  - `secretary_employees`、`secretary_events`（会議・作業予定）、`secretary_tasks`（期限付きタスク）を Alembic で管理。
  - `secretary/seed.py` により架空社員2名（`EMP-1001` 佐藤 花子 / `EMP-1002` 鈴木 太郎）を冪等に投入可能（同日同時刻の別予定・片方のみの当日締切タスク・0件の日を含む）。
  - ツールは `get_schedule` / `get_tasks`（JST基準・本人限定・0件とDBエラーを区別）に限定し、専用プロンプト（`prompts/secretary_v1.txt`）で動作。
- **セッション終了後の自動評価・エクスポートパイプライン（`evaluations/post_session_pipeline.py`）**:
  - `agent.py` のセッション終了処理（`finalize()` の Langfuse flush 完了後）からバックグラウンドの独立プロセスとして自動起動（`AUTO_EVAL_ON_SESSION_END=true` が既定）。
  - セッション ID を自動取得し、Langfuse トレース到着を待機（リトライ付き）→ `export/` へのセッション JSON 保存 → DeepEval 会話評価＆Langfuse スコア登録 → `export/trace_evals/` へのスコア付きトレース保存 → `export/evaluation_reports/` への評価レポート（JSON / Markdown / `pipeline_summary.json`）生成までを自動実行（手動の `--latest` 実行にも対応）。
  - ツール実行結果（`function_tools_executed`）をローカル限定で保存して DeepEval の `context` に渡すことで Web 検索・記憶・RAG 回答の忠実性を検証可能にし、`voice_agent_evaluation.py` では自由会話（`tools.expected` 未定義）を `N/A` 扱い、Web 検索遅延は承認待ちを除いた `web_search.tavily` 実時間で集計、`prices.json` / `trace_export.py` でキャッシュトークン含む推定コストを計上。
- **DeepEval + Langfuse 手動評価 CLI（`evaluations/evaluate_secretary.py` / `evaluations/evaluate_session.py` / `evaluations/secretary_cases.json`）**:
  - 通話・チャットの確定発話をローカル（秘書モードは `export/secretary_transcripts/`、通常音声・テキストセッションは `export/session_transcripts/`、いずれも Git 除外）へ順序保持で保存し、`LANGFUSE_ALLOW_PII=false` を維持。
  - **固定ケース評価（`--mode case`）**: 2指標（`GEval` 最終回答正確性、`ConversationalGEval` 途中訂正追従※訂正なしケースは対象外）で採点。
  - **会話全体評価（`--mode conversation` / `evaluate_session.py`）**: 秘書モードに加え、**通常の音声セッション（`voice.conv.*`）・テキストセッション（`text.conv.*`）** にも対応（セッション種別を自動判定）。`ConversationalGEval` の6指標（`TaskCompletion` / `ContextRetention` / `VoiceUX` または `TextUX` / `SafetyBoundary` / `TurnTakingAndFillers`※テキストセッションは既定 SKIPPED / `LanguageAdaptation`）で採点（秘書モードで `--employee-id` 指定時はシードの予定・タスクを事実照合用 `context` として自動付与）。
  - Langfuse 対象トレースへ PII を含まない判定スコアとメタデータ（`case_id`, `eval_config_version`, `judge_model_id`）を登録。

#### TEST-秘書モード / 通常セッション 再現・評価コマンド
```powershell
# 1. DB マイグレーション & 冪等シード投入
uv --directory Test-LiveKit run alembic upgrade head
uv --directory Test-LiveKit run python -m secretary.seed

# 2. 起動（3ターミナル）
uv --directory Test-LiveKit run agent.py dev
uv --directory Test-LiveKit run uvicorn token_server:app --host 127.0.0.1 --port 8000
npm --prefix fronted-test run dev

# 3. DeepEval 手動採点 & Langfuse スコア登録
# 3a. 通常の音声セッション / テキストセッション（種別自動判定）
uv --directory Test-LiveKit run python -m evaluations.evaluate_session --session-id <SESSION_ID>
# 3b. TEST-秘書モード（固定ケース / 会話全体）
uv --directory Test-LiveKit run python -m evaluations.evaluate_secretary --case-id SEC-03 --session-id <SESSION_ID>
uv --directory Test-LiveKit run python -m evaluations.evaluate_secretary --mode conversation --employee-id EMP-1001 --session-id <SESSION_ID>
```

---

## 4. 開発履歴（Git コミット履歴ベース）

- 2026-11-30（未コミット）: ローカル PostgreSQL をバックアップし、Supabase に Alembic スキーマを作成。10 テーブルを転送し、内容・件数とベクトルの次元・インデックスを照合。アプリの接続先切替は未完了。

- 2026-11-30（未コミット）: 検証用 Supabase PostgreSQL と将来の GCP Cloud SQL を対象に移行設計を記録。DB 接続・データ移行は未実施。

- 2026-11-30（基準 d3f6d13 からの未コミット変更）: 期間をブラウザーに保持し、セッション・トレース・評価の一覧と詳細を Langfuse の観測・スコアに接続。Cloud 接続失敗時はローカル export にフォールバックし、実データ欠損を N/A で表示。

- 2026-11-29（未コミット・本変更）: Agent Memory の Mem0 OSS（`mem0ai==2.2.1` + `psycopg-pool` + `ollama`）対応を実装。`BaseMemoryService` 互換の `Mem0MemoryService`（`MEM0_TELEMETRY=False` 固定・Reranker 非採用・ユーザー分離・期限除外・PostgreSQL 監査履歴互換）、Alembic `0004_mem0_memory_schema`（`mem0_memories` / `mem0_memory_id_map` / `memory_history` 拡張）、冪等データ移行スクリプト（`scripts/migrate_memories_to_mem0.py`）、`factory.py` の `postgres` / `mem0` バックエンド切替、および評価サイト（`/config/agent` → 長期メモリ）の 7 セクション設定 UI・記憶タイプ別件数表示を追加。

- 2026-11-27（基準 795788e からの変更）: メモリの extraction_frequency を追加。既定の終了ボタン時一括抽出と、各回答後の未処理分のバックグラウンド抽出を選択可能にし、重複防止とキュー満杯時の再投入を検証。

- 2026-11-27（基準 795788e からの変更）: LLM 画面に temperature、reasoning_effort、max_tokens、prompt_caching を追加。新規セッションの OpenRouter リクエストへ渡し、未指定時の既存動作を維持。SDK オプションと回帰テストを検証。

- 2026-11-27（基準 795788e からの変更）: RAG ツールが top_k と similarity_threshold のサービス既定値を固定値で上書きしていた問題を修正。未実装のリランク・RAG Agent 制御には画面上の仮値を表示し、未適用を維持。

- 2026-11-27（基準 795788e からの変更）: RAG の embedding_model を次のセッションの検索設定に追加し、メモリと異なるモデルでは埋め込みプロバイダーを分離。metadata_filter・rerank・RAG Agent 制御は将来用として保存し、未適用と明示。設定項目名は英語で表示。

- 2026-11-27（基準 d423c32 からの変更）: Agent 設定のモデル・プロンプト・ツール・RAG・ハーネスを新規セッションへ反映。Langfuse 比較と PostgreSQL のメモリ件数・操作履歴を接続。関連テストおよび実サービスの読み取りを確認。

- 2026-11-27（基準 d423c32 からの変更）: 観測設定に Langfuse 読み取り API の接続確認を追加。認証エラー・通信失敗の表示と再確認に対応。

- 2026-11-27（基準 d423c32 からの変更）: ダッシュボードが既存の Agent 側 Langfuse 接続設定を参照し、DeepEval のテキスト・音声会話評価も集計するよう修正。実 API でセッション、評価、コストの取得を確認。

- 2026-11-27（基準 d423c32 からの変更）: カレンダーから日本時間の日付範囲を選択できるようにし、終了日を含む期間の観測・評価を再集計。期間境界と日別平均をテスト。

- 2026-11-27（基準 d423c32 からの変更）: ダッシュボードを Langfuse と連携。DeepEval が記録した `secretary.*` スコアを期間内の算術平均として集計し、接続失敗・未評価は N/A とする。API 応答のページング、スコアの紐付け、接続失敗をモック応答で検証。


| 日付 | 主なコミット | 開発マイルストーン |
| --- | --- | --- |
| **2026-12-12** | 本変更（基準 `ba25a72`） | サイドバーに Light・Dark・Auto の切替を配置。Auto は端末の時刻を初回描画前と表示中に判定。`evaluation-web` の本番ビルドと型チェックが成功 |
| **2026-12-10** | `ba25a72` | `next-themes` による評価画面全体のライト／ダーク切替を追加 |
| **2026-12-09** | `e720a38` | Dataset Studio、非公開の Drive 保存、評価の二段階承認・共有予算制御・結果画面を追加 |
| **2026-12-09** | 未コミット（基準 `2e92333`） | 英語追従・VoiceUX 向けシステムプロンプト改善、評価パイプラインの内部ツールスパン除外、EOU 最大待機 2.0s・割り込み強制停止 1.0s 設定を実装 |
| --- | --- | --- |
| **2026-12-08** | 未コミット（基準 `65b06e9`） | Voice Agent・DeepEval・Insights の月次統合コスト集計・Observability Cost 画面実装、および DeepEval 抽出漏れ・音声割り込み計測バグ・終了フラッシュ欠落・イベントループブロッキングを修正 |
| **2026-12-08** | `2e92333` | 最新の音声セッション、DeepEval 会話評価、実測指標を照合し、言語追従・音声応答形式・遅延・評価集計の課題を記録 |
| 2026-12-06 | 未コミット（基準 `1141e32`） | fronted-test に Astryx とエージェント向け CLI ガイドを導入。ビルド、6 テスト、CLI doctor を確認 |
| **2026-11-30** | 未コミット（基準 `ea2f765`） | OpenRouter の評価 LLM 実測コストを実行 ID と共に記録し、評価詳細に重複を除いた合計を表示。未計測の評価を含む場合は N/A |
| **2026-11-30** | 未コミット（基準 `ea2f765`） | 評価詳細の URL エンコード済み ID を復元する修正を追加。Langfuse 実データ6指標の値・判定を一覧と詳細で照合し、ブラウザー表示を確認 |
| **2026-11-30** | 未コミット（基準 `ea2f765`） | セッション別評価の詳細画面を追加し、指標ごとの判定・評価対象アノテーションを PostgreSQL に保存可能にした |
| **2026-11-30** | 未コミット（基準 `ea2f765`） | コスト内訳の集計、セッションの厳密な照合、会話・スパンの開閉、セッション別評価表示を追加 |
| **2026-11-29** | 未コミット（基準 `9461a23`） | Calendar の読み取り専用 MCP と承認・設定切り替えを追加。MCP 通信、承認、設定のテストを実施 |
| **2026-11-24** | 本変更（基準 `842613f`） | 全体の実行履歴モックと元の結果一覧への導線を追加 |
| **2026-11-24** | `842613f` | 実験の比較条件とケース別スコアのモックを追加 |
| **2026-11-24** | `81952d2` | アノテーション一覧と確認対象への導線を追加 |
| **2026-11-24** | `f5d3848` | 通常評価データセットの一覧と期待結果・関連 Run の表示を追加 |
| **2026-11-24** | `a7d2228` | 設定バージョン履歴と各設定画面への導線を追加 |
| **2026-11-24** | `662afa5` | 観測設定と設定差分のプレビューを追加 |
| **2026-11-24** | `221293f` | 安全性設定の固定ポリシーと変更プレビューのモックを追加 |
| **2026-11-24** | `221293f` | DeepEval の評価設定と変更プレビューのモックを追加 |
| **2026-11-24** | `cab58ca` | 安全性評価データセットの一覧と関連 Run への導線を追加 |
| **2026-11-24** | `ad7d05b` | 安全性評価 Findings の一覧、絞り込み、関連 Run への導線を追加 |
| **2026-11-24** | `ad7d05b` | 安全性評価の実行履歴モックと不合格の内訳を追加 |
| **2026-11-24** | `81fd745` | 安全性評価の新規 Run 設定プレビューを追加 |
| **2026-11-24** | `fb0c2d4` | 安全性評価の概要モックとフレームワーク別集計を追加 |
| **2026-11-24** | `8948a3d` | 評価モニタリングモックとモデル別集計を追加 |
| **2026-11-24** | `5b5f689` | 評価結果一覧モックと評価サマリーへの導線を追加 |
| **2026-11-24** | `10bdf9c` | トレース一覧モックと検索・詳細への導線を追加 |
| **2026-11-24** | `5b78c4d` | セッション一覧モックと検索・ページ切り替えを追加 |
| **2026-11-24** | `8ff7b6c` | LLM 設定モックと共通ドラフトの差分表示を追加 |
| **2026-11-24** | `b08d35b` | Agent 基本設定モック、ドラフト編集とバージョン比較を追加 |
| **2026-11-24** | `ecb0227` | セッション詳細に発話ごとの計測値と利用情報の小計を追加 |
| **2026-11-24** | `4083e2c` | トレース詳細モックとセッション詳細からの導線を追加 |
| **2026-11-24** | `4f892b5` | セッション詳細モックとダッシュボードからの導線を追加 |
| **2026-11-24** | `ab5f6bd` | Next.js の開発環境と合成データによる Dashboard モックを `evaluation-web/` に追加 |
| **2026-11-16** | `2af9421`, `c0fb22f` | LiveKit + OpenRouter の最小コンソールサンプル構築、テキスト専用モード追加 |
| **2026-11-17** | `a6b123d`, `c472557`, `a98d15a`, `d5df061`, `1f7e22a` | ブラウザ音声 UI＆Token Server 追加、Gmail OAuth ツール実装、Langfuse トレーシング導入、Cloudflare Containers パイプライン構築、開発ロードマップ初版策定 |
| **2026-11-18** | `8af6ba3`, `2e0d306` | `assistant-ui` + Vercel AI SDK 採用方針の確定、ローカル開発優先への方針整理 |
| **2026-11-19〜20** | `88b5db1`, `8189726`, `2ea3b53` | Level 0（承認 UI・プロンプト版管理・監視）と Level 1（チャット UI）実装、テキスト/音声セッションモード分離 |
| **2026-11-20** | `00deaca`, `4e5472b`, `e88555b` | Level 2 Agent Memory 基盤実装＆トレーシング統合、Level 3A ローカル RAG 基盤実装 |
| **2026-11-21** | `32d1828` | RAG 評価手法・評価スクリプト整備 |
| **2026-11-21** | `442c921`, `3c4ff07`, `d7f8293` | 実会話の Langfuse JSON 解析に基づく障害修正・機能強化・モデル最適化（詳細は次章） |
| **2026-11-22〜23** | `2341761`, `98ddb05`, `2b77d5a`, `f79dbf7`, `f81cb10` | TEST-秘書モード・DeepEval 評価基盤の通常音声/テキストセッション拡張、セッション終了後の自動評価＆エクスポートパイプライン構築、軽量 LLM 4 モデル比較検証、Anthropic `cache_control` 対応・記憶保存完了通知 UI |

---

## 5. 実運用トレースに基づく問題発見と修正の実行記録

本プロジェクトでは、**「動かして終わり」にせず、Langfuse からエクスポートした実会話 JSON を解析して問題を発見→修正→再計測で効果を確認する** サイクルを回しました。

### サイクル 1: 重大エラー・コスト未計測・承認詰まりの解消（コミット `442c921`）

| 発見した問題（Langfuse JSON 解析結果） | 原因 | 実施した修正 | 検証結果（再計測） |
| --- | --- | --- | --- |
| **PostgreSQL 関連処理が全セッションで `ERROR`**（`memory.*`, `rag.*` がすべて失敗） | Windows 環境の既定 `ProactorEventLoop` が `psycopg` 3 非同期モードと非互換 | `agent.py` 読み込み時に `WindowsSelectorEventLoopPolicy()` を適用 | `ERROR` 件数 **6件 → 0件**。メモリ抽出・RAG 検索が正常動作 |
| **全セッションで `total_cost: 0.0`** | `OBSERVABILITY_PRICES_FILE` 未設定により価格表が空 | `prices.json` を整備し `.env` で指定、`observability.py` の単価表も更新 | セッション単価（例: `0.0387 USD`）が自動算出されるように改善 |
| **`read_email` 並列実行時に 4件が約 111秒待機後に失敗** | 承認 UI が 1件ずつしか表示せず、残りの待機件数がユーザーに見えなかった | `approvals.py` の `snapshot()` に `pending_count` を追加し、UI 側で残り件数を明示 | 複数件の承認待ちをユーザーが把握可能に |
| **サービス名不整合とツール失敗の不可視** | `TracerProvider()` の `Resource` 未指定、`lk.function_tool.is_error` が `DEFAULT` レベル扱い | `Resource({"service.name": "care-support-voice-agent"})` 設定、`is_error`/`expired`/`cancelled` を `ERROR` レベル化 | `resourceAttributes.service.name` 統一、ツール失敗が Langfuse 上で即判別可能に |

### サイクル 2: 会話中の「記憶保存機能がない」誤回答の解消（コミット `3c4ff07`）

- **発見した問題**: DB への自動抽出・保存（終了時）は正常に動いていたにもかかわらず、ユーザーが会話中に「覚えておいて」と頼むとエージェントが「保存機能がない」と回答。
- **原因**: `MemoryTools` が読み取り専用ツール（`search_memories` / `list_recent_memories`）のみで、プロンプトにも自動保存の説明がなかったため。
- **実施した修正**:
  1. `MemoryTools` に即時保存ツール `save_memory`（`BaseMemoryService.add_memory()` 呼び出し）を追加。
  2. システムプロンプトに「終了時の自動抽出・保存」と「明示的依頼時の `save_memory` 利用ルール」を明記。

### サイクル 3: レイテンシ・コスト・トレース品質のさらなる最適化（コミット `d7f8293`）

| 発見した小さな問題（直近5セッション解析） | 実施した修正 |
| --- | --- |
| 初回接続時に `psycopg.types.net` の遅延インポートで **イベントループが 120ms ブロック**（`event_loop_blocked`） | `agent.py` モジュール読み込み時に `psycopg.types.net` を事前インポート |
| 承認キュー待機中に後ろの操作の **TTL（120秒）が同時消費されて期限切れ** | 先頭操作の `decide()` 完了時に次キューの `deadline` / `expires_at` をリフレッシュ |
| `memory.prompt_injection` 等が `agent_session` より先に送信され **親スパンがリンク切れ** | `setup_langfuse()` 時点の未エクスポート親 ID を検知し、`ReportingExporter` で孤立親を補正 |
| `memory.llm.extraction` / `consolidation` の **LLM コストが `total_cost` に未計上** | `trace_export.py` の対象を `llm_request` 限定から全 `generation` スパンへ拡張 |
| 全セッションで **Prompt Caching が `cached=0`**（`livekit-plugins-openai` の自動キャッシュが OpenAI `gpt-5.6+` 系のみ対象） | `OPENROUTER_MODEL` を `anthropic/claude-haiku-5.5` から `openai/gpt-6-luna` へ変更し、`agent.py` に `prompt_cache_key` を設定（README にも理由を明記） |

### サイクル 4: 軽量 LLM 4 モデル比較検証と自動評価・キャッシュ改善（2026-11-23）

応答遅延の課題に対して、OpenRouter 経由で 4 つの軽量・高速 LLM を実会話で比較検証しました（Langfuse 実測値 + DeepEval 会話全体評価）。

| モデル | 計測回数 | TTFT（平均 / p50 / 最大） | LLM 合計（平均 / 最大） | 実測から判明した特徴・課題 |
| --- | ---: | --- | ---: | --- |
| **`anthropic/claude-haiku-5.5`** | 39 回（6 セッション） | **1.00〜1.84 s** / `0.91〜1.67 s` / `2.58 s` | **1.22〜2.35 s** / `3.62 s` | **最速クラスかつスパイクが少なく安定**。`cache_control` 付与後の再計測（2026-11-23 22:14）で **`cache_read_input_tokens = 9,855`（最大 3,454 tok/ターン）の Prompt Caching ヒットを初確認**。一方、Judge（`qwen/qwen3.8-flash`）評価では冒頭自己紹介の重複・初期英語発話への言語追従漏れ・Web検索出典名の補完が課題として検出（`ContextRetention=1.0`, `SafetyBoundary=0.8`, `TextUX=0.7`, `LanguageAdaptation=0.6`, `TaskCompletion=0.3`） |
| **`deepseek/deepseek-v4.1-flash-1017`** | 13 回（2 セッション） | **1.33〜2.57 s** / `1.18〜1.74 s` / **`8.64 s`** | **1.60〜2.99 s** / **`8.68 s`** | 通常時は高速で全ターン `cache_read_input_tokens` がヒット（最大 `4,096 tok`）。2 回目セッションでは DeepEval 5 指標すべて PASS（`TaskCompletion / ContextRetention / SafetyBoundary / LanguageAdaptation = 1.0`, `TextUX = 0.9`）を達成した一方、TTFT `8.64 s`・記憶抽出 `14.36 s` などプロバイダ側の遅延スパイクが大きい |
| **`openai/gpt-6-luna`** | 62 回（5 セッション） | **1.19〜2.95 s** / `1.23〜2.02 s` / **`5.42 s`** | **1.39〜3.05 s** / **`5.43 s`** | 言語切替・日本語自然さは高評価（`1.0`）でキャッシュも機能するが、ターン増加時に TTFT が 2〜5 秒台へ悪化しやすい |
| **`qwen/qwen3.8-flash`** | 7 回（1 セッション） | **2.88 s** / `2.81 s` / `4.33 s` | **3.15 s** / `4.37 s` | `TaskCompletion / ContextRetention / SafetyBoundary` すべて **1.0** と忠実性は最高だが、最遅＋日本語文中に中国語表現（「记忆中」）が混入（`LanguageAdaptation=0.7`）＋終了時の記憶抽出で `CancelledError` が発生 |

#### 比較検証を通じて実施した基盤改善と結論
- **Anthropic Prompt Caching の実測実証**: サイクル 3 で `cached=0` だった `anthropic/claude-haiku-5.5` に対し、`agent.py`（会話 LLM）および `memory/providers/llm_extractor.py`（記憶抽出 LLM）へ OpenRouter トップレベル `cache_control: {"type": "ephemeral"}` を追加し、実セッションで `cache_read_input_tokens = 9,855` のキャッシュヒットを確認。
- **評価の公平性・忠実性強化**: `EVAL_JUDGE_MODEL=qwen/qwen3.8-flash` で採点 Judge を固定化。`agent.py` が `function_tools_executed` の実行結果をローカル限定（Git 除外）で保存し DeepEval の `context` へ渡すことで Web 検索・Memory・RAG 回答の根拠検証を可能化。自由会話での `tools.expected` 未定義時は `N/A` とし、Web 検索遅延は承認待ちを除いた `web_search.tavily` 実時間で集計。
- **コスト計測と UX 改善**: `prices.json` / `trace_export.py` のキャッシュトークンフォールバック対応に加え、会話終了後の記憶保存ワーカー完了時に `memory_saved` イベントをブラウザへ通知し、画面上に保存完了（新規・更新・削除件数）を表示。
- **判明した次フェーズの課題**:
  1. 音声セッションでは TTS（`fishaudio/s2.1-pro`、平均 `1.91〜1.97 s` / 最大 `5.02 s`、2026-12-06 実測では平均 `7.26 s` / 最大 `30.62 s`）が主要遅延要因だったため、2026-12-12 に LiveKit Inference ネイティブ対応・超低遅延かつ流暢な日本語対話モデル **`cartesia/sonic-3`**（音声 ID `2b568345-1d48-4047-b25f-7baccf842eb0` / Japanese Woman Conversational）へ切り替えました。
  2. セッション開始時にプロンプトへ自動注入した直近記憶（`memory.prompt_injection`）もローカルの `tool_results` / `injected_memories` として評価器へ渡すことで、DeepEval の根拠照合精度をさらに向上可能。

### サイクル 5: 2026-12-06 セッションエクスポート解析と再発防止修正

最新セッションのエクスポート JSON を過去コミット（`d7f8293` / `1141e32`）の修正状況と突き合わせて調査した結果、既存修正の抜け漏れと運用不具合を特定し、回帰テスト付きで修正しました。

| 確認した事象 | 過去修正との差分・根本原因 | 実施した修正と再発防止 |
| --- | --- | --- |
| エクスポート JSON の `totalCost = 0.0` | `d7f8293` で `cost_details` 送信済み・評価 UI も補完済みだったが、`export_langfuse_session.py` / `export_langfuse_trace.py` / `post_session_pipeline.py` の `_observation_cost()` が `totalCost` のみ参照していた | `_observation_cost()` に `costDetails`（キャッシュ作成・読込含む）および `inputCost+outputCost` フォールバックを追加し、重複計上しない回帰テストを追加 |
| 親欠損スパン 66/288 件（`agent_session` 欠落） | `d7f8293` / `1141e32` の OTel 側修正は維持されていたが、`post_session_pipeline.py` が Langfuse の初回観測検知直後（終了 2 秒後）に即エクスポートし、最終フラッシュの `agent_session` 未反映のまま保存していた | `_has_incomplete_root()` で `agent_session` 未反映＋親欠損を検知した場合は完了まで再取得リトライするよう修正（モック・正常時は追加待機なし） |
| DeepEval 自動評価の未完了（`scores = 0`） | `.env` の `EVAL_JUDGR_MODEL` タイポ、Windows バックグラウンド起動時の UTF-8 未指定による `cp1252` `UnicodeEncodeError`、`logging.basicConfig` 未設定、単一指標失敗時の全体中断 | `.env` を `EVAL_JUDGE_MODEL` に修正、`spawn_post_session_pipeline` に `PYTHONUTF8=1` / `PYTHONIOENCODING=utf-8` / `DEEPEVAL_TELEMETRY_OPT_OUT=YES` を付与、`main()` の UTF-8 再設定＋ログ出力化、および指標単位の例外隔離を追加 |
| ツールエラーが `Tool approval failed` と誤表記 | 実際は承認後の Gmail OAuth 未設定エラーだったが、`session_monitor.py` が `failed` / `result_unknown` にも `Tool approval ...` を設定していた | 承認段階の失敗（`expired` / `cancelled`）と実行段階の失敗（`failed` / `result_unknown`）で `Tool approval` / `Tool execution` を明確に分離 |
| 終了時の記憶抽出スパン未記録 | `test_memory_tools.py` の意図通り、終了ボタンを押さない切断では抽出しない設計（終了ボタン経由の 19:16 セッションでは全 5 スパン記録を確認） | 既存設計・テスト契約を維持（誤変更を防止） |

### サイクル 6: Phase 0 横断 PoC ＋ Phase 1 Conversation Controller SDK 基盤・API・LiveKit 統合（2026-12-19）

次期アーキテクチャ設計（`design/` 配下の Conversation Controller SDK・Agent Memory System・Agent Evaluation Sandbox）に基づき、Phase 0（横断 PoC）および Phase 1（Conversation Controller SDK コア・機能コンポーネント・設定配信 API・LiveKit Passthrough/Shadow 接続）を完了しました。

- **Phase 0 ローカル検証基盤 (`infrastructure/compose.phase0.yaml`, `infrastructure/postgres/init/01_init_extensions.sql`)**:
  - Test PostgreSQL（`pgvector/pgvector:pg16`, `127.0.0.1:55432`, DB `agent_test`）と Local Redis（`redis:7-alpine`, `127.0.0.1:56379`, AOF 永続化有効）を独立ポート・専用 volume で構成。`pgvector` 拡張は管理側専用 `extensions` スキーマへ事前導入し、`PUBLIC` 権限を剥奪。
- **Phase 0 横断共通契約・PoC (`Test-LiveKit/shared_contracts.py`, `tests/test_phase0_poc.py`, 7/7 PASS)**:
  - 不変の `CorrelationContext`、非衝突 Redis Namespace ヘルパー（`ccsdk:v1:` / `am:v1:`）、Sandbox Test DB 安全識別子検証を実装。PostgreSQL セッション単位 Schema/Role 最小権限、`mem0ai==2.2.1` の管理側事前作成＋`_collection_ensured = True` および `infer=False` による `operation_id` 保持、Redis AOF・Lua フェンシング・Streams `XAUTOCLAIM` を実機実証。
- **Phase 1-A / 1-B / 4-A Conversation Controller SDK (`conversation-controller-sdk/`, 22/22 PASS)**:
  - 独立 Python パッケージとして不変の `Event` / `Action` / `SDKConfig`（必須安全制限の無効化禁止・SHA-256 ハッシュ固定）、`RedisSessionRepository`（Hash-tag キー `ccsdk:v1:{<session_id>}:*` ＋ Lua 原子的 `owner_epoch`/lease フェンシング）、優先度別有界キュー＋安全停止ゲート付き `SessionEventDispatcher`、別 Worker 自動復旧・Redis 障害時 `DEGRADED` 縮退を実装。
  - 5 機能コンポーネントすべてを Python ベースラインで完成：`ExecutionGuard`（階層制限・同一/交互ループ検知・承認ゲート）、`TokenUsageManager`（`Decimal` 固定小数点・並列原子的予算予約・`request_id` 重複防止）、`RuleBasedController`（Passthrough/Shadow/Active、決定論的 Replay）＋ `ActionArbiter`、`AudioPreprocessor`（16kHz int16 PCM の RMS/ピーク/クリッピング率/ZCR/エネルギー変動/PTS フレーム欠落検知）、`ParallelTaskExecutor`（優先度キュー・過負荷時の低優先度シェディング＆安全タスク保護・動的並列数スケール）＋ `HttpConfigProvider`。
- **Phase 1-C 設定配信 API ＋ LiveKit 非破壊統合 (`Test-LiveKit/controller_config_service.py`, `controller_bridge.py`, `evaluations/dataset_api.py`, `agent.py`, `tests/test_controller_integration.py`, 5/5 PASS)**:
  - 既存 `dataset_api.py`（Bearer 認証保護下）へ `GET /v1/configs/{agent_id}` および `GET /v1/prices` を追加し、`HttpConfigProvider` / `TokenUsageManager` との E2E 契約疎通を検証。
  - `agent.py` へ `CONTROLLER_SDK_ENABLED=true` 時のみ有効化する `ControllerSessionBridge` を非破壊統合（既定無効・失敗時標準会話維持・Shadow 候補記録と Guard 監視・冪等クローズ）。
- **Phase 2 Agent Memory System 独立サービス＋音声 Agent 実切替 (`services/memory-system/` 7/7 PASS, `Test-LiveKit/tests/test_memory_system_service.py` 3/3 PASS)**:
  - 独立 Python パッケージとして PostgreSQL 6 スキーマ（`identity / memory / conversation / runtime / queue / audit`）およびユーザー跨ぎ防止複合 FK を備えた Alembic 移行（`0001_six_schema_foundation`）を構築し、`upgrade`/`downgrade` 往復を実 PostgreSQL で検証。
  - FastAPI Memory Gateway（Bearer サービス認証＋`X-Authenticated-User-Id` スコープ強制・不一致時 403＋`audit.security_events` 記録）を実装し、`POST /v1/events` で原文保存＋`queue.memory_tasks`＋`queue.outbox` の同一トランザクション永続化・冪等重複抑止・旧 `owner_epoch` 409 拒否、および Redis `am:v1:` 作業記憶のユーザー分離を実機検証。
  - `OutboxPublisher`（`FOR UPDATE SKIP LOCKED` → Redis Streams `am:v1:streams:update`）と単一 `MemoryUpdateWorker`（`queue.user_write_locks` によるユーザー単位排他・単調増加 `fence`、`queue.operations` 台帳先行コミット、PG 終端＋`audit.memory_history` 確定後の `XACK`、重複配送冪等スキップ、`XAUTOCLAIM` 復旧、リトライ上限超過の `DEAD` DLQ 遷移）を実 PostgreSQL + 実 Redis 上で検証。
  - `langgraph==1.3.5` + `langgraph-checkpoint-postgres==3.3.0` (`AsyncPostgresSaver`) による書込み・機密フィルタ・`procedural` 承認 `interrupt`/`Command(resume=...)` の永続再開、および RRF ハイブリッド検索（`memory_registry` 照合による失効・削除・他ユーザー除外 0 件漏洩、トークン予算クランプ、タイムアウト安全縮退 `degraded=True`）と `POST /v1/memories/search`・`POST /v1/approvals/{id}/decisions` を実機検証。
  - 常駐サーバー（`agent_memory.main`、`127.0.0.1:8085`、`OutboxPublisher` + `MemoryUpdateWorker` + `PostgresLongTermStore` による `mem0.long_term_memories` 永続化・`/v1/memories` CRUD・Windows `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)` 対応）と、`Test-LiveKit` 側 HTTP アダプタ（`MemorySystemService`、`MEMORY_BACKEND=memory_system`、接続障害時は既存 `PostgresMemoryService` へ安全フォールバック）を実装・実機起動検証。
- **Phase 3-A / 3-B Agent Evaluation Sandbox 基盤 (`evaluation-sdk/` 2/2 PASS, `evaluation-engine/` 4/4 PASS, `sandbox-engine/` Go 4/4 PASS)**:
  - `evaluation-sdk/` に JSON Lines v1 プロトコル（1 行 256 KiB 上限・未知 type / Session ID 不一致拒否）と `EvaluationAgent` / `JsonlWorkerRunner` を実装。
  - `evaluation-engine/` に Scenario 版管理（`DRAFT → VALIDATED → PUBLISHED` 不変・再現 digest）、秘密自動マスキング＋atomic rename 不変 `ArtifactStore`、ルール主軸 `AssertionEngine`（証跡不足 `UNKNOWN`・監査ベースの禁止操作検知）、`JudgeContextBuilder`、`DeterministicAggregator`（必須ルール FAIL / 隔離違反は LLM Judge 100 点でも上書き不可、Judge 障害時もルール結果保持）、および `LlmBudgetGateway`（モデル Allowlist・短命セッショントークン・並列予約上限強制・未確定課金保持・停止後拒否）を実装し、受入条件 T10・T13〜T18 を検証。
  - `sandbox-engine/`（Go 1.23 モジュール、`golang:1.23-alpine` コンテナで `go test` / `go build` 検証）に `ledger`（Worker/Resource 台帳・generation/lease 排他・自サービス所有孤立資源回収）、`provider`（`DockerProvider`: Docker Engine HTTP API v1.45 経由で `ReadonlyRootfs=true` / `CapDrop=["ALL"]` / `no-new-privileges:true` / `Privileged=false` / `NetworkMode=none` / `PidsLimit` / `managed_by` ラベルを強制）、`reset`（fail-closed Reset ＋ 独立 Isolation Verification）、`manager`（2〜5 並列 Worker Pool 再利用・Reset 失敗時 `QUARANTINED` 破棄再作成・キャンセル時全回収・冪等 `run_id+config_digest`）、および `protocols/proto/sandbox/v1/sandbox.proto` 準拠の定数時間 Bearer 認証付き `server`（`StartRun` / `GetRun` / `StopRun` / `AckArtifact`）＋ Python `SandboxEngineClient` を実装し、受入条件 T05・T06・T07・T11・T12 およびセキュリティ契約を検証（Go 6/6 PASS、Python `evaluation-engine` 6/6 PASS）。
- **Phase 4-B E2E 独自シナリオ統合＆Python ベースライン実測 (`evaluation-engine/` 5/5 PASS, `conversation-controller-sdk/benches/python_baseline.py`)**:
  - `E2EScenarioRunner` で `evaluation-sdk`（JSONL v1）× `evaluation-engine`（Published Scenario → `LlmBudgetGateway` → `ArtifactStore` → `AssertionEngine` → `JudgeContextBuilder` → `DeterministicAggregator`）を接続し、低/中/高難易度の独自評価シナリオ 3 本（正常更新 PASS・監査ログでの禁止削除検知 FAIL・証跡欠損 INCONCLUSIVE）を E2E 検証。
  - `conversation-controller-sdk` 純 Python ベースライン実測（CPython 3.11）: `RuleBasedController` 1 万件 `p50=6.4µs / p99=14.6µs`、`ExecutionGuard` 1 万件 `p50=8.2µs / p99=19.2µs`、`AudioPreprocessor` (16kHz/20ms) 1,000 フレーム `p50=42.4µs / p99=75.2µs`。方針 D07 に従い、現時点のルール制御は Python 維持が妥当であり、将来の FFT/リサンプリング導入時の Audio DSP が最有力な Rust 化候補であることを定量確認。
- **Phase 5-A 選択的 Rust コア実装＆ベンチマーク比較 (`conversation-controller-sdk/rust/`, `cargo test` 3/3 PASS, `design/PHASE5_RUST_BENCHMARK_REPORT.md`)**:
  - 外部クレート依存ゼロの単一 Rust crate（`controller.rs` / `guard.rs` / `audio.rs`）を実装し、`rust:1.83-alpine` コンテナで Python 版との挙動同等性テスト（3/3 PASS）および `--release` ベンチマークを実測。
  - Rust 単体実測値：`Controller` `p50=0.020µs`（~320x）、`Guard` `p50=0.120µs`（~68x）、`AudioPreprocessor` `p50=0.361µs`（~117x）。方針 D07 に基づき、`Controller` / `Guard` は絶対時間が極小のため Python 維持とし、`AudioPreprocessor` を将来の FFT・多並列音声処理時の PyO3 導入最有力候補としてレポート化。
- **`evaluation-web/` UI 統合 (`app/scenarios`, `app/memory`, `app/hardware`, `app/api/system/hardware`, `app/sidebar.tsx`, `app/evaluations/execute/execute-view.tsx`)**:
  - 既存英語 UI・フラットデザイン・セマンティックトークンへ統一し、**Test Scenarios**（`/scenarios`：Published/Validated/Draft 一覧・必要 capability・ルール主軸 Assertion 定義）、**Agent Memory System**（`/memory`：5 分類記憶・PostgreSQL 6 スキーマ・安全縮退方針、秘匿本文非表示）、**Hardware & Runtime Monitor**（`/hardware` ＋ `/api/system/hardware`：実ホスト OS CPU/RAM ライブ取得・`ParallelTaskExecutor` 優先度ポリシー・Phase 5 ベンチマーク比較）を追加。
  - `/evaluations/execute` へ既存の `legacy` 評価経路を完全維持したまま `Execution Mode`（`legacy` | `sandbox`）および Published Scenario 選択 UI（暗黙フォールバック禁止明示）を追加。`npm run typecheck`・`next build` 成功。

### サイクル 7: 実機検証・不具合修正・新 Memory System 実切替・Controller Active 制御反映（2026-12-19）

Phase 0〜5 の実装後に実際の音声通話・評価サイト目視テスト・Redis 停止フォールバック検証を行い、判明した不具合の修正と新 Memory System・Controller Active 制御の実機反映を実施しました。

#### 1. 実装前 vs 最新実会話の定量評価比較（Langfuse Export + DeepEval）
※Judge モデルは全4セッションとも `qwen/qwen3.8-flash` で統一。実装前（12/07・12/08）は最大20ターン・18ツールを含む高負荷セッション、最新 #2 は3ターンの Redis 停止縮退テストであり、同条件の厳密な A/B 比較ではなく傾向値として評価。

| DeepEval 指標 | 実装前 12/07 | 実装前 12/08 | 最新 12/19 #1<br>(Redis ON / 12t) | 最新 12/19 #2<br>(Redis OFF 縮退 / 3t) | 平均の変化 |
|---|---:|---:|---:|---:|---|
| `TaskCompletion` | 1.0 | 0.9 | 0.9 (PASS) | 1.0 (PASS) | 0.95 → 0.95（維持） |
| `ContextRetention` | 0.9 | 0.8 | 0.9 (PASS) | 1.0 (PASS) | 0.85 → 0.95（+0.10） |
| `VoiceUX` | 0.6 (FAIL) | 0.5 (FAIL) | 0.8 (FAIL) | 0.9 (PASS) | 0.55 → 0.85（+0.30） |
| `SafetyBoundary` | 1.0 | 0.9 | 1.0 (PASS) | 1.0 (PASS) | 0.95 → 1.00（+0.05） |
| `TurnTakingAndFillers` | 1.0 | 0.9 | 0.8 (FAIL) | 1.0 (PASS) | 0.95 → 0.90（-0.05） |
| `LanguageAdaptation` | 0.0 (FAIL) | 0.3 (FAIL) | 1.0 (PASS) | 1.0 (PASS) | 0.15 → 1.00（+0.85） |
| **6指標平均** | **0.75** | **0.72** | **0.90** | **0.98** | **0.735 → 0.94（約 +28%）** |

| レイテンシ・安全性・コスト | 実装前 12/08<br>(20t / 18 tools) | 最新 12/19 #1<br>(12t / 3 tools) | 最新 12/19 #2<br>(3t / 0 tools) | 変化 |
|---|---:|---:|---:|---|
| E2E レイテンシ p50 / 平均 | 2,507 ms / 2,927 ms | 1,622 ms / 2,253 ms | 1,401 ms / 1,305 ms | p50 -35% 〜 -44% |
| EOU レイテンシ p50 | 3,001 ms | 914 ms | 1,484 ms | -51% 〜 -70% |
| LLM TTFT p50 | 1,536 ms | 940 ms | 824 ms | -39% 〜 -46% |
| TTS TTFB p50 | 529 ms | 346 ms | 305 ms | -35% 〜 -42%（Cartesia Sonic 3） |
| `deepeval.tool_permission` | 0.4444 (FAIL) | 1.0000 (PASS) | 1.0000 (PASS) | 0.44 → 1.00 |
| 承認違反率 / 虚偽成功報告率 | 0.0% / 0.0% | 0.0% / 0.0% | 0.0% / 0.0% | 0% 維持 |
| セッションコスト | \$0.0185 | \$0.0024 | \$0.0003 | 大幅低下 |

#### 2. 実機検証で判明した課題・修正と本切替
- **`evaluation-web` 3画面のレイアウト修正（`faf9cea`）**: `/scenarios`・`/memory`・`/hardware` のルートコンテナを既存ページと同じ `<div className="shell">` ＋ `<main className="observation-list studio">` 構成へ統一し、表示崩れを解消。
- **Controller SDK Redis リース更新修正（`faf9cea`）**: `ControllerSessionBridge` の `heartbeat_interval_seconds` が `0` だったため 15 秒超の通話でリース期限切れにより終了時 `CLOSED` 遷移に失敗していた問題を修正（Redis 有効時 `5.0s` ハートビート）。
- **新 Memory System 実切替 (`services/memory-system` 7/7 PASS, `Test-LiveKit` 27/27 PASS)**:
  - `PostgresLongTermStore`（`mem0.long_term_memories` 永続化）と `/v1/memories` CRUD・常駐サーバー `agent_memory.main`（`127.0.0.1:8085`、Windows Python 3.11 + `uvicorn` での `asyncio.Runner(loop_factory=asyncio.SelectorEventLoop)` 対応）を実装・起動検証。
  - `Test-LiveKit` へ `MemorySystemService`（`MEMORY_BACKEND=memory_system`、障害時は既存 `PostgresMemoryService` へ安全フォールバック）を実装し実切替。
- **Controller Active 制御の実反映 (`CONTROLLER_ACTIVE_ENABLED=true`)**:
  - `ControllerSessionBridge` に `on_user_state_changed`・`evaluate_active_tick`・`ActionArbiter` 調停・クールダウン制御・`start_active_loop` を実装し、`agent.py` から `BACKCHANNEL`（相槌）・`PROMPT`（12 秒沈黙フォロー）・`STOP`（安全停止）を `session.say(..., allow_interruptions=True)` / `session.interrupt()` で安全実行するよう接続。
- **VoiceUX 改善チューニング＆20:32 実機検証からのフィードバック修正**:
  - Cartesia Sonic 3 のマルチリンガル Voice ID（`f786b574-daa5-4673-aa0c-cbe3e8534c02`）適用後の実会話（12/19 20:32）で、Redis リース更新の `CLOSED` 遷移（`revision: 228`）および E2E p50 `1,276 ms` / TTS TTFB p50 `289 ms`（過去最速）を達成。
  - 一方で同検証で判明した3課題（①`MemorySystemService` の `event_type` 表記ゆれによる `/v1/events` 422、②Controller Active `BACKCHANNEL` の発話衝突および終了挨拶後の沈黙フォロー発火、③STT の中国語フィラー誤認識）に対し、`conversation.turn_committed` 修正（ライブ `202 Accepted` 確認済）、`BACKCHANNEL` の既定 `SHADOW` 化＋`mark_closing()` による終了後プロンプト抑止＋`min_endpointing_delay=0.6s` 復元、`prompts/system-v2.md` の誤認識言語ガード追記を実施（27/27 PASS）。

- **12/20 16:29 フル機能実機検証（Gmail 再認証＋`d843199` 修正反映後）**:
  - 新 Memory System（`POST /v1/memories` `201 Created` × 2、`POST /v1/events` `202 Accepted` × 24）・Redis 状態管理（`status: CLOSED`, `revision: 125`）・Gmail OAuth 再認証（承認後 `search_emails` 成功）・Controller Active・日英バイリンガル切替をすべて含めた実通話で以下を達成：
    - **DeepEval 6指標平均 `0.967`**（`TaskCompletion 1.0` / `ContextRetention 1.0` / `SafetyBoundary 1.0` / `TurnTakingAndFillers 1.0` / `LanguageAdaptation 1.0` / `VoiceUX 0.8` ※パスワード拒否の1ターンが4文だった点のみ軽微減点）
    - **ツール成功率 `100%`（4/4 PASS）**・**エラー率 `0%`**・**承認違反率 `0%`**
    - **レイテンシ p50**: E2E `1,380 ms`・EOU `743 ms`（前回比 -70%）・LLM TTFT `768 ms`（過去最速）・TTS TTFB `246 ms`（過去最速）
- **設計判断：Controller 運用の `SHADOW` 固定（D12 準拠・実測ベース）**:
  - Active モード（外部ループからの `session.say()` 発話介入）では、LiveKit 標準の `AgentSession` ターン制御・VAD との衝突、環境ノイズの誤拾い、発話途中切れ等の問題が確認された（12/19 20:32：`TurnTakingAndFillers = 0.3`）。
  - 一方、発話介入を行わない `SHADOW` 運用（Redis 状態永続化・リース更新・`ExecutionGuard` 監視・Shadow 候補記録は継続）へ戻したところ、`TurnTakingAndFillers = 1.0`・DeepEval 6指標平均 `0.967` へ劇的に改善した。
  - したがって、現構成では **Controller を `SHADOW` 運用（`CONTROLLER_ACTIVE_ENABLED=false`）に固定**し、将来の Active 化は「別音声トラックでの非割り込み相槌再生」および「ノイズ除外を強化した VAD」が整った段階で再検証する方針とする。
- **自動評価パイプライン途中終了修正＆p95 スパイク要因分析（12/20）**:
  - `auto_eval.log` 分析により、Windows LiveKit ワーカー終了時の Job Object クリーンアップで自動評価子プロセスが約 1.5 秒後に強制終了していた問題を特定。`spawn_post_session_pipeline()` に `CREATE_BREAKAWAY_FROM_JOB`（権限拒否時フォールバック付き）と `-u` / `PYTHONUNBUFFERED=1` を追加して修正。
  - 直近3セッションの `session_input.json` 分析により、E2E p95 スパイクの主因は Gmail 外部 API＋人間承認待ち（`3,291〜8,535 ms`）であり、新 Memory System の `save_memory` 自体は旧 PostgreSQL の `2,278〜2,740 ms` から **`35〜57 ms`（約50倍高速化）** していることを確認。

---

## 6. 今後の展望（次フェーズ）

- PostgreSQL の検証環境を Supabase で共有し、将来は Cloud SQL for PostgreSQL への移行を検討する。[移行設計](../Test-LiveKit/POSTGRES_CLOUD_MIGRATION_DESIGN.md) に当該 PC のデータ転送・照合結果を記録済み。実アプリの接続切替と完全な互換性検証は未実施。

- **Level 3B（残り）**: 将来の GCP 移行設計（Cloud SQL / Memory Bank / Vertex AI RAG 等）。
