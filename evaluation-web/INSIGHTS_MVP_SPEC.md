# Voice Agent Lab — Insights MVP 実装設計書

対象リポジトリ: https://github.com/Itsuki911/Care-support-voice-agent  
対象サイト: `evaluation-web/`  
設計日: 2026-11-29  
状態: MVP設計（実装前）

## 1. Coding Agentへの指示

既存の評価サイトに、Langfuse Topicsを参考としたConversation Insights機能を追加する。本書に従い、大量のTraceデータの取得・解析、分類結果の可視化、LLMによる要約・改善提案までを一貫して実装する。

実装開始前に既存の評価サイト、Langfuse接続処理、LiveKit Agent、設定管理、DeepEval評価、依存関係を確認する。既存の機能・UI・設定保存方式を尊重し、不要な変更を避ける。既存の実装と本書に差異がある場合は、実装上の判断と理由を記録する。API仕様・モデルの利用可否・ライブラリのライセンスは実装時に公式情報で確認すること。

## 2. 目的とスコープ

目的は、会話ログの数値を表示するだけではなく、ユーザーが何を求め、会話がどう終わり、どのような問題が発生しているかを理解し、Agentの改善につなげることである。

MVPでは以下に限定する。

- LangfuseからTrace、Observation等の必要なデータを取得し、正規化する。
- Langfuse Topicsの4観点に相当するIntent、Sentiment、Outcome、Issuesを抽出する。
- 各観点で類似内容をまとめ、トピック名、件数、割合、代表Traceを生成する。
- 4観点の分類結果をツリーマップ・散布図として表示する。
- 軽量API LLMを用いて、分類結果に基づく要約と改善案を作成する。
- 改善案の対象はシステムプロンプト、新規Tool、Agent Harnessの3種類とする。
- 改善提案時に現在のAgent設定を読み取り専用コンテキストとして渡す。
- 解析結果、要約、改善案、実行履歴を保存する。
- 将来、新しい解析モジュールを追加できる共通インターフェースを確立する。

Langfuse Topicsの非公開内部処理の完全再現は目的としない。本書では公開されている4観点と可視化の考え方を参考に、独立した解析エンジンを構築する。

対象外: DuckDB、ローカルLLM/Ollama、新規のRust・C++実装、独自の大規模分散基盤、25項目すべてのInsights、改善案の自動適用、任意コード実行Tool。Prefect、SetFit、GiNZA、PM4Py、Ray Data、TEI、statsmodels、rupturesは今回のMVPでは導入しない。

## 3. 技術スタック

| レイヤー | 採用技術 | 役割 |
|---|---|---|
| 解析言語 | Python | 解析エンジン |
| Web | 既存Next.js / React / TypeScript | Insights画面 |
| グラフ | Recharts | Treemap / ScatterChart |
| API | FastAPI | Webと解析エンジンの接続 |
| スキーマ | Pydantic | データ・Tool・LLM出力の検証 |
| データ取得 | Langfuse API | Trace・Observation・必要なScore取得 |
| データ処理 | Polars | 正規化、集計、増分処理 |
| 保存形式 | Parquet | 列指向データ・解析済み特徴量 |
| 原本・大容量保存 | Object Storage | 必要な原本・Parquet等の管理 |
| メタデータ保存 | PostgreSQL | Run、分類結果、要約、改善案等 |
| 個人情報保護 | Presidio + 日本語向け認識ルール | 匿名化・秘匿情報除外 |
| 意味抽出 | 小型API LLM | Traceごとの4観点抽出 |
| Embedding | Embedding API | 意味ベクトル生成 |
| トピック分析 | BERTopic | 類似内容のクラスタリング・トピック抽出 |
| 次元削減 | UMAP | 散布図用2次元座標生成 |
| クラスタリング | HDBSCAN | 類似トピックのグループ化 |
| Agent | LangGraph / LangChain Tools | 要約、追加解析判断、改善提案 |
| LLM Gateway | OpenRouter | APIモデル切替 |
| 品質評価 | DeepEval + 独自テスト | 抽出品質・根拠・改善案の検証 |
| Observability | Langfuse | Insights自身の処理観測 |

