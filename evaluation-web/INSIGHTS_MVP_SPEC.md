# Voice Agent Lab — Insights MVP 実装設計書

対象リポジトリ: https://github.com/Itsuki911/Care-support-voice-agent  
対象サイト: `evaluation-web/`  
設計日: 2026-11-29  
改訂日: 2026-11-30  
状態: MVP設計（実装前）

## 1. Coding Agentへの指示

既存の評価サイトに、Langfuse Topics SDKを利用したConversation Insights機能を追加する。本書に従い、大量のTraceデータの取得・解析、分類結果の可視化、LLMによる要約・改善提案までを一貫して実装する。

実装開始前に既存の評価サイト、Langfuse接続処理、LiveKit Agent、設定管理、DeepEval評価、依存関係を確認する。既存の機能・UI・設定保存方式を尊重し、不要な変更を避ける。既存の実装と本書に差異がある場合は、実装上の判断と理由を記録する。API仕様・モデルの利用可否・ライブラリのライセンスは実装時に公式情報で確認すること。

## 2. 目的とスコープ

Langfuse Cloud HobbyをTrace管理・Topics解析の共通基盤として採用する。既存Traceと同じプロジェクト・リージョンを利用できるか実装前に確認し、接続先を無断変更しない。

- Langfuse TopicsでIntent、Sentiment、Outcome、Issuesの意味抽出・Embedding・クラスタリング・命名を実行する。
- Python Topics SDK（公開のread-only API）からトピック・要約・割当を取得し、独自UIで可視化する。
- 散布図は公開SDK/APIから座標を取得できる場合はそのまま使用し、取得できない場合のみEmbedding/UMAPで独自座標を生成する。
- 軽量LLMで要約とSystem Prompt / New Tool / Agent Harnessの改善案を生成する。現行Agent設定は読み取り専用で渡す。
- 結果・レポート・履歴を保存し、将来の解析モジュール追加に対応する。

独自の4観点抽出LLM、BERTopic、HDBSCAN、トピック命名処理、Jev、Self-hosted LangfuseはMVP対象外。Langfuse Topicsのモデル設定はCloud側で行う。改善案の自動適用・任意コード実行も対象外。

## 3. 技術スタック

| レイヤー | 採用技術 | 役割 |
|---|---|---|
| Trace管理・Topics解析 | Langfuse Cloud Hobby | 4観点抽出、Embedding、クラスタリング、トピック命名 |
| データ取得 | Langfuse Python SDK / 公開Topics REST API | 読み取り専用でTopics・要約・割当・必要なTrace取得 |
| バックエンド | Python / FastAPI / Pydantic | 取得、検証、共通スキーマ、API |
| Web / グラフ | 既存Next.js / React / TypeScript / Recharts | Treemap / ScatterChart |
| 集計 | Polars | SDK結果の整形、件数・割合、増分処理 |
| 保存 | PostgreSQL / Parquet / Object Storage | Run、結果、レポート、必要な大容量データ |
| 個人情報保護 | Presidio + 日本語向け認識ルール | 外部送信前の匿名化・秘匿情報除外 |
| 散布図（条件付き） | 公開座標優先 / Embedding API + umap-learn | 公開座標が取得不可の場合のみ自前で2次元化 |
| Insights Agent | LangGraph / LangChain Tools / OpenRouter | 要約・改善提案 |
| 品質・観測 | DeepEval / 独自テスト / Langfuse | 品質評価・実行観測 |

SDKのバージョンを固定し、Topicsのunstable APIをアダプターで隔離する。SDKに必要な公開エンドポイントが未実装の場合のみ公開REST APIを利用する。非公開UI APIの利用は禁止。

## 4. 全体アーキテクチャ

