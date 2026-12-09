# Voice Agent Lab

ダッシュボード、セッション、トレース、評価結果・評価モニタリング、Dataset Studio と Agent 設定は実データに接続できます。観測設定は Langfuse 接続状態を表示し、その他の画面は以下に記載する合成データによるモックです。

## ローカル起動

Node.js 22 以上と npm を使用します。`Test-LiveKit/.env` の Langfuse 認証情報をサーバー側で参照します。別の接続先を使う場合は `evaluation-web/.env.local` または起動時の環境変数に読み取り権限を持つ認証情報を設定します。環境変数側に接続設定が一つでもある場合は、その設定を優先し、両者を混ぜません。秘密鍵はサーバー側だけで使用し、ブラウザーへ渡しません。画面自体に認証機能はないため、信頼できる環境で利用してください。

```dotenv
LANGFUSE_BASE_URL=https://jp.cloud.langfuse.com
LANGFUSE_PUBLIC_KEY=
LANGFUSE_SECRET_KEY=
```

期間ボタンから開始日と終了日をカレンダーで選び、「適用」で表示を更新します。期間は日本時間の日付単位で両端を含み、最大366日です。初期値は今日を含む直近7日間です。選択期間は URL とブラウザーの Cookie に保持され、画面遷移後も同じブラウザーで復元します。各リクエストで選択期間の Observations API v2 をページ取得します。セッション数は期間内に観測された sessionId の重複を除いた数、コストは GENERATION の取得できた totalCost の小計です。最近のセッションは期間内の観測開始日時で降順に最大10件表示します。評価は DeepEval 秘書評価が Langfuse に記録した `secretary.*`、`text.conv.*`、`voice.conv.*` の数値スコアを Scores API v3 から取得し、記録日時が期間内のスコアの算術平均と JST 日別平均を表示します。異なる指標・評価設定も含むため、厳密な同一条件比較ではありません。セッションのスコアは取得したトレースに紐づく同期間の評価の平均です。スコアを Langfuse に送信しなかった評価は対象外です。

認証情報不足・取得失敗時は未接続と表示します。安全性評価は未接続、未計測値は N/A です。セッション・トレース一覧と詳細は実データを表示します。会話本文や入出力は取得しません。

```sh
cd evaluation-web
npm ci
npm run dev
```

ブラウザーで http://localhost:3000 を開きます。

```sh
npm run build
npm run typecheck
```

ダッシュボードの安全性テストは未接続です。サイドバーとクイックアクションは画面構成の確認用です。

## Dataset Studio

`/datasets` から音声・テキストの Draft を作成できます。Voice では合成音声または保存・評価の同意を得たテスト音声を使います。録音と単体ファイルは WAV に正規化します。PCM 16-bit WAV は元のサンプルレートとチャンネルを保持し、その他は FFmpeg で 16 kHz・モノラルの PCM 16-bit WAV に変換します。FFmpeg を PATH に追加するか、`DATASET_FFMPEG` に実行ファイルを指定します。

1. Google Cloud の対象プロジェクトで Google Drive API を有効にします。Google Auth Platform の対象ユーザーと同意画面を構成し、デスクトップアプリ用 OAuth クライアントの JSON を `Test-LiveKit/.secrets/dataset-drive-client.json` に保存します。認可には保存先に子フォルダを追加できるアカウントを使用します。
2. `Test-LiveKit/.env` と `evaluation-web/.env.local` に同じランダムな `DATASET_STUDIO_TOKEN` を設定します。バックエンドは既存の `DATABASE_URL` を使います。`DATASET_DATABASE_URL` で切り替える場合は、マイグレーション実行時の `DATABASE_URL` にもその接続先を指定します。
3. リポジトリルートから以下を実行し、別のターミナルで評価サイトを起動します。

```powershell
uv --directory Test-LiveKit run alembic upgrade head
uv --directory Test-LiveKit run python dataset_drive_auth.py
uv --directory Test-LiveKit run uvicorn evaluations.dataset_api:app --host 127.0.0.1 --port 8011
```