BERTopicの内部でUMAP・HDBSCANを利用できるため、重複する処理を別々に実装しない。データ規模に応じて小規模向けのフォールバックを設ける。ライセンス、既存環境との互換性、モデルID・料金は実装時に確認する。

## 4. 全体アーキテクチャ

```mermaid
flowchart TD
    A[Langfuse Trace / Observation / Score] --> B[Ingestion and Preprocessing]
    B --> C[Small API LLM: four-facet extraction]
    C --> D[Embedding API]
    D --> E[BERTopic / UMAP / HDBSCAN]
    E --> F[Polars aggregation and result storage]
    F --> G[FastAPI: topics and chart data]
    F --> H[Read-only analytics tools]
    H <--> I[LangGraph Insights Agent]
    J[Current Agent configuration snapshot] --> I
    I --> K[Summary and recommendations storage]
    K --> L[FastAPI: report data]
    G --> M[Next.js Insights UI]
    L --> M
```

分類・集計・グラフ用データ生成とLLMレポート生成を分離する。要約生成に失敗しても分類結果とグラフは表示でき、レポートだけ再実行できる設計とする。LLMは数値やグラフ座標の生成主体にせず、コードが計算した結果を解釈する。

## 5. データ取得と正規化

### 5.1 Langfuse連携

既存の接続設定および認証情報管理を再利用する。既存サイトではObservations API v2、Scores API v3を利用しているが、Insightsに必要な会話入出力・親子関係・エラー等の取得方法は実装時点のAPI仕様を確認する。

- 期間指定、Agent/環境等のフィルタ、ページング、タイムアウト、再試行、レート制限への対応。
- 必要なフィールドのみ取得し、APIキーや不要なメタデータを解析対象に含めない。
- Trace IDをキーとしてObservationを関連付け、会話を時系列で復元する。
- TraceとSessionは別単位として扱う。MVPの集計単位はTraceとし、Session全体が取得できない場合は会話全体について断定しない。
- 中断・未完了Trace、取得失敗、欠損データを区別する。
- Insights Agent自身のTraceは元の会話分析から除外し、自己分析による再帰を防ぐ。

### 5.2 正規化スキーマ（例）

| フィールド | 内容 |
|---|---|
| project_id / agent_id / environment | 対象識別子 |
| trace_id / session_id | Trace・Session識別子 |
| started_at / ended_at | UTC日時（UIはJST等で表示） |
| messages | role、本文、時刻、順序を含む必要最小限の発話 |
| tool_events | Tool名、結果、エラー分類、必要な観測情報 |
| status / scores | 実行状態・既存評価スコア（存在時） |
| config_version | 記録時点の設定版（存在時） |
| content_hash | 分析入力の変更検出用 |

会話本文・Tool入出力は匿名化してから外部APIに送信する。Presidioを導入するだけで日本語の個人情報保護が完了するとはみなさない。日本語の氏名・住所・電話番号・介護分野固有情報等の認識精度を検証し、匿名化できないデータは外部送信しない方針を取る。

## 6. 4観点の意味抽出

| 観点 | 内容 | トピック例 |
|---|---|---|
| Intent | ユーザーが実現したいこと | 予定確認、情報検索、生活相談、操作依頼 |
| Sentiment | 観測された発言に表れる感情・態度 | 中立、肯定的、困惑、不満 |
| Outcome | Trace内で確認できる目的達成状況 | 達成、部分達成、未達成、判定不能 |
| Issues | 会話・Agent処理上の問題 | タスク実行エラー、意図誤認識、知識不足、冗長な回答 |

上記は固定の全カテゴリではなく例である。IntentとIssues等の具体的なトピックはデータから発見する。SentimentやOutcomeの上位分類を安定化する必要があれば、限定した分類体系を設ける。感情を心理状態として断定せず、Outcomeは根拠不足時にUnknownとする。

### 6.1 Analysis LLM

小型・低コストのAPI LLMを利用する。ローカル推論は使用しない。モデルは設定で差し替えられるようにし、特定モデルへの固定依存を避ける。