```mermaid
flowchart TD
    A[Existing Agent Trace] --> B[Langfuse Cloud Hobby]
    B --> C[Topics: four facets / embedding / clustering / naming]
    C --> D[Python Topics SDK / public REST API]
    D --> E[Normalize and validate topics / summaries / assignments]
    E --> F{Public scatter coordinates available?}
    F -- Yes --> G[Use native coordinates]
    F -- No --> H[Embed summaries / UMAP]
    G --> I[Polars aggregation and result storage]
    H --> I
    I --> J[FastAPI chart data]
    I --> K[Read-only analytics tools]
    K <--> L[LangGraph Insights Agent]
    M[Current Agent configuration snapshot] --> L
    L --> N[Summary and recommendations storage]
    N --> O[FastAPI report data]
    J --> P[Next.js Insights UI]
    O --> P
```

Topics解析はCloud側で非同期に実行される。独自バックエンドは解析開始を保証するものではなく、公開APIで取得可能な結果を同期する。レポート失敗時も取得済みトピックとグラフを表示できること。

## 5. データ取得と正規化

既存のLangfuse接続設定・認証情報を再利用する。Cloud上のTopicsを設定し、対象Traceのフィルタ、サンプリング、モデル接続、4観点の有効化を確認する。SDKの読み取りAPIは現時点ではcurrent live-mapのトピック・要約・割当が対象であり、任意期間のsnapshot作成・解析起動をSDKで実行できるとは仮定しない。Cloud UIで必要な設定を実施する。

- Facet、topic、summary、assignment、必要なTrace/Observation/Scoreを公開APIで取得する。実際のメソッド名・フィールド・ページングは固定したSDK版で確認する。
- プロジェクト、map、facet、topic ID、Trace ID、取得時刻、対象期間、割当状態、要約、取得可能な件数・座標を正規化する。
- 期間・Agent・環境のフィルタがAPIで対応しない場合は取得済みデータからの集計範囲を明示し、Cloudのクラスタ再生成と混同しない。
- APIのタイムアウト、429、認証・権限エラー、未解析・未割当、欠損、同期途中の更新を区別する。Insights自身のTraceを元の分析対象から除外する。
- CloudへのTrace送信前および追加の外部モデル送信前に匿名化・許可確認を行う。既に送信済みのデータが後処理で匿名化されたとはみなさない。実介護データの利用は承認後に限定する。

## 6. 4観点の意味抽出

| 観点 | 内容 |
|---|---|
| Intent | ユーザーの目的 |
| Sentiment | 発話から観測される感情・態度 |
| Outcome | 目的達成状況 |
| Issues | 会話・Agent処理上の問題 |

Cloud TopicsのSummary / Embedding / GroupingモデルをLangfuse側で設定し、独自Analysis LLMやJevは使用しない。分類ラベルを事前固定せず、Cloudが発見したトピック名・説明・要約・割当を使用する。公開APIの取得可能範囲に従い、同一map内では原則1 Traceにつき各facet最大1 topicというCloud側の仕様を維持する。未割当、未解析、取得失敗、根拠不足を混同しない。SDK取得結果のスキーマ検証とキャッシュを実装する。

## 7. トピック解析と可視化データ生成

### 7.1 座標取得の優先順位

1. 固定SDK版と公開REST APIのレスポンスを実際に検証し、散布図用の点座標がTrace/Facet/Topicに対応付けて取得可能か確認する。
2. 取得可能ならnative座標をそのまま使用する。UMAP・独自Embeddingは導入しない。
3. 取得不可の場合のみ、取得済みfacet要約を匿名化・検証してEmbedding APIでベクトル化し、umap-learnでfacetごとに2次元座標を生成する。既存ベクトルが公開APIで取得できるなら再利用する。
4. 独自座標はLangfuseの座標と一致する保証がないため、UIに独自投影と明示する。クラスタの所属・名称はCloudの割当を維持し、BERTopic/HDBSCANによる再分類は行わない。
5. サンプル不足・要約欠損・費用上限では散布図を非表示にし、Treemapを維持する。UMAP設定とモデル・入力ハッシュ・乱数シードを保存し再計算を抑える。

### 7.2 件数・割合

