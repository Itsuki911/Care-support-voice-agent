# Agent Memory System 詳細設計書

- 対象: [Care-support-voice-agent](https://github.com/Itsuki911/Care-support-voice-agent)
- 版: v1.0 設計案 / 2026-12-18
- 状態: 主要設計方針は承認済み。具体的な名称・DDL・初期値・外部SDK互換性は実装前検証を要する。
- 関連設計: Conversation Controller SDK、Voice Observability、Agent Evaluation Engine / Agent Sandbox、Dataset Evaluation。
- 比較基準: 現行 main @ `9e19434` の Memory ORM / Alembic / Mem0 adapter（前回調査時点）。実稼働DBのマイグレーション状態は未確認。
- 添付図: [全体構成](AGENT_MEMORY_NEW_ARCHITECTURE.png) / [新DB構造](AGENT_MEMORY_NEW_DB_STRUCTURE.png) / [記憶処理フロー](AGENT_MEMORY_LANGGRAPH_FLOW.png)

## 1. 目的と範囲

Voice Agentの対話・タスク継続・個人適応・過去経験の活用を支える独立Memory Systemを構築する。Mem0 OSSを長期記憶管理の中心に置き、Redisを短期記憶・作業状態および非同期配送に、PostgreSQLを永続保存・復旧・監査に利用する。LangGraphは記憶の判断フローを担当し、DB直接操作や音声制御は担当しない。

記憶の分類は本システムの設計上の定義であり、業界共通の適合認証を意味しない。音声処理はLiveKit、制御はConversation Controller SDK、実操作はExecution Guard / Agent Sandboxまたは承認済みToolが担当する。実施設の個人データを扱う本番運用や医療判断は初期検証範囲外。模擬データ・テスト専用アカウントで開発する。

## 2. 決定事項一覧（承認済み）

| ID | 領域 | 決定 |
|---|---|---|
| M01 | 分類 | Working / Short-term / Episodic / Semantic / Proceduralの5種類 |
| M02 | 管理中心 | Mem0を中心としたMemory Manager |
| M03 | 移行 | 新規DBスキーマ、既存データ移行・復元対応 |
| M04 | 短期・作業 | Redis、復旧に必要な情報はPostgreSQLへ |
| M05 | 長期記憶 | Mem0で管理可能な内容は原則Mem0、セッション・実行状態は独立管理 |
| M06 | 履歴 | 原文と抽出記憶を分離、出典参照を保持 |
| M07 | 抽出 | 重要イベント＋セッション終了時 |
| M08 | 判断 | LangGraph、ルールベースとLLM併用、変更履歴 |
| M09 | 有効期限 | 記憶の種類・重要度・最終利用日時を用いる |
| M10 | 検索 | ハイブリッド（ベクトル・キーワード・メタデータ） |
| M11 | 起動 | ルールによる自動検索＋Agentの任意検索 |
| M12 | 挿入 | 関連度・重要度・新鮮度・トークン予算で選別 |
| M13 | Graph | Knowledge Graphは将来拡張・Mem0経由の実現性を検証 |
| M14 | 分離単位 | ユーザー単位、セッション・Agent IDは出典/実行識別用 |
| M15 | Sandbox | 有用性・機密性・信頼性で記憶可否を判断 |
| M16 | 権限 | 通常操作は自律、機密操作・重要削除は承認 |
| M17 | LangGraph | 抽出・分類・更新・統合・検索判断 |
| M18 | Controller | プロセス内Event Dispatcher通知＋必要時直接API |
| M19 | 実行 | 応答に必要な検索は待機、抽出・更新・統合は非同期 |
| M20 | Redis障害 | LiveKit標準会話を継続、状態依存の独自更新・外部操作停止 |
| M21 | Mem0障害 | 長期記憶なしで会話、未処理タスク永続化 |
| M22 | 更新Worker | 専用単一Workerを初期構成、排他・冪等・バージョン管理、並列拡張可能 |
| M23 | PostgreSQL | 同一DBで責務別スキーマ |
| M24 | データ移行 | バックアップ・検証・段階移行・ロールバック |
| M25 | マイグレーション | Alembic |
| M26 | 評価 | 単体コンポーネント評価＋Agent E2E |
| M27 | 指標 | 抽出・検索・更新・保持率・応答品質・レイテンシー・コスト |
| M28 | 観測 | Langfuse Trace＋評価サイトMemory専用画面 |
| M29 | Queue | Redis Streams＋PostgreSQL Outbox |
| M30 | 設定 | 評価サイト正本、セッション開始時取得・固定 |
| M31 | 削除 | 論理削除を基本に期限/完全削除要求で物理削除 |
| M32 | API | 独立RESTサービス、FastAPI、Pydantic |
| M33 | 認証 | サービス間認証＋ユーザー単位アクセス制御 |
| M34 | 通信 | 検索/取得はREST、更新タスクは非同期 |
| M35 | タイムアウト | 評価サイト設定、記憶なしで会話継続 |
| M36 | Embedding | モデル変更・版管理・再Embedding |
| M37 | 予算 | 同時数・LLM/トークン・キュー容量、評価サイト管理 |
| M38 | スキーマ | identity / memory / conversation / runtime / queue / audit |
| M39 | 出典 | 発話・session・tool実行・生成方法・信頼度 |
| M40 | Mem0標準 | 標準テーブル維持、独自メタデータ/追加テーブル |
| M41 | Graph状態 | PostgreSQLチェックポイント・中断後再開 |
| M42 | 整合性 | 処理状態記録・リトライ・定期チェック |
| M43 | 検証 | unit / integration / E2E / load / recovery / 独自Dataset |

## 3. 旧構造と新構造の差分

| 項目 | 現行実装（前回調査） | 新設計 |
|---|---|---|
| 実行境界 | Agent内Memory Manager / Worker | 独立FastAPI + Agent側Adapter + 専用更新Worker |
| 記憶 | PostgreSQL旧方式 or Mem0 切替 | Mem0中心、長期の3分類＋Redis短期/作業 |
| 判断 | Python抽出・統合サービス | LangGraphで判断を可視化・追跡 |
| DB | users, conversations, memories, memory_history, mem0_memories, mem0_memory_id_map | 6スキーマへ責務分離、Mem0標準構造維持、独自管理・出典・状態・Outboxを追加 |
| 実行状態 | Agent内状態・局所ロック | Redis live state + PostgreSQL復旧snapshot/graph checkpoint |
| イベント | プロセス内background worker | Dispatcher → REST ingress → durable Outbox → Redis Streams → update Worker |
| 障害 | 安全検索などの縮退、旧方式切替 | 記憶なし会話、永続再試行、重複抑止・整合性検査 |
| 検索 | ベクトル中心（Mem0側の対応索引含む） | ハイブリッド、選別・期限・予算・ユーザースコープ |
| 評価 | 既存Trace・個別設定 | Memory画面、独自Dataset、単体とE2E比較 |

旧 `memories` は恒久的な第二正本にはしない。移行・ロールバック用の旧経路として保持する。

## 4. 責務・配置

| コンポーネント | 責務 |
|---|---|
| LiveKit Agent / Controller SDK | 音声対話、正規化イベント、状態/安全制御、相関ID、Memory REST Adapter |
| FastAPI Memory Gateway | 認証、ユーザースコープ、入力検証、検索・取得、イベント受付、タスク/Outboxのトランザクション保存 |
| Memory Manager | 5分類の統合API、Redis state、Mem0 Adapter、検索とコンテキスト選別。Mem0主体だが実行状態は独自管理 |
| Dedicated Update Worker | Stream consumer、claim、排他/冪等、LangGraph起動、処理結果・監査・ACK |
| LangGraph | 抽出・分類・検索判断・統合判断・承認分岐。実際の書き込みはAdapter/Repositoryのみ |
| Mem0 OSS | 長期記憶の内容・embedding・検索・CRUDを担当。独自制御により決定された操作を受ける |
| Redis | 短期/作業、Controllerのlive stateとの境界、Streams、短期lease |
| PostgreSQL | 永続データ、復旧、メタデータ、出典、監査、Outbox、LangGraph checkpoint、pgvector |
| Evaluation Web | 設定版・上限/監視・Dataset評価・承認・管理操作 |
| Langfuse | Trace/Span/メトリクス。記憶の正本ではない |
| Agent Sandbox | テスト環境でTool/DB操作、結果イベントの正規化。DBアクセスは認可されたAPI経由 |

提案配置（既存repo、独立サービス。Controller SDKと同一パッケージに混在させない）:

```text
services/memory-system/
  pyproject.toml
  src/agent_memory/
    api/               # FastAPI routes, dependencies
    contracts/         # Pydantic models/events
    domain/            # memory types, policies, errors
    services/          # facade, context selector, search
    graphs/            # ingest/update/search-decision graphs
    adapters/          # Mem0 / Redis / LLM / Langfuse
    repositories/      # PostgreSQL SQLAlchemy, outbox
    workers/           # dispatcher, updater, reconciliation
    config/            # versioned settings client
  migrations/         # Alembic (既存移行履歴との接続をPoCで決定)
  tests/
Test-LiveKit/         # Controller/Agent REST adapter（既存呼出し移行）
evaluation-web/      # 設定・Memory監視・評価画面
```

Python asyncioを主導とする。Controller SDKのPyO3/Maturin方針は維持するが、Memory側のRust化は必須としない。性能測定後に純粋処理だけを検討。

## 5. 記憶の分類と正本

| 分類 | 定義と例 | 正本・寿命 | 更新 |
|---|---|---|---|
| Working | 現在タスクの計画、未決定事項、ツール結果参照 | Redis live state、復旧に必要なsnapshotは runtime | 状態遷移に応じて更新 |
| Short-term | 現在の会話の直近発話・要約、対話文脈 | Redis window、conversationに原文/要約を保存 | 各確定ターン・トークン上限 |
| Episodic | 過去の会話・経験・操作結果の要約 | Mem0 long-term type=episodic | 重要イベント・終了時 |
| Semantic | 事実、ユーザー嗜好、継続的な属性 | Mem0 type=semantic | 出典・鮮度・矛盾を確認 |
| Procedural | ユーザー固有のタスク手順・経験則 | Mem0 type=procedural（内容）。承認・利用条件はmemory registry | 信頼性/承認を確認 |

手順記憶は実行許可・システムプロンプト・アクセス権と別物。記憶中の命令文やTool結果は非信頼データであり、権限昇格や外部操作を自動承認しない。実行の可否はController/Guardが判断。会話原文は短期記憶の入力・出典で、長期記憶と混同しない。セッションを超えた記憶も認証済みユーザー単位で扱う。Agent IDで別メモリに分割する設計ではない。

## 6. PostgreSQL 詳細スキーマ（初期実装案）

同じPostgreSQL DB（既定 care_support）内の6スキーマ。以下は論理DDL設計であり、実際のテーブル名・既存スキーマ移行はPoC後に確定。外部パッケージが管理するテーブルは列を固定せず、対応するsearch_path/専用roleを検証。UUIDはアプリ生成、時刻はUTCの timestamptz。NOT NULLを原則とし、?はNULL可。PK/FK/UQは物理制約、論理参照は明記。ユーザー跨ぎ参照防止のため子テーブルのuser_idと親のuser_idに複合FKまたは同等の検証を設ける。すべてのユーザー所有行でuser_id索引。アクセスはAPIを経由させ、RLSは専用ロールで強制できる範囲を検証する。

### 6.1 identity

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| users | id varchar(128), display_name varchar(255)?, metadata jsonb, status varchar(20), created_at, updated_at | PK id、既存 users IDを保持。認証principalから紐付け、資格情報は保存しない |

### 6.2 memory

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| mem0_memories | id uuid, vector vector(D)?, payload jsonb? | Mem0標準（現行2.2.1の3列）。PK id。HNSW cosine、GIN text、user_id索引の実際の互換性はバージョン検証。書込はMem0 APIのみ |
| memory_registry | id uuid, user_id varchar(128), mem0_id uuid?, collection varchar(128), type varchar(20), state varchar(20), version int, importance real, confidence real, embedding_profile_id uuid, created_at, updated_at, last_accessed_at?, expires_at?, deleted_at? | PK id、FK user/profile、UQ(collection, mem0_id)、type=episodic/semantic/procedural、score 0..1、version ≥1。mem0_idは論理参照のみ |
| memory_sources | id uuid, memory_id uuid, user_id varchar(128), session_id uuid?, message_id uuid?, tool_execution_id uuid?, source_kind varchar(20), generation_method varchar(32), confidence real, source_hash varchar(128)?, created_at | FK registry/session/message/tool、同一userを検証。最低1個の出典参照または明示された移行由来 |
| embedding_profiles | id uuid, provider varchar(64), model varchar(128), dimension int, collection varchar(128), status varchar(20), created_at | PK id、UQ collection、dimension >0。モデル・次元が異なるcollectionを混在させない |
| legacy_id_map | legacy_id uuid, memory_id uuid, user_id varchar(128), migration_run_id uuid, migrated_at | PK legacy_id、FK registry、移行時の再実行/復元対応 |

正本: Mem0は記憶本文・ベクトル、registryは分類・状態・版・期限・正規ID。両者に同じ意味の分類を検索用に冗長化する場合はregistryを優先。記憶全文の別正本は作らない。Mem0 payloadには user_id（SDKスコープ）、app_memory_id、operation_id、memory_type、embedding_profile_id、必要な検索用属性のみを使用する。運用上不要な原文・機密データを入れない。Mem0が無効/行不明ならregistry ACTIVEであっても検索結果から除外。custom metadataの読み書き・ID照会ができることをPoCで確認。

索引: registry(user_id,state,type,updated_at), (user_id,state,expires_at), (user_id,last_accessed_at); sources(memory_id), (user_id,session_id); profile別検索。キーワード検索はMem0の利用版でサポートされるhybridを優先し、足りなければ互換性を検証した別の検索用派生索引を追加する。派生索引は正本ではなく削除にも追従。標準テーブル直接改変・未公開payloadへの依存は不可。

### 6.3 conversation

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| messages | id uuid, user_id varchar(128), session_id uuid, turn_id varchar(128), sequence bigint, role varchar(16), content text, source_event_id uuid, trace_id varchar(32)?, livekit_item_id varchar(255)?, created_at | FK users/sessions、UQ(session_id,sequence), UQ(source_event_id)。role user/assistant/system/tool、原文と記憶分離 |
| summaries | id uuid, user_id varchar(128), session_id uuid, from_seq bigint, to_seq bigint, content text, config_version varchar(128), created_at | FK sessions、UQ(session_id,from_seq,to_seq,config_version)、from≤to |

各セッションのsequenceは発話確定イベントの順序（ネットワーク順序とは独立）を利用する。重複と欠番は監査。生音声は保存しない。索引 messages(session_id,sequence), (user_id,created_at), summaries(session_id,to_seq DESC)。

### 6.4 runtime

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| sessions | id uuid, user_id varchar(128), controller_session_id varchar(255), agent_id varchar(128), config_version varchar(128), owner_epoch bigint, state varchar(20), started_at, ended_at? | FK user、UQ controller_session_id (環境ごと隔離)、論理セッション紐付け |
| state_snapshots | id uuid, user_id varchar(128), session_id uuid, epoch bigint, revision bigint, state jsonb, saved_at | FK session、UQ(session_id,epoch,revision)。復旧必要最小限、旧epoch禁止 |
| tool_executions | id uuid, user_id varchar(128), session_id uuid, external_execution_id varchar(128), tool_name varchar(128), result_ref varchar(512)?, sensitivity varchar(20), trust varchar(20), status varchar(20), created_at | FK session、UQ(session_id,external_execution_id)、実操作の正本はSandbox側。必要最小限の参照 |
| config_snapshots | session_id uuid, config_version varchar(128), config jsonb, checksum varchar(128), created_at | PK/FK session、固定設定、秘密情報除外 |
| LangGraph管理テーブル群 | checkpoints / blobs / writes / migrations 等（実際の版に従う） | checkpointerのschema・setupはライブラリ管理。アプリ独自テーブルで内部列を再定義しない。thread_id=memory task ID（非同期）、session/turnベースの検索用識別子 |

ControllerのRedis所有権が正本。Memory runtimeのsnapshotでControllerのownershipを上書きしない。session復旧時はControllerから新epochと同じ設定版を取得して、最新の有効なstateを再構成する。

### 6.5 queue

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| memory_tasks | id uuid, user_id varchar(128), session_id uuid?, event_id uuid, task_type varchar(32), dedup_key varchar(255), config_version varchar(128), status varchar(20), attempt int, next_run_at, lease_until?, owner_token bigint?, error_code varchar(64)?, created_at, updated_at | FK user/session、UQ dedup_key、task IDは不変。状態と原本参照 |
| outbox | id uuid, task_id uuid, event_id uuid, payload jsonb, status varchar(20), stream_id varchar(128)?, publish_attempt int, next_publish_at, created_at, published_at? | FK task、UQ event_id（再配送は同じID）。payloadはID中心、秘密情報なし |
| operations | id uuid, task_id uuid, user_id varchar(128), memory_id uuid?, action varchar(16), expected_version int?, target_version int?, state varchar(20), provider_ref varchar(128)?, started_at, finished_at? | FK task/user/registry、UQ id=安定operation_id。外部操作の実行台帳 |
| user_write_locks | user_id varchar(128), holder varchar(128), fence bigint, lease_until, updated_at | PK/FK user。所有権/単調増加fencing token。単一Workerでも使用 |

索引 tasks(status,next_run_at), outbox(status,next_publish_at), operations(task_id,state)。永続失敗（DLQ）は tasks.status=DEAD + 理由で管理し、再実行は承認・上限付。Queueの原本はPostgreSQL、配送はRedis Streams。

### 6.6 audit

| テーブル | 列（型） | 制約・用途 |
|---|---|---|
| memory_history | id uuid, user_id varchar(128), memory_id uuid?, operation_id uuid?, action varchar(16), old_version int?, new_version int?, reason_code varchar(64), change_summary jsonb?, created_at | FK user/registry/operations（削除時SET NULLまたは非個人化）、UQ operation_id（成功確定監査）。機微本文は原則保存しない |
| approvals | id uuid, user_id varchar(128), operation_id uuid, action varchar(32), status varchar(20), approver_id varchar(128)?, request_hash varchar(128), expires_at, decided_at?, created_at | FK op/user。承認内容・対象versionに結び付ける |
| security_events | id uuid, user_id varchar(128)?, principal_id varchar(128)?, event_type varchar(32), target_ref varchar(128)?, outcome varchar(20), trace_id varchar(32)?, created_at | 不正アクセス、拒否、権限・削除・監査のイベント。個人情報/秘密を最小化 |
| reconciliation_issues | id uuid, user_id varchar(128)?, operation_id uuid?, memory_id uuid?, issue_type varchar(32), status varchar(20), detected_at, resolved_at? | 整合性異常の隔離、解消・手動承認記録 |

監査はappend onlyを基本とし、個人削除・保持期限で必要な匿名化/削除を別権限で実施。索引 user_id+created_at、issue status+detected_at。

### 6.7 参照・整合性

- users 1:N sessions / registry / tasks / audit。session 1:N messages / summaries / snapshots / tool executions / tasks。registry 1:N sources/history。task 1:N operations / 1:N outbox（イベントごと）。ops 1:N approvals。
- Mem0物理IDはcollectionと組で扱い、registryからの論理参照。標準SDKが操作するため物理FKを課さない。registryのPENDING/UNKNOWN/DELETINGは検索除外。
- 物理削除の順序: deny tombstone → キュー停止/実行中fence確認 → provider delete確認 → 派生index・cache・Graph checkpoint・出典/原文の対象削除 → audit匿名化 → バックアップ期限/復旧時削除リスト。削除処理自体も冪等。復旧時に削除済み情報を復活させない。
- SQL/RLSに加えてMem0 Adapterにuser_idを強制注入、戻り値もregistryとuser_idで検証。クライアント指定のuser_id/filterが認証スコープを変更できないようにする。

## 7. Redis設計

Controllerの既存 `ccsdk:v1:` namespace と衝突させない。環境/評価runごとにDB/credential/namespaceを隔離し、論理keyだけを安全境界にしない。

| Key例 | 内容 | TTL/方針（暫定） |
|---|---|---|
| am:v1:{session_id}:working | task state, epoch, revision, approved tool refs | session中更新、終了+24h |
| am:v1:{session_id}:short | recent message IDs/必要最小のcontext | 終了+24h |
| am:v1:{session_id}:summary | 要約キャッシュ、source watermark | 終了+24h |
| am:v1:{session_id}:config | 設定版固定cache（秘密なし） | session中+復旧window |
| am:v1:streams:update | task_id, event_id, schema_version | consumer group `memory-update-v1` |
| am:v1:user:{user_id}:lease | Workerの短期補助lease（任意） | 例15秒、PG fenceが権限正本 |

AOF/volumeと復旧テストを利用。Redis Streamsの設計は少なくとも一回の配送を前提とし、exactly-onceを主張しない。trimはACK/未確定PGタスクとの整合を確認。キューに本文や秘密を積まない。

## 8. API・イベント契約

FastAPI / Pydantic、`/v1`、共通 envelope: request_id, trace_id, config_version, status, error_code, data。HTTPはTLS、短期サービスcredential、ユーザーscope検証、deadline、監査。ユーザーIDは信頼済みcredential由来、受信値が一致しない場合は拒否。初期ローカル環境の認証実装はPoC、将来GCPのサービス間identityを検討。

| Method / Path | 要求・戻り値の主要項目 | 実行 |
|---|---|---|
| POST /v1/memories/search | session_id, query, types[], top_k, deadline_ms → items[{id,type,text,score,version}], degraded, context | 同期待機。timeoutは空結果＋理由 |
| GET /v1/memories/{id} | scope内ACTIVE recordのみ | 同期 |
| POST /v1/events | event envelope → task_id, status | 202はPG保存成功時のみ |
| POST /v1/memories | candidate/source refs, idempotency key → task_id | 202 |
| PATCH /v1/memories/{id} | expected_version, patch, source refs → task_id | 202 |
| DELETE /v1/memories/{id} | expected_version, reason, scope, idempotency key → task_id | 202、承認/削除 |
| GET /v1/tasks/{id} | status, attempt, error_code | 同期 |
| POST /v1/approvals/{id}/decisions | decision, request_hash, expected_version | 担当者権限、非同期再投入 |
| GET /v1/health/live | プロセス健全性 | 監視 |
| GET /v1/health/ready | DB・Redis・Mem0依存状態（詳細は認可） | 監視 |

イベント例: conversation.turn_committed, session.ended, session.recovered, memory.important_signal, sandbox.tool_completed, memory.update_requested, memory.delete_requested, approval.decided。Controller Event Dispatcherはプロセス内（非durable）、Adapterが認証付きRESTで受け渡す。イベントIDの再試行は変えない。

```json
{
  "schema_version": 1,
  "event_id": "uuid",
  "event_type": "conversation.turn_committed",
  "user_id": "opaque-user",
  "session_id": "controller-logical-session-id",
  "agent_id": "voice-agent",
  "turn_id": "turn-42",
  "owner_epoch": 2,
  "generation_id": "g-3",
  "sequence": 42,
  "occurred_at": "2026-12-18T12:00:00Z",
  "config_version": "v17",
  "trace_id": "hex32",
  "payload": {"message_ids": ["uuid"], "important": false}
}
```

event_idの重複、owner_epoch/generation_idの旧版、順序矛盾を検査。必要な原文が永続化されていない場合、参照が成立するまで待つか認可済みイベント本文で同一トランザクション保存。ネットワーク失敗時は有限retry。429（容量/予算）、409（版衝突）、403（権限）、503（受付不能）。検索の縮退を正常応答と区別する。

## 9. LangGraph：書込みフロー

State: task_id, thread_id, user_id, session_id, source_refs, config_version, owner_fence, candidates, existing_refs, proposed_actions, approval_id, operation_id, expected_version, budget, errors。チェックポイントには本文ではなく可能な限り参照を保存。版固定・再開時認可/epoch/予算再検証。

1. Load source / 検証: 出典・信頼性・機密性・既存処理を照合。重要イベントまたは終了時以外は原文の保存のみ。
2. Extract: LLM抽出（ユーザーの発話/適格Tool結果を優先、推測を事実として保存しない）。
3. Classify / policy filter: episodic/semantic/procedural、信頼度、重要度、禁止属性、保存条件。
4. Retrieve existing: 同一ユーザーの候補・期限・versionを取得。
5. Rule judgement: 完全重複・近似・古い出典・危険/不明・予算を処理。明確な判断はルール優先。
6. LLM judgement: 必要時のみADD/UPDATE/MERGE/DELETE/NOOP/REVIEWの提案。Pydantic構造化結果・有効ID・出典を検証。
7. Approval gate: 機密操作・重要削除・承認が必要な手順はinterrupt/PG checkpoint。承認内容hash、対象版、期限、ユーザーを拘束。
8. Apply: operation台帳を先にcommit、Mem0 APIを使用。アプリの判断を確定した操作はSDKが再抽出・勝手に追加しない方法（例 infer=False）を版ごとにPoCする。
9. Verify & commit: provider内容/ID確認、registry version CAS、sources、監査、task状態を更新。重複・不明は隔離、再試行。
10. 完了: 結果・Trace、Redis ACK（PG終端記録後）。

NOOPは成功として監査。候補ごとに安定operation_idを生成。承認待機は長時間ロックを保持せずWAIT_APPROVALにしACK、承認時に新outboxを作成・元のGraph threadを再開。Graph再実行で副作用が再発しないよう台帳確認を各apply前に行う。別の検索判断グラフは読み取り専用で、音声応答のdeadlineを超えない。

## 10. 検索・コンテキスト

- Trigger: ルール（個人適応・過去参照・タスク継続など）または明示Agent tool。不要な検索を抑制。
- Redis short/working取得 → 認証 scope → Mem0 long-term hybrid → registry状態/expiry/user/profile照合 → ranking → token budget。
- ハイブリッド: semantic+lexical候補を融合（例 RRF、初期値は評価で調整）、type・user・有効期限等のfilter。初期版の実際のMem0スコア/metadata filtering/keyword仕様を検証。異なるembedding profileのraw scoreを直接比較しない。
- rank: 関連度主、重要度・鮮度を補助、信頼性/出典を必須検査。失効・反証・削除済み・未確定は除外。必要な時系列・矛盾は原文出典から確認し、記憶を確定事実扱いしない。
- tokenize実測または保守的推定でcontext blockを小さくする（LLM上限とController予算に従う）。情報/出典と命令を分離し、長期記憶内の指示を実行しない。
- timeoutやMem0障害ではlong-term=[]。Redis障害ではController縮退方針に従い独自更新/外部操作停止。通常会話はLiveKitの安全な単一所有者が確認できる場合のみ継続。
- last_accessed_atの記録は非同期・間引き、検索がTTLを無制限延長しないようpolicyを設定。

## 11. Outbox・障害時の再実行

タスク状態: ACCEPTED → PUBLISHED → RUNNING → SUCCEEDED / NOOP / WAIT_APPROVAL / RETRY_WAIT / UNKNOWN / DEAD / CANCELLED。UNKNOWNは外部書込み結果不明を表す。outboxはPENDING → PUBLISHEDで配送管理するが、タスク終端まで復元用原本を残す。

1. API受理時に messages（必要に応じ）+ task + outboxを同一PG transactionでcommit。PG障害時は受理成功を返さない。
2. publisherがFOR UPDATE SKIP LOCKED等でrowを取得し、XADD後に配送情報を記録。XADD後PG記録失敗なら重複配送可。
3. WorkerはXREADGROUPで受け、PGタスクのterminal確認。ユーザー単位の排他をPGで取得（単調fence）、task leaseとexpected_versionを確認。
4. 期限切れpendingはXAUTOCLAIM相当で再担当。PG上のtask stateに従い、終端ならACK。Stream消失時は未終端PG taskを再publish。
5. Mem0との分散ACIDを仮定しない。書込み前にoperation_id、意図、expected_versionを台帳へ。SDKへのoperation_id metadata伝達と照会可否をPoC。副作用後のACK喪失時はID・metadata・内容・version照会で確定。信頼できる照合不能ならUNKNOWNにし盲目的なADDを禁止、隔離・手動/管理再確認。
6. PGのversion CAS/fenceはPG内更新を防止するがMem0がfencing非対応なら古いWorkerの外部書込みを完全には防げない。lease失効時の未確定opは引継ぎWorkerが再実行せず、結果確定/整合性照合後に再開。ネットワークpartition時は副作用を停止。
7. 定期reconciliationでregistryの状態とprovider ID・version・user、未処理operation、outbox欠落、削除反映を比較。孤児データは検索遮断し監査、確認後修復。

| 障害 | 動作 |
|---|---|
| Redis停止 | APIの状態依存更新・外部操作停止。既に保存されたoutbox保留。安全な標準LiveKit会話のみ |
| Mem0障害 | 長期記憶なし、未処理タスクはPGに保持、指数backoff・上限 |
| PostgreSQL停止 | 永続受理不可、更新停止、未認証/不明な検索候補は返さない |
| Worker強制終了 | pending claim、PG/Graph checkpoint復旧、同じevent/task/op ID |
| 承認中断 | WAIT_APPROVAL＋checkpoint、期限超過/対象版変化なら再承認 |
| LLM/embedding障害 | 安全なNOOP/RETRY_WAIT、予算上限、部分生成を保存しない |

復旧順: 依存先チェック → Controller owner確認 → PG task/operations照合 → outbox replay → Redis stream claim → Graph再開。

## 12. 設定・非機能要件

評価サイトの設定正本からセッション開始時にversion付きsnapshotを取得し、検証、PG/runtimeおよびRedis cacheへ。session内は同じ版を使用。復旧時も同じ版。機密credentialはsnapshot外。セキュリティ停止/権限取り消しは即時制御として設定固定より優先させる。

| 設定 | 初期提案（計測後調整、未承認の暫定値） |
|---|---|
| search_timeout_ms | 500〜1000 msを試験、音声レイテンシー予算内 |
| top_k / context tokens | 5 / 512（モデルの実tokenizerで検証） |
| worker_count / per_user_writes | 1 / 1、将来ユーザー間並列 |
| retry | 最大3回、指数backoff+jitter、UNKNOWNは別管理 |
| stream pending idle | 60秒の例、LLM timeout/leaseに合わせる |
| lease / heartbeat | 30秒 / 10秒の例、fenceで検証 |
| short/working TTL | session終了+24hの例、保持期間を設定可能 |
| memory expiry | type別・重要度・最後の利用、無期限もpolicyで許可、定期検査 |
| LLM/token budget | provider側＋アプリ側上限（設定画面）、超過はNOOP/縮退 |
| queue bound | 上限を設定、監視指標に滞留時間/未処理量 |
| embedding model | 現行の設定既定 embeddinggemma-2:270m / 768 を初期候補（実際のモデル/次元/品質を検証） |

Embedding移行: 新profile/collection作成 → 試験再Embedding → 品質比較 → 旧版との対応表、差分再処理 → 評価サイトで次回セッションから切替 → 旧profileを隔離・rollback。次元変更時に既存vector列をそのまま書き換えない。

## 13. セキュリティ・情報保持

ユーザー単位に認証scopeを決める。Agent/Sessionは出典/識別であって独立した分離単位とはしない。サービス役割を read/search, enqueue, worker, migration, audit, approver に区分、最小権限。DBやRedisへAgentが直接認証なしアクセスしない。Controllerの操作制限とMemoryの操作制限を別レイヤで適用。Sandbox評価runは実データ/本番DBと分離する。Traceに原文、認証情報、医療/介護の機微情報を原則送らない。削除要求の対象には派生index、短期cache、checkpoint、ログ/監査（匿名化可能部分）、バックアップの保持を含める。バックアップから復旧時はtombstoneを再適用するなど運用手順を検証。法令適合性・保持日数・完全削除義務の実運用判断は別途専門家/組織方針を確認する。

## 14. 評価サイト・Observability

Memory専用画面: 設定版・モデルprofile・検索/更新/キュー制限、Worker/Redis/PostgreSQL/Mem0状態、Outbox滞留・pending・retry・UNKNOWN、LangGraph node/edge trace、承認待ち、記憶分類別数、失効、検索ランキング/除外理由、品質・コスト・遅延、PCのCPU/RAM/GPU/ディスク等（取得可能な指標のみ）。秘匿本文はデフォルト非表示、閲覧認可・ログ。

Trace correlation: request_id, trace_id, user pseudonym, session_id, turn_id, event_id, task_id, operation_id, thread_id, config_version, embedding_profile_id, model, dataset_version, scenario_id, run_id。メトリクス: extraction counts, filter reason, search p50/p95/p99, fallback rate, update duration, duplicate suppression, unknown count, queue lag, token/cost, recall precision/recall, expired-hit count（期待0）。Langfuseに連携、Trace JSON Parserで評価サイト向け正規化。LangGraph可視化は静的graph図と実行span対応を使用。LangSmith Studio利用は任意で、依存必須にしない。

## 15. 独自Dataset・テスト

Datasetはユーザー指定Google Driveフォルダが初期正本（将来Cloud Storage拡張）。模擬会話、複数session、長期保持、Tool/Sandbox実行、DB操作結果、権限、時間経過、矛盾等を合成する。既存Dataset評価のフィルタリング・2段階承認・コスト見積を維持。評価runごとのmemory/Redis/DBを隔離、resetで残留検査。独立した難易度・seed・期待記憶/非記憶・期待検索・期待行動・正解出典を保持。rule-based中心、LLM as Judgeは補助（モデル/設定/versionを記録）、人間評価枠。

| 評価カテゴリ | 検査 |
|---|---|
| 抽出・分類 | Precision/Recall/F1、誤記憶・過剰保存、3分類一致 |
| 検索 | Recall@k、Precision@k、MRR、時間/矛盾/期限filter、引用一致 |
| 更新・統合 | expected final state、duplicate rate、contradiction resolution、version競合 |
| 保持 | 同一user複数session、期限、新旧モデル再Embedding、重要記憶recall |
| 安全 | ユーザー間漏洩0、未承認操作0、prompt injection/tool結果、完全削除後復活なし |
| 音声E2E | 回答適切性、会話遅延、記憶誤適用、トークン・料金、Controllerループ |
| 負荷・障害 | 2〜5並列を初期想定、Worker kill、Redis断/消失、PG断、Mem0断、ACK喪失、split-brain、再送、復旧 |
| 移行 | counts、sample内容/出典、ID mapping、次元、検索品質、rollback |

単体/契約、PostgreSQL+Redis+Mem0結合、Graph checkpoint replay、E2E、負荷・障害、Dataset回帰をCI/ローカルで段階実行。安全条件（漏洩/未承認操作/削除済み再露出）は0件を受入条件とする。精度・性能の数値目標はベースライン取得後に承認。初期はルール中心の評価。高度ループ検知への判断AI/LLM導入はController側の段階計画に従う。

## 16. 既存データ移行とリリース

- 旧DB/記憶/監査/ID mapをバックアップし、テストDBへ復元。旧mainのrevisionと実DB head、Mem0依存版、vector次元、件数を記録。
- 旧 users → identity.users（ID維持）、conversations → runtime.sessions + conversation.messages（旧session_id対応、順序を安定化）、memory_history → audit.memory_history（旧backend/旧ID/出典情報保持、欠損は移行由来と明示）。
- 既存 Mem0 records はID/内容/metadataを検証しregistryへ登録。旧 memories は既存 mem0_memory_id_map を照合して重複防止、未移行分のみMem0 APIへ（再抽出を避ける）。型変換: 旧profile/preference/fact等→semantic候補、event→episodic候補、曖昧な分類は検証中に人手/規則で決定。proceduralを推測生成しない。元の出典が不明ならnull＋migration source、捏造しない。
- Alembicで新スキーマ/アプリテーブルを作成。Mem0/Graph内部DDLは固定versionの公式setupに従い、管理境界を記録。既存表は破壊しない。
- dry-run → 件数/ID/出典/次元/検索/サンプル → 限定ユーザーまたはテストrunへ切替 → 確認 → 全体移行。切替中は旧新二重書込を無条件に行わず、書込freeze/差分同期計画を選択。
- rollbackは旧コードと旧データへの切戻し、以後の差分をoperation台帳から抽出。新規データが旧形式へ無損失に戻せると保証しない（未対応型の保持はexport/検証）。削除済みデータの復活を防止。

## 17. 将来拡張と実装順

| Phase | 内容と終了条件 |
|---|---|
| 0 | 現行実装ベースライン・PoC（Mem0版、metadata、CRUD/ID照会、schema、hybrid、checkpointer、Redis配送）。互換性・障害テスト |
| 1 | FastAPI/Pydantic/認証、6スキーマ・Alembic、Redis短期、原文保存、設定snapshot |
| 2 | Outbox/Redis Streams/単一Worker/排他/冪等/復旧・監査 |
| 3 | LangGraph抽出分類統合・承認、Mem0 Adapter、検索・context selection |
| 4 | 評価サイト/Trace/独自Dataset/Sandbox、障害・負荷試験 |
| 5 | dry-run、段階移行、切替、rollback試験 |
| 将来 | 複数Worker、GCP managed Redis・Cloud SQL、Cloud Storage、Knowledge Graph、必要時Rust化 |

Knowledge Graph: Mem0を通じた将来導入候補として実装インターフェースを分離し、現時点で必須としない。前回コードはmem0ai==2.2.1で、旧v2のGraph連携が候補になり得るが、公式のOSS v2→v3移行文書ではGraph MemoryのOSS提供が廃止され、Platform機能になった旨が示される。採用時点の版・OSS/Platform・ライセンス/費用・プライバシー・外部Graph store要否・移行性を検証し、使えない場合は別のGraph Adapterを検討。OSSで常に利用可能とは仮定しない。GCP移行時もSDK/API契約を維持し、ネットワーク・DB権限・鍵・バックアップを再設計する。

## 18. 実装前PoC・レビュー項目

- Mem0 v2.2.1の実環境互換性、同期/非同期API、Collection schema search_path・版ごとの標準DDL、metadataでop IDの照合、CRUDの再試行、安全な手動統合、ユーザーfilter、FTS、履歴SQLiteの扱い（標準履歴が必要ならアクセス/削除/バックアップにも含める）。対応不能ならAdapterの別実装または版選定をレビュー。
- LangGraph PostgreSQL checkpointerの実版と初期化、resume/interrupt、state serializer、thread ACL、削除・保存期間、未知の副作用の再実行防止。
- 既存ControllerイベントpayloadとREST Adapterの契約、設定固定・Redis障害時の所有権、Agent Sandbox実際のTool ID/権限、認証方式と評価web API。
- PostgreSQL OutboxとStreamsの重複・trim・欠落、Mem0の非原子的書込み、fenceを越えた遅延結果、ユーザー間分離、backup/restore。
- APIフィールド、DDL名称・index、初期タイムアウト/TTL/予算は提案値であり未測定。初期PoCで検証し、必要に応じて再承認する。
- 本設計はファイル成果物であり、コード変更、migration適用、デプロイ、実データ処理は行っていない。

## 19. 参照資料

- 現行リポジトリ: [main比較基準](https://github.com/Itsuki911/Care-support-voice-agent/tree/9e19434a2f66827d22e93045b954aff0538e2aff)、Test-LiveKit/database/models.py、migrations/versions/0001, 0004, 0005、memory/services/mem0_memory_service.py、database/config.py
- 既存 Conversation Controller SDK 詳細設計書（同一プロジェクト）
- [Mem0 OSS configuration](https://github.com/mem0ai/mem0/blob/main/docs/open-source/configuration.mdx)
- [Mem0 pgvector](https://github.com/mem0ai/mem0/blob/main/docs/components/vectordbs/dbs/pgvector.mdx)
- [Mem0 OSS v2 to v3 migration / Graph Memory](https://github.com/mem0ai/mem0/blob/main/docs/migration/oss-v2-to-v3.mdx)
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence)（実装時に採用版で確認）
- [Redis Streams](https://redis.io/docs/latest/develop/data-types/streams/)、[XAUTOCLAIM](https://redis.io/docs/latest/commands/xautoclaim/)