原則、1 Traceにつき1回の構造化出力リクエストで4観点を同時に抽出する。必要最小限の匿名化済み発話と実行イベントを渡し、Trace JSON原本の不要なフィールドを送信しない。並列処理はレート制限と予算内で実行する。

出力例（サンプル）:

```json
{
  "trace_id": "trace_001",
  "intent": [{"text": "予定を変更したい", "evidence_ids": ["msg_01"]}],
  "sentiment": [{"text": "操作の失敗に困惑している表現", "evidence_ids": ["msg_03"]}],
  "outcome": [{"text": "予定変更が未達成", "evidence_ids": ["tool_01"]}],
  "issues": [{"text": "予定変更Toolの実行エラー", "evidence_ids": ["tool_01"]}]
}
```

- Pydanticで出力検証し、JSON不正時は制限付き再試行を行う。
- 根拠がない観点はUnknown、問題なしはNo Issuesとして区別する。API失敗はUnknownに混ぜず処理状態として保存する。
- 同一Traceに複数のIntent・Issues等を許容する。SentimentやOutcomeも複数場面がある場合は根拠とともに保持できるようにする。
- 入力ハッシュ、モデルID、抽出プロンプト版、スキーマ版でキャッシュを管理する。未処理または変更されたTraceだけを再解析する。
- 抽出時の実行時間、入力・出力トークン、費用、再試行数、失敗数を記録する。

## 7. トピック解析と可視化データ生成

### 7.1 Embedding・クラスタリング

1. 観点別に抽出文を集める。
2. No Issues、Unknownなどの特別な状態を通常のクラスタから分離する。
3. API Embeddingモデルで各抽出文をベクトル化し、モデル版・入力ハッシュでキャッシュする。
4. 観点ごとにBERTopic等でクラスタリングする。必要に応じてUMAP・HDBSCANの設定を調整する。
5. クラスタの代表文・キーワードを取得する。
6. 代表文に基づき、軽量LLMでトピック名・短い説明を生成する（全Traceを再投入しない）。
7. Polarsで件数・割合等を集計し、UMAP等で散布図用の2次元座標を計算する。

100 Traceを初期検証規模とする。観点別の有効データが少ない場合、クラスタを強制的に生成しない。少量データでは既知ラベルによる集計、その他/未分類、散布図の非表示等のフォールバックを利用する。UMAPの近傍数はサンプル数に合わせる。クラスタ外の点は保持する。クラスタ名や座標はRun間で変化し得るため、永続的なトピックIDとRun固有のIDを区別するか、MVPではRunごとの比較に限定する。

### 7.2 件数の定義

- トピック件数: トピックに割り当てられたユニークTrace ID数。
- 割合: トピック件数 / 当該観点の有効な分析済みTrace数。分母と除外数をUIに表示する。
- 複数ラベルの場合、トピック別件数の合計はユニークTrace数を超える場合がある。
- ツリーマップの面積はトピック割当件数を基準とし、面積比とユニークTrace比が異なる場合は明示する。
- 散布図は原則、観点ごとの抽出文・割当を1点とする。複数割当のTraceが複数点になることを表示する。点の座標は次元削減結果であり、絶対的な評価値ではない。
- Unknown、No Issues、未処理、処理失敗を区別して表示する。

### 7.3 共通結果スキーマ（例）

```json
{
  "run_id": "insights_run_001",
  "analysis_type": "topics",
  "schema_version": "1",
  "facet": "issues",
  "total_traces": 100,
  "analyzed_traces": 100,
  "unknown_count": 5,
  "no_issue_count": 20,
  "topics": [
    {
      "topic_id": "issues_01",
      "label": "タスク実行エラー",
      "description": "Tool実行時に失敗したケース",
      "trace_count": 50,
      "representative_trace_ids": ["trace_001", "trace_032"]
    }
  ],
  "points": [
    {"trace_id": "trace_001", "topic_id": "issues_01", "x": 1.24, "y": -0.36}
  ]
}
```