トピック件数は取得した割当のユニークTrace IDを集計する。分母は当該map/facetの取得可能な有効Trace数とし、未割当・未解析・取得漏れ・サンプリングの範囲を明示する。Cloud全体の数値とローカル取得部分の数値を混同しない。代表Traceは公開要約・割当から選ぶ。グラフ座標をLLMに生成させない。

### 7.3 共通結果スキーマ

Run ID、map ID、facet、取得時刻、対象期間、件数・分母・欠損数、topics（ID・label・description・trace_count・代表Trace ID）、points（trace_id・topic_id・x・y）、coordinate_source（native / local_umap / unavailable）、取得範囲・状態、schema_versionを保持する。CloudのトピックIDや座標が更新される場合に備えRunごとのスナップショットを保存する。

## 8. Insights Agent（要約・改善提案）

### 8.1 モデルと制御

Insights LLMにはGPT-6 Luna、Claude Haiku 5.5等の軽量APIモデルを候補とする。実際のモデルID・価格・構造化出力対応は実装時に確認する。Cloud Topicsのモデル設定と独自Insights LLMの設定は独立させる。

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

## 9. 保存・増分処理とHobby管理

| 層 | 保存内容 |
|---|---|
| Bronze | 必要最小限のSDK取得原本（保持期間・アクセス制御適用） |
| Silver | 正規化済みTopics・要約・割当、必要時のみEmbedding/座標のParquet |
| Gold | トピック集計、代表Trace、Run、レポート、設定スナップショット |

PostgreSQLでRun・同期状態・レポートを管理し、大容量データはParquet/Object Storageへ分離する。プロジェクト・map・facet・IDで重複排除し、取得時刻・データ版・ハッシュでキャッシュする。Cloud側の再グループ化で割当や名称が変わり得るため、同期時に差分・削除・更新を検証する。過去Runを上書きしない。

Cloud Hobbyは2026-11-30確認時点で月50,000 units、30日データアクセス、2ユーザー。Topicsの新規facet要約は1件1 unit（4 facetならTraceあたり4 units）、Trace等の利用分も同じプラン枠を消費し、モデルプロバイダー費用は別途発生する。実際の契約・制限・利用可能性は対象アカウントで確認する。Cloudのフィルタ・サンプリング・予算設定を活用し、初期100 Traceで検証する。上限に達する場合は同期/追加処理を停止または縮小し、有料プランへ自動移行しない。30日を超える履歴は許可されたローカル保存分のみ参照し、Cloudから取得できると仮定しない。

## 10. APIと実行管理

以下はAPI契約の提案であり、既存サイトの規約に合わせて変更してよい。

| Method | Endpoint | 役割 |
|---|---|---|
| POST | `/insights/runs` | 取得可能なTopics結果の同期Run作成（期間・Agent・設定指定） |
| GET | `/insights/runs` | 実行履歴の取得 |
| GET | `/insights/runs/{run_id}` | 進捗・状態・件数 |
| GET | `/insights/runs/{run_id}/topics?facet=issues` | 分類・グラフデータ |
| GET | `/insights/runs/{run_id}/topics/{topic_id}/traces` | 関連Trace（ページング） |
| GET | `/insights/runs/{run_id}/report` | 要約・改善案 |
| POST | `/insights/runs/{run_id}/report/retry` | レポートのみ再生成 |

同期RunはHTTPリクエストと分離して実行する。Cloud側のTopics実行をこのAPIが起動するとはみなさない。MVPではPostgreSQL等で永続的なジョブ状態を管理し、単一のワーカー構成から開始する。FastAPIのインメモリBackgroundTasksのみを永続ジョブ基盤として扱わない。重複実行防止、再試行、失敗からの復旧、タイムアウトを実装する。

状態例: `queued`, `syncing`, `awaiting_cloud_topics`, `normalizing`, `projecting_if_needed`, `topics_ready`, `generating_report`, `completed`, `partial_failed`, `failed`。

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