Windows で API をログオン時に自動起動する場合は、ユーザーのタスクスケジューラで作業ディレクトリを `Test-LiveKit` に設定し、`.venv/Scripts/python.exe -m uvicorn evaluations.dataset_api:app --host 127.0.0.1 --port 8011` を実行します。タスクの「失敗した場合の再起動」を使う構成では、手動起動コマンドとの同時実行は不要です。

Drive 認可時に発行される更新トークンを保存するため、通常はアクセストークンの期限が来ても再ログインは不要です。外部アプリが「テスト中」の場合、Drive の更新トークンは7日間で期限切れになります。継続利用の際は OAuth アプリを「本番環境」に切り替えるか、組織内限定で使える場合は「内部」を選択し、切り替え後に `dataset_drive_auth.py` を実行して再認可します。権限を取り消した場合やトークン失効時は同じコマンドで再認可してください。[Google OAuth 2.0 のトークン有効期限](https://developers.google.com/identity/protocols/oauth2#expiration)

既定の[保存先フォルダ](https://drive.google.com/drive/folders/1zjnGGSarzoBEHeFPaJZrHvZkTzAEgsG1) 配下にアプリ専用の `Voice-Agent-Datasets` を作ります。子フォルダへの継承アクセスを無効にし、一般公開またはドメイン共有のアクセスが見つかった場合はデータの保存を中止します。事前に作成された親フォルダを扱うため、この OAuth クライアントは Drive の `drive` スコープを使用します。OAuth トークンは `Test-LiveKit/.secrets/dataset-drive-token.json` に保存されます。保存先の切り替えには `DATASET_DRIVE_PARENT_ID` を使います。バックエンドの接続変更時は評価サイト側に `DATASET_STUDIO_API_URL` を設定します。

Builder は一つの会話に複数 Turn を登録できます。Importer は UTF-8 の JSON（配列または `{"rows":[…]}`）、JSONL、CSV、Parquet を受け付けます。1行を1Turnとして扱い、複数ターンを取り込む場合は Conversation ID と 0 または 1 起点の Turn Index を指定します。音声参照はアップロードしたファイル名に完全一致させます。Parquet 内の音声バイナリも使えます。アップロードは1リクエスト32 MiB、音声1件8 MiB・60秒、公開版は500 Turn・音声合計30分・64 MiBまでです。公開すると Parquet・WAV・manifest を Drive に保存し、以前の公開版は Archived になります。

`/evaluations/execute` で設定を承認し、費用と実行上限を確認してから第2承認を行います。Text の Fixture は無償です。有料実行を利用する場合は、バックエンドに `DATASET_OPENAI_API_KEY` と `DATASET_RATES_FILE` を設定します。料金表は `currency` に `USD`、`as_of` に確認日時（ISO 8601・オフセット付き）、`models` にモデル別の実単価を設定します。Agent / Evaluator LLM の `input` と `output` は1トークン当たり、`whisper-1` の `second` は1秒当たり、`tts-1` の `character` は1文字当たりです。該当する単価が空欄の間は実行できません。

Care Support 評価用プロファイルは固定したシステムプロンプト、音声認識、会話履歴、模擬ツール `lookup_facility` を使用します。Agent の Gmail・Calendar・RAG・Memory への接続や LiveKit のリアルタイム制御はこの評価経路の対象外です。並列数は1〜5（既定2）で、失敗した有料呼び出しは自動再試行せず未確定として記録します。TTS は合成処理を実行し、費用を計測します。結果と費用は実行 ID で Evaluations・Cost から確認できます。Langfuse が設定されていれば同じ実行から Trace を参照できます。

## セッション・トレース詳細

実際のセッションからトレースと記録済み DeepEval スコアを表示します。トレース詳細には観測スパンの名前・種別・モデル・計測された所要時間を表示します。会話本文・録音・ツール入出力は取得しません。アクセス不能時には `export/` のスナップショットから取得し、取得元を明示します。

## Agent 設定

`/config/agent` で OpenRouter の4モデルと temperature・reasoning_effort・max_tokens・prompt_caching の選択、通常セッションのシステムプロンプト編集、ツールの有効・無効、RAG パラメーター、メモリの件数と操作履歴・extraction_frequency、メモリ/RAG の利用設定を確認できます。保存内容は `Test-LiveKit/.agent-runtime-config.json` に保存され、次のセッションから読み込まれます。このファイルは Git 管理外です。既存のメール等の承認フローは変更しません。秘書モードは専用プロンプトを使用します。チャンクサイズと重なりは新規取り込みに適用され、既存文書には再取り込みが必要です。RAG の embedding_model は Ollama の 768 次元互換モデルを指定し、変更時には文書の再取り込みが必要です。metadata_filter、rerank_top_n、max_iterations、max_steps、max_execution_time、early_stopping_method は将来用として保存のみ行い、現在の RAG 動作には適用しません。画面に示す初期値は仮値です。通常の文書検索では、top_k はツールが明示指定しない場合の既定値、similarity_threshold は検索の下限値として使用します。

temperature と max_tokens の空欄、reasoning_effort の auto はプロバイダー既定値を使います。reasoning_effort と max_tokens は OpenRouter の追加リクエスト項目として指定し、モデルごとの対応に依存します。prompt_caching の無効化はアプリ側のキャッシュ指定を停止しますが、プロバイダーによる自動キャッシュを保証して停止するものではありません。

メモリの extraction_frequency は session_end（会話終了ボタン時、一括抽出）または every_response（各回答後、未処理分をバックグラウンド抽出）から選択できます。既定値は session_end です。変更は次のセッションから有効です。

LLM の比較は Langfuse の直近365日の `llm_request` と紐づく DeepEval スコアを集計します。条件や件数が異なるため厳密な比較実験ではありません。メモリ画面は PostgreSQL のテーブル件数と直近の操作種別・日時のみを読み取ります。DB に接続できない場合はその旨を表示します。音声モデルと音声の設定もハーネス画面で変更できます。認証情報は環境変数で管理します。Agent 設定の編集機能にはアプリ独自のユーザー認証がないため、ローカル環境で使用してください。起動コマンドは localhost に限定しています。

## セッション・トレース一覧

ダッシュボードの選択期間に含まれる観測を Langfuse Observations API v2 からページ取得し、ID でセッション・トレースにまとめます。検索・ページ移動と詳細へのリンクを使用できます。期間内の観測から集計するため、期間をまたぐセッション全体の開始時刻とは限りません。コストは計測済み `llm_request` の小計です。Cloud へ接続できない場合だけ `export/` のローカルスナップショットを読み、取得元を明示します。正常応答が空の場合にはローカルデータへ切り替えません。

## 評価結果・評価モニタリング

Scores API v3 に登録済みの `secretary.*` / `text.conv.*` / `voice.conv.*` 数値スコアを表示します。評価一覧はセッション単位に集約し、詳細画面で指標ごとのスコアと PASS / FAIL を確認できます。詳細画面のアノテーションは `DATABASE_URL` が指す PostgreSQL の `lab_annotations` に保存されます。詳細画面は期間を限定せず、その対象に記録された評価を表示します。セッションを特定できないスコアはトレース単位で表示します。モニタリングではスコア数・平均・判定済みの PASS / FAIL を集計します。スコアは実行失敗や待機中ジョブを表さないため、ジョブ成功率・評価時間・評価コストは N/A です。Cloud に接続できない場合は `export/trace_evals/` の記録済みスコアを利用します。

評価詳細の「評価 LLM の合計コスト」は、今後の自動評価で OpenRouter が応答に返した費用を評価実行単位で集計したものです。会話エージェントの推論コストとは別です。評価実行の費用が一つでも不明な場合や過去の未記録データを含む場合は N/A と表示します。OpenAI 直接接続の場合もプロバイダー費用が記録されないため N/A です。

## 安全性評価の概要

サイドバーの「Safety Evaluation」から開きます（`/safety`）。通常評価と独立した合成 Run をフレームワークで絞り込み、実行状態、判定済みケース数、不合格ケースの重大度を確認できます。実行失敗で未判定のケースは、合格・不合格ともに N/A と表示します。

## 安全性評価の新規 Run

安全性評価の概要にある「新規 Run の設定」から開きます（`/safety/new`）。合成データの対象・設定版・フレームワーク・データセット版・プロファイルを選び、「設定を確認」でプレビューを表示します。フレームワークは複数選択でき、未選択時は入力エラーを表示します。このモックの操作は設定の確認までです。

## 安全性評価の実行履歴

安全性評価の概要にある「実行履歴」から開きます（`/safety/history`）。合成 Run を ID、フレームワーク、データセット版、実行状態で絞り込めます。不合格件数を展開すると重大度の内訳を表示します。判定未取得や未計測は N/A と表示します。

## 安全性評価 Findings

安全性評価の概要にある「Findings を確認」から開きます（`/safety/findings`）。合成の指摘サンプルを ID・要約・重大度・カテゴリ・確認状態で絞り込めます。指摘を展開すると根拠、版情報、アノテーション、再検証の情報を確認できます。関連 Run から該当の実行履歴を開けます。

## 安全性評価のデータセット

安全性評価の概要にある「データセット」から開きます（`/safety/datasets`）。合成データセットを ID、カテゴリ、状態で絞り込み、版、ケース数、関連 Run の実行履歴を確認できます。

## 評価設定（DeepEval）

サイドバーの「評価設定（DeepEval）」から開きます（`/config/evaluator`）。設計書 §5.3 をもとに、Judge モデル、自動評価、指標の有効・無効、合格閾値の変更をプレビューできます。承認違反の必須チェックは固定です。設定の適用と評価エンジンは未接続です。

## 安全性設定

サイドバーの「安全性設定」から開きます（`/config/safety`）。固定ポリシーを表示し、既定のレビュー担当とマスキング済みレポートの保持期間の変更をプレビューできます。保存と適用は未接続です。

## 観測設定

サイドバーの「観測設定」から開きます（`/config/observability`）。通常トレースの取得率、ログレベル、マスキング済みログの保持期間の変更をプレビューできます。重大な安全性イベントの全件記録と秘密情報・個人情報の保護は固定表示です。Langfuse の Observations API をページ表示時に確認し、接続状況と確認日時を表示します。「接続を再確認」で再試行できます。設定の保存と適用は未接続です。

## 設定バージョン履歴

サイドバーの「設定バージョン履歴」から開きます（`/config/history`）。開発環境の合成履歴を設定種別・状態・キーワードで絞り込み、更新者・変更概要・現在の関連設定を確認できます。履歴からの適用とロールバックは未接続です。

## 通常評価データセット

サイドバーの「データセット」から開きます（`/datasets`）。合成データの版、ケース数、必要入力の充足率、作成元を確認できます。行を展開すると期待結果と失敗条件の例が表示され、関連する評価 Run や合成セッションへ移動できます。データの保存や編集は未接続です。

## アノテーション一覧

サイドバーの「アノテーション」から開きます（`/annotations`）。合成のレビューコメントを ID・コメント・ラベル・対象種別・レビュー状態から絞り込み、担当者や確認対象を参照できます。コメントの永続保存や一覧からの編集は未接続です。

## 実験（A/B テスト）

サイドバーの「実験（A/Bテスト）」または Agent 設定の実験タブから開きます（`/experiments`）。Agent 設定比較と固定出力の Judge 比較を切り替え、固定条件、ケース別スコア、欠損率を確認できます。平均と差分は両方の値があるケースで集計します。新規実験の実行と保存は未接続です。

## 実行履歴

サイドバーの「実行履歴」から開きます（`/runs`）。通常評価と安全性評価の合成 Run を日時順に表示し、種別・状態・ID で絞り込めます。各 Run のリンクは、該当 Run で絞り込んだ評価結果または安全性評価履歴を開きます。