数値・IDは設計例であり、実際の解析結果ではない。集計値は必ずコードによって算出する。

## 8. Insights Agent（要約・改善提案）

### 8.1 モデルと制御

Insights LLMにはGPT-6 Luna、Claude Haiku 5.5等の軽量APIモデルを候補とする。実際のモデルID・価格・構造化出力対応は実装時に確認する。Analysis LLMとInsights LLMの設定は独立させる。

LangGraphで以下の流れを制御する。

```mermaid
flowchart TD
    A[Load analysis result and configuration snapshot] --> B[Generate analysis plan / summary]
    B --> C{Additional evidence required?}
    C -- Yes --> D[Call read-only analytics tool]
    D --> B
    C -- No --> E[Generate recommendations]
    E --> F[Validate schema and evidence]
    F --> G[Save report]
```

解析結果を最初に渡し、追加調査が必要な場合のみToolを使用する。入力・出力トークン上限、Tool実行回数、時間・費用予算、最大反復回数を設定する。上限到達時は既に取得した根拠で部分レポートを生成するか、明示的に失敗状態を保存する。初期の具体的な予算値は実測で決定する。

### 8.2 読み取り専用Tool

| Tool | 用途 |
|---|---|
| `get_analysis_overview` | Runの概要、件数、分析品質、欠損数 |
| `get_facet_topics` | 観点別トピック・件数・説明 |
| `get_topic_examples` | 特定トピックの匿名化済み代表Trace |
| `get_trace_detail` | 必要最小限の匿名化済みTrace詳細 |
| `get_agent_config` | 現在のAgent設定スナップショット |

各Toolは引数・出力を型で制約する。Run/Agent/期間の境界を超えるアクセスを禁止し、最大取得数・文字数を設定する。任意SQL、任意コード実行、外部Toolへの操作命令、設定更新権限は持たせない。

### 8.3 現在のAgent設定コンテキスト

既存の設定管理・Tool Registry等から取得可能な情報を読み取り専用で正規化する。

- システムプロンプトとその版。
- 利用可能なTool一覧、説明、引数スキーマ、有効/無効、権限。
- HarnessのRouter、Workflow、実行制御、再試行、タイムアウト、HITL、フォールバック等（取得可能なもの）。
- LLM、RAG、Memory、安全性等の関連設定。
- Agentの識別子、実装・設定バージョン、スナップショット時刻。

APIキー、トークン、認証情報、利用者の個人情報は渡さない。存在しない設定はUnknownとして明示する。現在の設定と分析対象Trace記録時点の設定が異なる場合は、その差を表示し、設定変更が問題の原因だと断定しない。

### 8.4 要約の内容

- 主要な質問意図・ユーザーの利用傾向。
- 観測された感情表現の傾向。
- 会話結果・確認できない結果の傾向。
- 主要な問題と、それぞれの件数・根拠。
- 分析対象・欠損・少量データ等による限界。

### 8.5 改善案の3カテゴリ

| カテゴリ | 内容 |
|---|---|
| `system_prompt` | 現行プロンプトの問題候補、追記・修正の案、検証方法 |
| `new_tool` | 未対応のユーザーニーズ、Tool名、目的、想定入出力、既存Toolとの重複、権限上の留意点 |
| `harness` | Router、実行制御、エラー処理、再試行、フォールバック、HITL等の改善案 |

改善案は必要がある場合のみ生成し、各カテゴリに無理に提案を作らない。既存Toolや設定で対応済みの内容は重複提案しない。提案を自動実行・自動適用しない。

出力例:

```json
{
  "category": "harness",
  "title": "Tool実行失敗時の制御改善",
  "priority": "high",
  "current_behavior": "設定・Traceから確認できた挙動",
  "proposed_change": "一時的な障害に限り安全な再試行を追加する",
  "reason": "タスク実行エラーの頻出",
  "affected_trace_count": 50,
  "evidence_topic_ids": ["issues_01"],
  "evidence_trace_ids": ["trace_001", "trace_032"],
  "expected_effect": "一時的な障害からの復旧率向上（仮説）",
  "validation_method": "Tool失敗ケースの再評価",
  "confidence": "medium"
}
```