| 設定領域 | 項目例 |
|---|---|
| Cloud接続 | 既存base URL、project、認証情報参照、SDK版 |
| Topics同期 | map/facet、取得期間、ページサイズ、再試行、同期頻度 |
| Cloud管理 | Hobbyプラン、Cloud UI上のモデル・フィルタ・サンプリング（設定手順を文書化。読み取りAPIから変更しない） |
| Scatter | coordinate_source=auto（native優先）、条件付きEmbedding model/batch_size、UMAP n_neighbors/random_seed |
| Insights LLM | model、temperature（対応時）、max_output_tokens、最大Tool Call、最大反復数 |
| Limits / Privacy | Run予算、実行時間、取得上限、匿名化、保持期間、外部送信制約 |

独自Analysis LLM・BERTopic・HDBSCANの設定項目は作成しない。座標取得可能性は実装時に検証し、nativeが利用可能ならUMAP関連依存を導入しない。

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
    │       ├── sdk_adapter.py
    │       ├── normalization.py
    │       ├── projection.py          # UMAPは必要な場合のみ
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

初期100 Trace（実データが利用不可なら合成データ）でCloud Topicsの4観点・SDK連携を検証する。Cloud側モデルやプラン設定が利用不可ならブロッカーを明記し、独自分類で黙って代替しない。

- SDKの認証、ページング、公開スキーマ、map/facet、割当とCloud UIの照合、未割当・欠損・429・API変更。
- native座標取得可否の実測と記録。取得可能時はUMAP不要、取得不可時のみ独自投影を実行。座標欠損時もTreemap表示を維持する。
- 集計件数・割合・代表Trace・UIの整合性、取得範囲の表示。
- レポートの事実整合性、設定との整合性、根拠ID照合、読取専用制約、Prompt Injection・匿名化。
- 増分同期、重複排除、再試行、部分失敗、ワーカー停止復旧、Hobby利用枠・モデル料金・時間計測、既存機能の回帰確認。

要約失敗時もトピック表示を維持し、レポートのみ再実行可能とする。結果の一致は同じmap/facet・取得時点・対象集合で検証し、独自座標の完全一致は受入条件としない。

## 17. 実装順序

1. 既存Trace接続、Cloud Hobbyアカウント、リージョン、プロジェクト、Topics利用可否、モデル接続と費用を確認する。
2. Cloud UIでTopicsの4観点・フィルタ・サンプリングを設定し、100 Traceで初期解析する。
3. SDK版を固定し、公開Topics APIアダプター・同期Run管理・正規化・保存を実装する。
4. 公開座標取得の実測結果を記録する。native取得不可の場合のみEmbedding/UMAPを実装する。
5. Polars集計、FastAPI、既存Next.jsのTreemap/Scatter/Trace参照を実装する。
6. 現行Agent設定、読み取り専用Tool、LangGraph、要約・改善案を実装する。
7. エラー・増分処理・費用管理・プライバシーを統合し、E2E・回帰テストを実施する。

## 18. 参考資料

- Langfuse: https://langfuse.com/docs/observability/features/topics
- Langfuse OSS: https://github.com/langfuse/langfuse
- Langfuse SDK: https://langfuse.com/docs/api-and-data-platform/features/query-via-sdk
- Langfuse API: https://api.reference.langfuse.com/
- Langfuse Pricing: https://langfuse.com/pricing
- UMAP (conditional): https://umap-learn.readthedocs.io/
- Polars: https://docs.pola.rs/
- Presidio: https://microsoft.github.io/presidio/
- LangGraph: https://github.com/langchain-ai/langgraph
- FastAPI: https://fastapi.tiangolo.com/
- Recharts: https://recharts.org/
- DeepEval: https://github.com/confident-ai/deepeval

## 19. 最終方針

**Langfuse Cloud Hobby Topics → Python Topics SDK → 集計・可視化 → 軽量LLMによる要約・改善提案 → Insights UI** を確立する。

解析の主体はLangfuse Topicsとし、独自分類エンジンを作らない。公開座標を優先し、取得不可の場合のみUMAPを採用する。CloudアカウントでのTopics有効化・SDK実測・座標取得可否・実際の費用は実装前に検証する。本改訂は設計書のみの変更であり、Cloud設定やアプリコードは変更しない。