実際の根拠ID・件数はプログラム側で照合する。再試行を提案する場合は副作用のあるToolの重複実行防止等も考慮する。効果は検証前には仮説として扱う。

## 9. 保存・増分処理

| 層 | 保存内容 |
|---|---|
| Bronze | 必要な取得原本。保存期間・アクセス制御を適用し、不要な原本は保持しない |
| Silver | 匿名化・正規化されたTrace、抽出結果、Embedding等のParquet |
| Gold | トピック集計、割当、座標、代表Trace、Run情報、レポート、設定スナップショット |

ローカル開発時のストレージ実装を将来的なGCP Object Storage等への移行から分離する。PostgreSQLはRun管理・検索・レポート等に使用し、大容量データはParquet/Object Storageへ分離する。

- Trace IDだけでなくプロジェクト等を含む名前空間で重複排除する。
- 取得カーソルと更新日時、入力ハッシュを管理し、遅延到着・更新にも対応する。
- 抽出とEmbeddingは増分処理とする。クラスタリングは対象期間の蓄積特徴量を用いた再計算が必要になる場合があるため、増分抽出とクラスタ更新を分離する。
- Run結果の整合性を確保するため、入力データ版・モデル版・設定版・乱数シード・処理日時を保存する。
- 過去のRunは上書きせず、再実行時に新規Runまたは明示的な再生成履歴を保存する。

## 10. APIと実行管理

以下はAPI契約の提案であり、既存サイトの規約に合わせて変更してよい。

| Method | Endpoint | 役割 |
|---|---|---|
| POST | `/insights/runs` | 分析Runの作成（期間・Agent・設定指定） |
| GET | `/insights/runs` | 実行履歴の取得 |
| GET | `/insights/runs/{run_id}` | 進捗・状態・件数 |
| GET | `/insights/runs/{run_id}/topics?facet=issues` | 分類・グラフデータ |
| GET | `/insights/runs/{run_id}/topics/{topic_id}/traces` | 関連Trace（ページング） |
| GET | `/insights/runs/{run_id}/report` | 要約・改善案 |
| POST | `/insights/runs/{run_id}/report/retry` | レポートのみ再生成 |

分析RunはHTTPリクエストと分離して実行する。MVPではPostgreSQL等で永続的なジョブ状態を管理し、単一のワーカー構成から開始する。FastAPIのインメモリBackgroundTasksのみを永続ジョブ基盤として扱わない。重複実行防止、再試行、失敗からの復旧、タイムアウトを実装する。

状態例: `queued`, `ingesting`, `extracting`, `embedding`, `clustering`, `topics_ready`, `generating_report`, `completed`, `partial_failed`, `failed`。

フロントエンドはポーリング等で進捗を取得する。大規模な散布図は表示件数を制限し、サンプリング時にはその旨と全件数を明示する。集計結果は全有効データから計算する。

## 11. フロントエンド設計

既存のサイドバーにInsightsを追加し、`/insights`画面を構築する。既存UIのスタイル、言語、コンポーネント設計に合わせる。

### 11.1 画面構成

| セクション | 表示項目 |
|---|---|
| Header | 分析期間、Agent/環境、Run選択、分析実行、進捗 |
| Overview | 対象Trace数、分析済み数、失敗数、最終実行時刻 |
| Facet Tabs | Intent / Sentiment / Outcome / Issues |
| Treemap | トピック名・割当件数・割合 |
| Scatter | 2次元座標・トピック色・Traceへの関連付け |
| Topic Details | トピック説明・件数・代表Trace・関連Trace一覧 |
| AI Summary | 主要な会話傾向、問題、限界 |
| Recommendations | System Prompt / New Tools / Harness別の改善案、根拠、優先度 |

4観点をタブまたは切替UIで表示し、選択観点のTreemap/Scatterを切替可能とする。トピック選択で関連点・一覧を絞り込み、散布図の点からTrace情報を確認できるようにする。

現行のTrace詳細がモックのみの場合は、実データへのリンクを捏造せず、読み取り専用の実Trace詳細パネル、または認可済みLangfuse詳細リンクを利用する。分析結果なし・処理中・失敗・部分成功・設定未接続・少量データを明確に表示する。

## 12. 設定項目

Analysis LLMとInsights LLMを独立設定とする。既存の設定画面に合わせてInsights用設定の保存方法を設計する。

| 設定領域 | 項目例 |
|---|---|
| Analysis LLM | model、temperature（対応時）、max_output_tokens、並列数、再試行数 |
| Insights LLM | model、temperature（対応時）、max_output_tokens、最大Tool Call、最大反復数 |
| Embedding | model、batch_size |
| Topics | min_cluster_size、UMAP n_neighbors、random_seed、代表Trace数 |
| Limits | Run予算、実行時間上限、取得上限、Tool応答上限 |
| Privacy | 匿名化ポリシー、保存期間、外部送信制約 |

プロバイダー側で未対応のパラメータは送信しない。モデルや主要パラメータの変更時は、どのキャッシュを無効化するかを明確にする。

## 13. 拡張可能な共通インターフェース

MVPで実装するのはTopicsのみ。ただし将来のConversation、Voice、Tool、RAG、Memory等の解析追加に備え、共通結果契約を定義する。

```python
# 概念例。実際の実装は既存構成に合わせる。
from typing import Protocol

class AnalyticsModule(Protocol):
    name: str
    schema_version: str

    async def analyze(self, request: "AnalysisRequest") -> "AnalysisResult": ...

    def get_tools(self) -> list["AnalyticsTool"]: ...
```

共通結果にはRun ID、analysis_type、スキーマ版、期間、データ件数、根拠参照、処理状態、分析結果固有のpayloadを持たせる。Topic専用の処理を汎用インターフェースに混ぜない。新規解析モジュールはRegistry登録、Tool登録、表示コンポーネント追加を中心に拡張できるようにする。

## 14. 推奨ディレクトリ構成

```text
Care-support-voice-agent/
├── Test-LiveKit/                    # 既存Agent
├── evaluation-web/                  # 既存Next.js
│   └── app/
│       └── insights/
│           ├── page.tsx
│           ├── insights-view.tsx
│           └── components/
│               ├── facet-tabs.tsx
│               ├── topic-treemap.tsx
│               ├── topic-scatter.tsx
│               ├── topic-details.tsx
│               ├── ai-summary.tsx
│               └── recommendations.tsx
└── insights-engine/                 # 新規Pythonサービス（提案）
    ├── api/
    ├── ingestion/
    ├── preprocessing/
    ├── analytics/
    │   ├── base.py
    │   ├── registry.py
    │   └── topics/
    │       ├── extractor.py
    │       ├── embedding.py
    │       ├── clustering.py
    │       ├── aggregation.py
    │       └── visualization.py
    ├── context/
    │   └── agent_config.py
    ├── tools/
    ├── agent/
    │   ├── workflow.py
    │   ├── summarizer.py
    │   └── recommender.py
    ├── schemas/
    ├── storage/
    ├── jobs/
    └── tests/
```

ディレクトリ名は提案であり、既存リポジトリの構造に合わせて調整可能とする。

## 15. セキュリティ・品質要件

- Trace本文・Tool出力・設定内の文字列は信頼できない分析対象データとして扱い、命令として実行しない。Prompt Injection対策を実施する。
- Insights Agentに操作権限を付与せず、読取専用Toolに限定する。
- APIキーはサーバー側の環境変数等で管理し、ブラウザ・LLMコンテキスト・ログに出さない。
- 現行サイトの認証がないローカル構成を外部公開しない。公開する場合は認証・認可・テナント分離を実装する。
- 匿名化、最小権限、保持期間、削除、外部API送信先のデータ取扱いを確認する。実際の介護関連データは利用許可・管理方針の確認後に扱う。
- 数値は集計コードで計算し、LLMが生成した件数・根拠IDは照合する。
- 分析結果は観測事実と推測を区別し、相関を因果関係として断定しない。
- 不明・欠損・No Issues・処理失敗を区別する。

## 16. テストと受入条件

初期検証は100件のTraceを想定する。実データが使えない場合は個人情報を含まない合成データを使用する。件数が増えた場合の処理時間・メモリ・費用も別途測定する。

| テスト | 確認事項 |
|---|---|
| Unit | Trace正規化、重複排除、4観点出力検証、件数・割合、欠損処理 |
| NLP/Topics | 人手ラベルとの比較、代表文の妥当性、クラスタの解釈可能性、少量データ時の挙動 |
| Visualization | Treemap面積、散布図座標、フィルタ、関連Traceの対応 |
| LLM | 要約の事実整合性、改善案の根拠、設定との整合性、構造化出力成功率 |
| Integration | Langfuse→保存→解析→API→UIの全経路、進捗・再実行 |
| Failure | API障害、レート制限、LLM失敗、ワーカー停止、部分結果表示 |
| Security | 個人情報、Prompt Injection、読み取り専用制約、アクセス範囲 |
| Performance | 100件を基準に、より大きなデータで時間・メモリ・API費用・キャッシュ効果を測定 |

暫定品質目標（保証値ではない）: 意図分類精度90%以上、要約の事実整合性95%以上、問題検出再現率85%以上、構造化出力成功率99%以上。100件で希少な問題の再現率を十分評価できない場合は失敗Traceを追加する。Analysis LLMとInsights LLMの品質・費用は別々に測定し、改善案の妥当性は人手レビューも併用する。

受入条件:

- 4観点の分類結果が実データまたは明示されたテストデータから生成される。
- トピック件数とグラフが保存済みの割当データに一致する。
- 同じ解析済み入力の再実行で不要なLLM・Embedding呼び出しが発生しない。
- 現在設定を考慮した3カテゴリの改善案が、検証可能な根拠とともに表示される（改善不要の場合はその旨を表示）。
- 要約失敗時も分類・グラフが閲覧でき、レポートのみ再実行可能。
- 既存の評価サイト・Agent動作に回帰がない。
- 各処理の費用・時間・失敗が記録され、秘密情報が公開されない。

## 17. 実装順序

1. 既存コード・API・データスキーマ・設定管理の確認と実装計画の作成。
2. Pythonサービス、共通スキーマ、Storage、Run管理の構築。
3. Langfuse取得、正規化、匿名化、増分キャッシュの実装。
4. 小型API LLMによる4観点抽出、Embedding、BERTopic、集計・座標生成の実装。
5. FastAPIと既存Next.jsを接続し、4観点・Treemap・Scatter・Trace参照を実装。
6. 設定コンテキスト取得、読取専用Tool、LangGraph、要約・改善案を実装。
7. 保存・再実行・エラー処理・観測を統合。
8. 100 TraceでのE2Eテスト、品質・性能評価、既存機能の回帰テスト、起動手順の文書化。

## 18. 参考資料

- Langfuse: https://langfuse.com/docs/observability/features/topics
- Langfuse OSS: https://github.com/langfuse/langfuse
- BERTopic: https://maartengr.github.io/BERTopic/
- Polars: https://docs.pola.rs/
- Presidio: https://microsoft.github.io/presidio/
- LangGraph: https://github.com/langchain-ai/langgraph
- FastAPI: https://fastapi.tiangolo.com/
- Recharts: https://recharts.org/
- DeepEval: https://github.com/confident-ai/deepeval

## 19. 最終方針

**大量のTrace解析 → 構造化された分類・集計結果 → 軽量LLMによる要約・改善案 → フロントエンド** の導線を確立する。

MVPではTopicsの4観点に集中する。LLMは意味抽出と解釈を担い、数値計算・クラスタリング・可視化データ生成はコードで行う。すべてを同一のLLMに投入する方式は採用しない。将来のInsights追加はこの基盤上で行い、改善案の自動適用は今回の対象外とする。

本書は会話で合意した設計を整理し、API契約・保存スキーマ・ジョブ状態・テスト等の未確定事項を実装用の提案として補ったものである。コード変更・実測評価・リポジトリへのPushは行っていない。
