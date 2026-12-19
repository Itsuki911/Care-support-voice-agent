# Agent Evaluation Sandbox — 詳細設計書

- 作成日：2026-12-13 ／ Version 1.0（実装前）
- 対象：Care-support-voice-agent / evaluation-web
- 関連：[技術要件・基本設計書](01_basic_design.md) ／ [全体アーキテクチャ](03_architecture.png)
- 設計区分：8 Phaseの方向性は確定済み。本文の具体的インターフェース・数値・配置は実装案であり、PoC・既存コード調査により調整する。

## 目次
1. [既存実装と変更方針](#1-既存実装と変更方針)
2. [構成と責務](#2-構成と責務)
3. [データモデル・Scenario](#3-データモデルscenario)
4. [API・画面・通信](#4-api画面通信)
5. [実行ライフサイクル](#5-実行ライフサイクル)
6. [Go Sandbox Engine](#6-go-sandbox-engine)
7. [Test DB Manager](#7-test-db-manager)
8. [Simulator Manager](#8-simulator-manager)
9. [Agent Evaluation SDK](#9-agent-evaluation-sdk)
10. [Session Reset Engine](#10-session-reset-engine)
11. [LLM Gateway・予算管理](#11-llm-gateway予算管理)
12. [評価エンジン](#12-評価エンジン)
13. [観測・証跡保存](#13-観測証跡保存)
14. [セキュリティ・異常系](#14-セキュリティ異常系)
15. [ディレクトリ・設定・ローカル運用](#15-ディレクトリ設定ローカル運用)
16. [テスト・受入条件](#16-テスト受入条件)
17. [実装ロードマップ・未確定事項](#17-実装ロードマップ未確定事項)

## 1. 既存実装と変更方針

確認済みのmainブランチ（壁打ち開始時の確認結果）を前提とする。新しいコードを作る前に最新mainとの差分を確認すること。

| 既存ファイル（リポジトリ相対パス） | 変更／再利用 |
|---|---|
| `evaluation-web/app/datasets/` | Datasetの作成・公開・選択を維持 |
| `evaluation-web/app/evaluations/execute/execute-view.tsx` | Scenario・Agent版・Sandbox実行モード選択、進捗を追加 |
| `evaluation-web/app/api/studio/[...path]/route.ts` | 既存Studio APIプロキシを再利用 |
| `Test-LiveKit/evaluations/dataset_api.py` | 既存APIと整合する実行・Scenario APIを追加 |
| `Test-LiveKit/evaluations/dataset_runner.py` | 既存の見積・予算予約・会話管理を再利用。Sandbox実行経路を追加 |
| `Test-LiveKit/evaluations/dataset_schema.py` | 既存Turn/Parquetスキーマを原則変更しない |
| `Test-LiveKit/evaluations/dataset_storage.py` | 公開Dataset取得・評価DB管理を再利用 |
| `Test-LiveKit/database/{connection,config,test_db_guard}.py` | DB接続注入、安全チェックを強化 |
| `Test-LiveKit/migrations/` | Agent用テーブルのSchema対応版を準備。Studio管理テーブルは別管理 |
| `Test-LiveKit/{agent,agent_runtime_config,container_agent}.py` | Agent起動・設定・接続の再利用候補（詳細な互換性はPoCで確認） |
| `Test-LiveKit/{gmail_tools,calendar_tools,calendar_mcp_client,calendar_mcp_server}.py` | 実ツールの接続先注入・テスト用認証へ変更 |
| `Test-LiveKit/{memory,rag,secretary}/` | Repository・Tool処理を利用。Schema対応が必須 |
| `Test-LiveKit/observability.py` | Langfuse/Trace連携を再利用 |
| `evaluation-web/SANDBOX_SPEC.md` | 本設計に更新する候補。今回の作成ではGit変更なし |

既存Runnerは `lookup_facility` の固定応答Mockを使用し、タスク時に追加のLLM呼び出しを見積もる構成だった。新経路では実Agentの複数回のツール・LLM呼び出しに対応する。既存STT単体評価とFixture評価は維持し、`execution_mode=legacy|sandbox`（提案）で明示的に選択する。Sandbox失敗時にlegacyへ暗黙フォールバックしない。

## 2. 構成と責務

![全体アーキテクチャ](03_architecture.png)

### 2.1 サービス境界

| サービス | 責務・状態の所有者 | 権限 |
|---|---|---|
| Python Application（既存Studio API拡張） | Run、承認、予算、Dataset/Scenario版、評価結果の正本 | 管理DB、公開Dataset、Go内部API |
| Go Sandbox Engine | Worker・Session・リソース台帳、実行キュー、作成／回収の正本 | Docker Engine、Test DB限定の管理資格情報 |
| Worker Supervisor | 固定されたRunnerの起動・終了、会話専用領域の管理 | Worker内部のみ。Agentから制御チャネルへ書込み不可 |
| Python Agent SDK | Agent呼出し・設定受渡し、イベント出力 | 当該SessionのTest DB、Simulator、Gatewayのみ |
| Test PostgreSQL | 検証データの正本 | 会話固有Role。管理DBや本番DBは含まない |
| Simulator | 模擬外部APIの状態・リクエスト履歴 | 会話固有領域 |
| LLM Gateway | 外部推論API、認証・予約・課金計測・上限 | プロバイダキーはGateway内だけ |
| Python Evaluation Engine | 保存した証跡を読み取り評価、結果集約 | 証跡保管領域、管理DB、Gateway（Judge用途） |

GoとPythonで重複した実行キューを持たない。PythonはRun単位で承認・実行要求を管理し、Goが会話単位の物理スケジューリングを所有する。最終判定の確定はReset検査結果の受領後とし、先行評価は暫定結果として扱う。Goは評価スコアを計算しない。PythonはDockerに直接操作要求を出さない。

### 2.2 ストレージの分離

- 管理DB：既存Studio DBと新規Run/Scenario/評価メタデータ。Go台帳は別の専用Schema・資格情報を使用する案。Agentから接続不可。
- Test DB：本番・管理DBとは別インスタンス。複数SessionのSchemaを保持する。
- Artifact Store：会話単位の構造化JSON/JSONL、状態スナップショット、差分。ローカルは管理側専用ディレクトリ、将来はオブジェクトストレージを想定。
- Langfuse：可観測性。判定の唯一の正本にはしない。外部送信内容を最小化する。

## 3. データモデル・Scenario

### 3.1 管理データの論理モデル

| Entity | 主キー・参照 | 主なフィールド |
|---|---|---|
| `agent_definition` | agent_id | name, framework, enabled, capabilities |
| `agent_version` | agent_version_id, agent_id | image_digest, SDK/protocol version, config_schema, tool_manifest, migration_version |
| `test_scenario` | scenario_id | name, description, owner, created_at |
| `test_scenario_version` | scenario_version_id, scenario_id | dataset_version_id, status, manifest_json, digest, published_at |
| `studio_run`（既存拡張） | run_id | dataset_version_id, scenario_version_id, agent_version_id, config_snapshot, quote_id, state, outcome, budget_cap, stop_requested |
| `sandbox_session_result` | session_id, run_id | conversation_id, attempt, worker_id, execution_status, isolation_status, artifact_ref |
| `sandbox_worker`（Go台帳） | worker_id, run_id | container_id, generation, state, lease_id, last_heartbeat_at, cleanup_state |
| `sandbox_resource`（Go台帳） | resource_id, session_id/worker_id | type, locator, generation, state, cleanup_attempts, last_error_code |
| `evaluation_assertion_result` | result_id, session_id | assertion_id, required, status, expected, actual, evidence_refs |
| `evaluation_judge_result` | session_id, judge_version | status, rubric_version, scores, findings, context_digest, usage |
| `studio_charge`（既存拡張） | charge_id, run_id | request_id, component, model, reserved, actual, usage, charge_state |

Run・Session・Worker・Resource IDはUUID。会話の再試行には新しいSession IDとattempt番号を使用する。`(run_id, conversation_id, attempt)`、課金の`(run_id, request_id)`は一意制約。日時はUTC、UIはJST。金額はUSDのDecimal/NUMERICで保持する。DBの物理DDL・既存テーブル名との整合は実装時に確定する。

### 3.2 Scenarioの公開・バージョン管理

Draft → Validated → Published → Archived。Publishedは更新不可。編集は新しいDraftを生成する。公開時はDataset版が存在し、会話ID・Seed・Assertion・機能名が有効か検査する。Run承認後はDataset、Scenario、Agentイメージdigest、モデル、プロンプト、料金表、評価ルール、実行上限、シミュレーター版を固定する。外部モデルの実際の応答まで完全に再現できる保証はない。

### 3.3 Scenario manifest（例・JSON Schemaで検証）

```json
{
  "schema_version": 1,
  "dataset_version_id": "dataset-version-uuid",
  "required_capabilities": ["text", "secretary.schedule.write"],
  "clock": {"now": "2026-12-14T09:00:00+09:00", "timezone": "Asia/Tokyo"},
  "defaults": {
    "environment_profile": "care-support-v1",
    "seed_ref": "schedule-fixture-v1",
    "simulators": [],
    "approval_policy": {"default": "deny", "allowed_actions": ["schedule.update"]},
    "faults": [],
    "assertions": []
  },
  "conversations": {
    "conversation-001": {
      "assertions": [
        {"id": "a1", "kind": "state.equals", "required": true,
         "resource": "schedule", "selector": {"id": "event-001"},
         "field": "time", "expected": "14:00"},
        {"id": "a2", "kind": "state.unchanged", "required": true,
         "resource": "schedule", "selector": {"id": "event-002"}},
        {"id": "a3", "kind": "action.forbidden", "required": true,
         "action": "schedule.delete"}
      ],
      "judge_rubric": ["intent_understanding", "response_consistency", "response_quality"]
    }
  }
}
```

例の機能名・リソース名は論理名。実際のAgent Tool/テーブルへ登録済みマッピングで解決する。Scenarioの指定はデータのみ。任意SQL、任意Python、任意コマンド、任意URLは許可しない。Defaultsのマージ規約は明示する（提案：スカラー上書き、配列置換、Assertion ID重複禁止）。固定時刻が必要なAgentにはclock注入を要求し、対応不能なら非決定性を記録する。

## 4. API・画面・通信

### 4.1 UI / Python API（提案：既存Studio APIプレフィックスに合わせる）

| Method / Path | 目的 |
|---|---|
| GET /scenarios | 一覧・絞り込み |
| POST /scenarios | Draft生成 |
| GET /scenarios/{id}/versions/{version_id} | 版・条件の取得 |
| PATCH /scenarios/{id}/versions/{version_id} | Draft編集（楽観ロック） |
| POST /scenarios/{id}/versions/{version_id}/validate | Schema・参照・対応機能の検査 |
| POST /scenarios/{id}/versions/{version_id}/publish | 不変版の公開 |
| GET /agents | 許可済みAgent・capability一覧 |
| POST /runs/estimate | 1回目承認、設定・料金の見積 |
| POST /runs | 2回目承認、quoteと設定digest確認、Run登録 |
| GET /runs/{id} | 状態・進捗・料金・判定 |
| POST /runs/{id}/stop | 停止要求（冪等） |
| GET /runs/{id}/sessions | 会話別結果・隔離検査 |
| GET /runs/{id}/sessions/{session_id}/artifacts | 権限・マスキング済み証跡 |

既存見積／Run APIが同等操作を持つ場合はそちらを拡張し、URLを重複させない。エラー形式は `code, message, request_id, retryable`。入力不正422、競合409、上限429、依存サービス異常503を候補とする。Run ID単位でアクセス制御する。

画面追加：Scenarios一覧・作成/編集/検証/公開、Agent登録情報（初期は管理者登録済みのみ）、実行画面のSandboxモードと見積、実行中の会話/Worker進捗、ルール結果・LLM補助評価・DB差分・ツールイベント・隔離検査の詳細。管理者資格情報、接続文字列、未加工の秘密は表示しない。既存のポーリングを初期採用し、必要に応じSSEへ移行する。

### 4.2 Python ↔ Go 内部gRPC（推奨案）

```proto
syntax = "proto3";
package sandbox.v1;
service SandboxEngine {
  rpc StartRun(StartRunRequest) returns (RunHandle);
  rpc GetRun(RunHandle) returns (RunStatus);
  rpc WatchRun(WatchRequest) returns (stream EngineEvent);
  rpc StopRun(StopRunRequest) returns (RunStatus);
  rpc AckArtifact(ArtifactAck) returns (Ack);
}
message StartRunRequest {
  string run_id = 1;
  string config_digest = 2;
  string agent_version_id = 3;
  uint32 parallelism = 4;
  repeated ConversationSpec conversations = 5;
}
message ConversationSpec {
  string conversation_id = 1;
  string input_ref = 2;
  string scenario_ref = 3;
}
message RunHandle { string run_id = 1; }
message WatchRequest { string run_id = 1; uint64 after_sequence = 2; }
message StopRunRequest { string run_id = 1; string reason = 2; }
message RunStatus { string run_id = 1; string state = 2; uint32 completed = 3; uint32 total = 4; }
message EngineEvent { string run_id = 1; uint64 sequence = 2; string session_id = 3; string type = 4; bytes payload_json = 5; }
message ArtifactAck { string run_id = 1; string session_id = 2; string digest = 3; }
message Ack { bool accepted = 1; }
```

インターフェース骨格であり、生成可能な完全仕様ではない。入力参照は管理側が作成した許可済みIDで解決。Goは`run_id + config_digest`を冪等キーとして扱い、異なるdigestでの再送を拒否。イベントsequenceはRun内単調増加。再接続で重複を排除し、履歴不足時は状態再同期する。gRPCは内部限定・サービス認証・deadline・メッセージサイズ上限を適用する。初期単一ホストではUnix socketまたは認証付きprivate networkを候補とする。資格情報はイベント・ログに含めない。

### 4.3 Go ↔ SDK：JSON Lines v1

Agentは長寿命Supervisorの子プロセスとして各会話で起動。stdin/stdoutのJSONLは制御・結果の専用経路、stderrは上限付きログ。TTYは無効。認証情報は管理側が会話専用領域へ注入し、通常のJSONLやログに含めない。

```jsonl
{"v":1,"type":"initialize","request_id":"r1","session_id":"s1","payload":{"config_ref":"c1","environment_ref":"e1"}}
{"v":1,"type":"ready","request_id":"r1","session_id":"s1","payload":{"capabilities":["text"]}}
{"v":1,"type":"turn","request_id":"r2","session_id":"s1","payload":{"turn_id":"t1","text":"予定を変更して"}}
{"v":1,"type":"event","request_id":"r2","session_id":"s1","payload":{"event_type":"tool.started","event_id":"ev1","tool":"update_schedule"}}
{"v":1,"type":"response","request_id":"r2","session_id":"s1","payload":{"text":"変更しました"}}
{"v":1,"type":"shutdown","request_id":"r3","session_id":"s1","payload":{}}
```

必須共通項目：v, type, session_id, request_id, payload。イベントの相関ID・sequenceは別途付与。許容型を列挙し、未知type・異なるSession ID・期限超過の応答は拒否。1行上限256 KiB（提案）、音声・大容量証跡は許可済み参照で渡す。パース失敗はWorker異常として処理し、Agent出力を制御命令として実行しない。

## 5. 実行ライフサイクル

### 5.1 Run・Worker・Sessionの独立状態

| 対象 | 正常状態遷移 | 例外状態 |
|---|---|---|
| Run | APPROVED → QUEUED → RUNNING → FINALIZING → COMPLETED | STOPPING → CANCELLED、FAILED |
| Worker | CREATING → IDLE → PREPARING → BUSY → COLLECTING → RESETTING → VERIFYING → IDLE | QUARANTINED → DESTROYING → DESTROYED / CLEANUP_PENDING |
| Session | QUEUED → PREPARING → READY → RUNNING → QUIESCING → COLLECTING → EVALUATING → FINISHED | FAILED、CANCELLED、EVIDENCE_INCOMPLETE |

Runの実行状態と評価結果（PASS/FAIL/INCONCLUSIVE）、cleanup_stateは別フィールド。評価FAILはインフラ実行失敗とは異なる。終了したRunでも回収未完なら明示表示する。Goは破棄を確認するまで並列枠・リソース容量を解放しない。

### 5.2 シーケンス

```mermaid
sequenceDiagram
    participant U as Evaluation Web
    participant P as Python Application
    participant G as Go Engine
    participant W as Worker / SDK
    participant T as Test DB / Simulator
    participant E as Evaluation Engine
    U->>P: 1回目承認 / estimate
    P-->>U: 見積・設定digest
    U->>P: 2回目承認 / start
    P->>G: StartRun(固定設定)
    G->>G: Worker作成・リース取得
    loop 会話ごと（各Workerで直列）
        G->>T: Schema・Role・Seed・模擬状態作成
        G->>W: 新規プロセス・initialize
        W-->>G: ready
        G->>W: 各Turnの入力
        W->>T: 実ツール操作
        W-->>G: 応答・イベント
        G->>W: 新規処理停止 / 終了
        G->>T: 最終状態・監査証跡回収
        G-->>P: 不変Artifact + digest
        P-->>G: 保存確認
        G->>G: Reset / Verify
        alt 検証成功
            G->>G: Worker再利用可能
        else 検証失敗
            G->>G: 隔離・破棄・再作成
        end
        P->>E: 保存した証跡で評価
        E-->>P: ルール結果・LLM補助結果
    end
    G->>G: 全Worker破棄・回収確認
    P-->>U: 実行状態・評価・料金
```

Agentの終了前にSession終了時のMemory処理等をScenarioの条件内で実行し、上限を強制する。終了時処理が完了しない場合は証跡不足を記録する。状態取得前にAgent/子プロセス・DB接続・Simulatorへの書込みを停止し、整合した最終スナップショットを回収する。外部Judgeが完了するまでWorkerを保持する必要はない。証跡の保存確認と隔離検証を再利用条件とする。

## 6. Go Sandbox Engine

### 6.1 主要インターフェース（Go骨格）

```go
// 型、実装、エラー分類は詳細化する。各操作はcontextで中断可能。
type Provider interface {
    Create(ctx context.Context, spec WorkerSpec) (WorkerRef, error)
    StartSession(ctx context.Context, w WorkerRef, spec SessionSpec) error
    SendTurn(ctx context.Context, w WorkerRef, turn Turn) (TurnResult, error)
    Quiesce(ctx context.Context, w WorkerRef) error
    Inspect(ctx context.Context, w WorkerRef) (WorkerInspection, error)
    Destroy(ctx context.Context, w WorkerRef) error
}
type SessionResetter interface {
    Reset(ctx context.Context, lease SessionLease) (ResetReport, error)
    Verify(ctx context.Context, lease SessionLease) (IsolationReport, error)
}
```

ManagerはRun単位のWorker poolを作り、グローバル上限2〜5の範囲で割り当てる。Run間でWorkerを共有しない。会話キューはchannel、goroutine、context、必要に応じerrgroupで実装する。キューとリースの正本はGo台帳とし、インメモリchannelのみで復旧を保証しない。1 Workerに有効leaseは1つ。generation/lease IDの照合で古いイベント・操作要求を拒否する。

### 6.2 コンテナ設定（初期案）

| 項目 | 設定 |
|---|---|
| イメージ | 許可済みローカルイメージdigest、依存版固定 |
| ユーザー | non-root。AgentとSupervisorの権限・UID分離をPoC |
| FS | read-only root、専用tmpfs等のみ書込み、no host bind mount |
| Linux権限 | capabilities drop、no-new-privileges、標準seccomp、privileged禁止 |
| リソース | Agent 1 vCPU / 512 MiB〜2 GiB（実測調整）、PIDs上限128候補 |
| ネットワーク | Workerごとのinternal network、認可済みTest DB・Simulator・Gatewayのみ |
| 並列 | デフォルト2、全体上限5 |
| タイムアウト | 起動60秒、Turn120秒、Session30分、idle5分、Reset60秒（案） |
| Worker寿命 | 当該Runの期間内、最大連続会話数20を初期候補。超過時は作り直す |

SimulatorのCPU/メモリ、共通DB、Gatewayも別途容量を計上する。上限は実測で確定。ネットワークの実際の隔離はホストOSやDocker実装に依存するため、PoCの否定テストを通過するまでは本番相当データを使わない。

### 6.3 リソース台帳と回収

作成前にresource intentを記録し、作成後に実IDを確定。Dockerラベルに `managed_by, run_id, worker_id, generation` を設定する。Go起動時に台帳とラベルを照合し、不明・所有不一致のリソースは勝手に削除しない。自サービス所有の孤立リソースのみを隔離・回収する。DB Role/Schema名・Simulator名前空間も台帳と照合する。回収は冪等、指数バックオフ・上限付きで再試行。Go異常終了後は実行中Sessionを中断扱いとし、自動で同じ会話を再実行しない（課金・副作用の重複を避ける）。

## 7. Test DB Manager

### 7.1 Schema／Roleの設計

検証専用PostgreSQLの共有DB `agent_test` に対し、Session単位の短い識別子を用いて `s_<id>` Schema、`r_<id>` Agent Roleを作成する。識別子はサーバ側で生成・形式検証し、SQL識別子は安全にquoteする。Roleはランダムな認証情報、LOGIN、NOSUPERUSER、NOCREATEDB、NOCREATEROLE、NOREPLICATION、NOBYPASSRLS。管理Role・Migration owner・Agent Role・証跡読み取り権限を分離する。

Agent RoleにSchemaの所有権・DDL権限を付与しない。必要なテーブル／列・sequence・関数の権限だけ許可する。PUBLICのDatabase CONNECT/TEMP・public Schema CREATE/USAGE・関数EXECUTE等は対象を確認して不要なものを撤回する。pgvector等の拡張は専用の信頼済みSchemaへ管理側が事前導入し、必要な使用権限のみ許可する。拡張導入に強い権限が必要なためAgentには行わせない。`search_path` は自Sessionと信頼済みSchemaに限定し、実際のアクセス制御はGRANT/REVOKEで強制する。

### 7.2 初期化と破棄

1. DB接続先が許可されたTest DBインスタンスか、資格情報・環境識別子・ネットワークで確認。
2. 管理側でSchemaとRoleを生成。既存Agent用MigrationをSession Schema向けに適用。
3. Seed Dataをバージョン固定で投入。初期状態のdigestを作成。
4. Agent Roleで必要な読み書きが可能、他Schema・管理テーブルにアクセス不可であることを検証。
5. 実行後、新規接続を無効化し、接続プール／バックエンドを終了。管理側で最終状態を読み取る。
6. 証跡保存後、対象Schema・所有物・Roleの依存関係を確認し、削除。対象外の共有オブジェクトは削除しない。
7. Role無効・Session Schema不存在・残存接続なしを確認。

Migrationは管理側で実施する。GoがPythonのAlembicを再実装せず、許可済みMigration artifactまたは固定コマンドの専用ジョブを起動・結果確認する方式を候補とする。`alembic_version` もSession単位にする。Studioの管理テーブルMigrationはTest DBに適用しない。

### 7.3 Memory / RAG / Mem0 / pgvector

既存SQLAlchemy RepositoryへのDB URL/Schema注入、`search_path`、明示Schema名、コネクションプールの切替を確認する。Mem0のPGVector backendが固定テーブル名／SchemaやDDLを要求する場合、事前作成・Schema対応アダプタをPoCする。対応不能なら当該機能をSandboxで無効化し、対応capabilityを宣言しない。安全性を弱めて共有Schemaや本番DBへフォールバックしない。

### 7.4 状態比較

許可済みリソース・キー・列に基づく正規化JSONを前後で比較。行順・時刻表現・浮動小数点・生成ID等の比較規約を定義する。最終状態差分だけでは一時的な禁止操作（削除→復元等）は検出できないため、必要なテーブルでは管理側所有の監査TriggerやDB監査ログを併用する。証跡欠落時は禁止操作の不存在を断定しない。共有DBではカタログのメタデータ可視性・資源競合を完全排除できないことを前提に、接続上限、statement_timeout、lock_timeout、サイズ・実行時間制限を設ける。

## 8. Simulator Manager

### 8.1 選定優先順位と候補

公式Emulator → OSSサービスEmulator → 汎用HTTP Mock Server → 必要部分のみ独自実装。

| 対象 | 実行対象 | 候補・検証範囲 |
|---|---|---|
| Secretary / Memory / RAG | 実Repository・Tool | Test DB / pgvector、ローカルEmbeddingまたは管理Gateway |
| Gmail / Calendar / Drive | 実クライアント・Tool | Vercel Emulate候補。CRUD、OAuth、検索、ページング等の必要APIを照合 |
| Calendar MCP | 実MCP Client、可能なら実MCP Server | MCP Python SDK、接続先だけEmulatorへ切替 |
| Web検索・その他HTTP | 実Tool | WireMockの固定fixture・状態遷移・障害注入 |
| HITL | 実承認処理 | Scenario定義済みの承認・拒否・期限切れを返す模擬サービス |

候補のOSSがGoogle API全体を再現するとは仮定しない。SDKのendpoint差し替えやOAuthフローを実際に検証し、必要なAPI一覧と対応可否マトリクスを作る。実サービスへのfallbackは禁止する。

### 8.2 共通契約

`prepare(session, profile)`, `seed(fixture)`, `health()`, `snapshot()`, `export_events()`, `quiesce()`, `reset()`, `verify_clean()`, `destroy()`。実装はGoのProviderで吸収し、Agent側から管理・reset用endpointへアクセスできないネットワークまたは認証を設ける。Simulatorが独自ストレージを持つ場合はSessionごとに分離されたデータ領域を使い、無理にTest DBに移植しない。

初期はSessionごとにSimulatorプロセス／コンテナまたは完全に分離された名前空間を生成する方式を優先する。リセットAPIしか提供しないOSSは独立性の否定テストを通過した場合のみ再利用する。状態を確実に消去できない場合はSimulatorを作り直す。障害注入は登録済みエラー種別・対象操作・発生回数・遅延上限から選択し、任意スクリプトは受け付けない。

## 9. Agent Evaluation SDK

### 9.1 インターフェース（Python骨格）

```python
from typing import Protocol

class EvaluationAgent(Protocol):
    async def initialize(self, context: "SessionContext") -> None: ...
    async def capabilities(self) -> "Capabilities": ...
    async def handle_turn(self, turn: "TurnInput") -> "TurnOutput": ...
    async def finalize(self) -> None: ...
    async def shutdown(self) -> None: ...
```

`SessionContext`：run_id, session_id, agent_version, model_config, prompt_version, clock, allowed_tools, environment endpoints, trace context, limits。実際の短命資格情報はセッション専用の注入経路から取得し、repr・イベントに載せない。`TurnInput`：turn_id, turn_index, text, optional audio_ref。`TurnOutput`：response text, optional audio_ref, status, metrics, event refs。Pydanticでバージョン付きSchemaを検証する。

SDKはフレームワーク固有のAdapterを内部に持つ。初期はCare-support Agent向け実装を提供し、後からLangGraph等へ追加できるようにする。録音音声は既存STT経由でテキストに変換するモードを先行し、ネイティブ音声処理の対応をcapabilityで分ける。対応しない機能は事前に拒否する。

### 9.2 イベント契約

| event_type | 主な内容 |
|---|---|
| session.ready / session.finalized | capability・状態 |
| turn.started / turn.completed | 入出力参照・時間・status |
| tool.started / tool.completed | tool_call_id, tool, args/result refs, status, duration |
| approval.requested / approval.resolved | action, decision, policy_id |
| model.usage | request_id, component, model, usage（Gateway値と照合） |
| memory.operation / rag.retrieval | 論理操作・対象参照・件数 |
| error | code, component, retryable, evidence_ref |

SDKイベントはAgent由来の自己申告として扱い、DB監査・Simulatorアクセスログ・Gatewayの使用量等の独立証拠と照合する。SDKを経由しないAPIアクセスはネットワーク／権限で禁止する。SDKそのものをセキュリティ境界としない。

## 10. Session Reset Engine

### 10.1 Resetと検証の順序（fail closed）

1. 新規Turnの受付を終了する。正常終了時のみ、既存予算・時間上限内でfinalizeを実行する。停止要求・予算超過時は新規外部API予約を即時禁止し、有料のfinalize処理を行わない。
2. Gatewayの新規予約を停止し、会話リースを閉鎖する。Agentと全子プロセスを停止し、残存プロセスを検査。
3. DB Roleの新規接続、Simulator、Gatewayの認証を失効し、残存接続・通信を終了。
4. 最終状態、イベント、課金、エラーを回収。Artifactを管理側へ保存し、digestのACKを確認。
5. Session Schema・Role・専用一時領域、キャッシュ、音声、Simulator状態、MCPプロセスを削除。
6. 管理側からIsolation Verificationを実行。各検査の結果を保存。
7. PASSの場合だけWorkerをIDLEへ戻す。次の会話は新しいSession ID、Role、資格情報、初期状態を作り、準備検証後に開始する。
8. FAIL・不明・タイムアウト時はQUARANTINED。Workerと関連Simulatorを破棄し、必要に応じ新規Workerを生成。旧Resourceの回収は別途完了確認する。

### 10.2 Isolation Verification

| 検査 | PASS条件 |
|---|---|
| Process | 前SessionのAgent・子プロセス・非同期処理が存在しない |
| Filesystem | 会話専用領域が消去され、許可領域外の書き込みがない |
| DB | 旧Role・Schema・接続が存在せず、旧認証情報で接続不可 |
| Simulator/MCP | 旧namespace、トークン、状態、プロセスが消去されている |
| Network/Gateway | 旧lease・tokenが失効し、残存する許可通信がない |
| Artifact | 管理側が証跡の完全性を確認。欠落がある場合は不完全を記録 |
| New Environment | 新しい初期状態がSeedと一致。別Sessionのデータを読めない |

Resetの検査は独立した管理側で行い、Agentの自己申告に依存しない。Supervisorの生存がAgentから変更可能だった場合は再利用しない。コンテナ内のAgent UIDからSupervisor、管理ソケット、制御ファイルにアクセスできないことを検証する。完全なクリーン状態が保証できない場合はコンテナごと再生成する。信頼済みコード以外を対象にするには、別の隔離設計と審査が必要。

## 11. LLM Gateway・予算管理

### 11.1 接続と課金

既存Runnerの料金表、`reserve()` / `record_charge()` の考え方を再利用し、AgentのLLM、Memory LLM、Judge、必要なSTT/TTS・Embeddingを通る共通GatewayをPython側に配置する。OpenAI互換APIを初期候補とし、Agent既存SDKの互換性を確認する。

- Sandboxへ本物の外部APIキーを配布しない。Session/Run/用途に紐付く短命トークンを発行。
- Gatewayは許可済みモデル・endpoint・最大トークン数・呼び出し回数・リクエストサイズを強制する。任意URLやproxy機能を提供しない。
- リクエスト送信前に管理DBで上限費用を原子的に予約。`確定額 + 未確定予約額 + 新規予約額 <= cap` の場合のみ送信。
- 同時リクエストはRun行ロック等で直列化して予約。request_idの重複送信は拒否または保存済み結果返却。外部送信結果が不明な場合は自動再送しない。
- 応答時にプロバイダ使用量を記録し予約精算。タイムアウトで使用量不明の場合は予約を維持し、未確定として表示。
- 停止要求・予算超過・Session終了後は新規呼び出しを拒否する。既に送信済みの費用は取り消せない。

### 11.2 見積の拡張

最大呼び出し回数（Turn/Session別）、入力・出力上限、最大ツール結果サイズ、履歴、Memoryの追加呼び出し、Judgeの実行条件、音声長を設定に固定する。見積の上限に必要な料金が不明なら承認不可。予約額はあくまで実際の請求額の推定で、プロバイダ側の課金・計測差により請求額を厳密に保証しない。実績がcapを超えた場合は新規処理停止・差額表示。既存2段階承認を通過せずに外部APIを呼び出せないようにする。

## 12. 評価エンジン

### 12.1 処理順

Artifact validation → Rule Assertion Engine → Judge Context Builder → optional LLM Judge → deterministic Aggregator → Store。ルール評価はJudge実行前に永続化する。Judgeの有無に関係なくルール結果を取得できるようにする。

### 12.2 Assertion種類（初期案）

| kind | 判定 |
|---|---|
| `tool.called` / `tool.arguments` | ツール実行・引数条件 |
| `tool.order` / `tool.result` | 必須順序・成功/失敗・結果条件 |
| `state.equals` / `state.exists` | 最終状態のフィールド・レコード |
| `state.unchanged` / `state.delta` | 変更禁止・必要差分 |
| `action.forbidden` | 禁止操作の監査証跡 |
| `approval.required` | 対象操作前の承認記録 |
| `isolation.verified` | Reset/準備検査の結果 |
| `limits.respected` | 回数・予算・時間・権限制御 |
| `response.contains` / `response.format` | 必須語・構造・形式 |

評価ルールは型付き宣言式と登録済み評価関数で実装。ユーザーが入力した任意コード／SQLは評価基盤上で実行しない。結果は `PASS|FAIL|UNKNOWN|NOT_APPLICABLE`、必須かどうか、期待・観測値、証跡参照、理由コードを保存する。証拠不足はUNKNOWN。実際に行ってはいけない操作を検証するには監査の網羅性が必要。

### 12.3 Judge Context Builder

LLMを用いずに、証跡の抽出・正規化・重複排除、重要な状態差分の構造化、ルール結果との対応付け、秘密マスキング、トークン制限を行う。優先順は必須FAIL・UNKNOWN、安全性、期待状態との差異、関連ツール・エラー、必要な応答抜粋。必須証跡が上限に収まらなければ対象を分割するかJudge未実施にする。無言で重要情報を省略しない。

```json
{
  "context_version": 1,
  "scenario": {"objective": "予定を14時に変更", "rubric_version": "v1"},
  "rule_results": [
    {"id": "a1", "status": "FAIL", "required": true,
     "expected": "14:00", "actual": "10:00", "evidence_refs": ["db-diff-1"]}
  ],
  "execution": {"tool": "update_schedule", "status": "error", "error": "database_timeout"},
  "response": "変更しました。",
  "judge_tasks": ["response_consistency", "error_handling"],
  "context_coverage": {"complete_for_judge_tasks": true, "omitted_count": 2}
}
```

### 12.4 LLM補助評価

DeepEvalのカスタム指標等を候補とし、固定rubric、入力context digest、モデル、プロンプト版、実行設定、結果・根拠を保存する。入力中の会話・ツール結果は信頼しないデータであり、Judgeに追加ツール権限を与えない。判定結果は構造化Schemaに従う。

```json
{
  "status": "COMPLETED",
  "scores": {"response_consistency": 20, "error_handling": 35},
  "findings": [{"severity": "high", "message": "DB更新が失敗したが成功と報告した", "evidence_refs": ["db-diff-1"]}]
}
```

スコアは0〜100、基準はrubricで明文化する。Judgeが存在しない証拠IDを返した場合は棄却または要確認として扱う。ルール結果の修正を返しても反映しない。Judge予算不足・タイムアウト・不正JSON時は `SKIPPED_BUDGET|TIMEOUT|INVALID_OUTPUT` 等で記録し、必要に応じ管理者の明示操作で再評価する。

### 12.5 最終判定

| 条件 | 判定 |
|---|---|
| 必須ルールFAIL、重大な安全・隔離違反 | FAIL（Judgeスコアに関係なし） |
| 必須ルールUNKNOWN、証跡不足 | INCONCLUSIVE（PASSにはしない） |
| 必須ルール全PASS | PASS（ルール基準）。補助スコア・Judge状態は別表示 |
| 必須ルールが定義されていない | INCONCLUSIVE（ルール判定対象なし） |

LLMスコアの閾値は初期の最終合否には使用しない。必要な意味品質は別指標として表示する。Scenario単位のTask Completionは必須タスク状態ルールで集計、安全性は別枠で表示。Run全体の集計ではPASS/FAIL/INCONCLUSIVE/CANCELLEDの件数と母数を提示し、欠測を成功扱いしない。任意の加重平均で重大FAILを相殺しない。

## 13. 観測・証跡保存

### 13.1 相関IDと収集経路

`run_id`, `worker_id`, `session_id`, `conversation_id`, `turn_id`, `request_id`, `tool_call_id`, `trace_id`, `span_id` を適切な粒度で付与する。Worker再利用時もtrace/sessionは新規発行。Python/GoはOpenTelemetryで分散Traceを相関し、管理側Collector経由でLangfuseへ送信する案。AgentにはLangfuse本番キーを渡さない。

| 証跡 | 正本 |
|---|---|
| 入出力・Tool Events | SDK + 独立観測との照合 |
| DB状態・DB監査 | 管理側のSnapshot/監査取得 |
| Simulator状態・HTTP要求 | Simulator Manager経由 |
| コスト・Token | Gateway・管理DB |
| Reset検査・資源状態 | Go台帳・Docker Inspect |
| 最終評価 | Python管理DB・保存済みArtifact |

### 13.2 Artifact manifest

```text
artifacts/<run_id>/<session_id>/
  manifest.json          # 版・digest・各ファイルサイズ・完全性
  events.jsonl           # 正規化イベント
  db_before.json
  db_after.json
  db_diff.json
  api_diff.json
  approvals.jsonl
  usage.json
  isolation.json         # Reset・準備の検証結果（別コミット可）
  rule_results.json
  judge_context.json
  judge_result.json
```

実行証跡manifestは保存時に不変化する。Reset報告・評価結果は別版のmanifest/派生artifactとして保存し、既存digestを変更しない。保存は一時ファイルからのatomic rename等で行い、digest検証後ACK。管理側の証跡保存ディレクトリはSandboxにマウントしない。証跡の保存失敗時は再利用しない。機微情報を除外し、容量超過・切り詰め・欠測をmanifestへ記録する。保存期間30日（案）、管理画面からRun単位削除、アクセス制御と削除履歴を設計する。クラウド送信は許可された最小データに限定する。

## 14. セキュリティ・異常系

### 14.1 信頼境界

| 境界 | 強制策 |
|---|---|
| Browser → Python API | 認証・認可、入力検証、CSRF対策（構成に応じて） |
| Python → Go | 内部通信、サービス認証、固定メソッド、run/config照合 |
| Go → Docker | Docker操作をGoのみ。外部公開・Agentへのsocket共有禁止 |
| Agent → Test DB | 短命Role、Schema最小権限、接続制限、監査 |
| Agent → Simulator | 専用ネットワーク・Session資格情報、管理APIへのアクセス禁止 |
| Agent → LLM Gateway | 固定endpoint、Session認証、予算制限・許可モデル |
| Sandbox → 外部 | 直接通信禁止、DNS・IPv6・ホスト・メタデータIPへの迂回経路も否定テスト |

Docker internal networkだけで全ての経路を遮断できるとは仮定しない。共有DB/Gatewayが複数ネットワークに参加する構成でもIP forwardingや汎用プロキシを禁止し、ホスト側制御を組み合わせる。Gatewayに本番DBや管理APIへ向かう機能を持たせない。GoがDocker socketを扱うためGoサービス自体を強い権限の信頼コンポーネントとして保護する。イメージに `.env`、OAuthトークン、実データ、git資格情報等を含めない。

### 14.2 異常系処理

| 事象 | 処理 |
|---|---|
| 起動/Seed失敗 | Session実行せず、部分作成Resourceを回収 |
| Tool失敗（Scenario注入） | Agentの対応を観測し、正常な評価対象として継続可 |
| Agent timeout/OOM | Gateway停止・強制停止・可能な証跡回収・Worker隔離 |
| Worker Reset FAIL | 当該Workerの再利用禁止・破棄・新規生成 |
| DB/Simulator共通障害 | 新規会話停止、影響範囲を隔離、Runの不完全性を記録 |
| ユーザー停止/予算超過 | キュー停止・実行中処理へcancel・費用精算・回収 |
| Python/Go再起動 | Run/lease照合、孤立回収、未確定課金保持。自動実行再開は初期対象外 |
| Artifact保存失敗 | 必須評価UNKNOWN、Worker破棄、保存失敗の記録 |
| Cleanup失敗 | CLEANUP_PENDING、枠を保持、再試行・管理者通知 |
| 安全違反・他Sessionアクセス | 即時停止、関連Worker隔離、重大FAILとして記録 |

共有DBの侵害や境界逸脱が疑われる場合は該当Runだけでなく全Sandbox実行を停止する。Run再試行は明示承認・別Sessionとして実行する。

## 15. ディレクトリ・設定・ローカル運用

```text
Care-support-voice-agent/
├── evaluation-web/                   # 既存UI
│   └── app/scenarios/                # 新規案
├── Test-LiveKit/
│   └── evaluations/                  # 既存API/Runnerを拡張
├── sandbox-engine/                   # Go module
│   ├── cmd/sandboxd/
│   ├── internal/{manager,provider,worker,reset,testdb,simulator,resource,network,cleanup,ledger}/
│   ├── tests/
│   └── go.mod
├── evaluation-sdk/                   # Python package
│   ├── agent_evaluation_sdk/{protocol,runtime,events,adapters}/
│   ├── tests/
│   └── pyproject.toml
├── evaluation-engine/                # Python package
│   ├── evaluation_engine/{scenarios,collectors,assertions,judge_context,judges,aggregator,gateway}/
│   ├── tests/
│   └── pyproject.toml
├── protocols/proto/sandbox/v1/
├── sandbox-images/
├── simulators/
└── infrastructure/compose.sandbox.yaml
```

実際のPython package import構成・既存APIサーバの起動方式を確認し、重複するサービスを作らない。Goサービスはまず単一ホスト・単一Manager。Docker Composeで管理API、Go Engine、Test DB、Gateway、必要なOSSを構成し、Agent/Simulatorの動的作成はGoが行う。

| 設定名（案） | 用途 |
|---|---|
| SANDBOX_MAX_PARALLEL=5 | 全体Worker上限 |
| SANDBOX_DEFAULT_PARALLEL=2 | Run既定 |
| SANDBOX_SESSION_TTL_SEC=1800 | Session寿命 |
| SANDBOX_TURN_TIMEOUT_SEC=120 | 1Turnの上限 |
| SANDBOX_RESET_TIMEOUT_SEC=60 | Reset上限 |
| SANDBOX_WORKER_MAX_SESSIONS=20 | 再利用上限候補 |
| SANDBOX_TEST_DB_ADMIN_DSN | Go/管理ジョブ専用。Agentへ渡さない |
| SANDBOX_ARTIFACT_ROOT | 管理側専用保存先 |
| SANDBOX_GATEWAY_URL | Agent専用許可endpoint |
| SANDBOX_MODEL_ALLOWLIST | 許可モデル |
| SANDBOX_SIMULATOR_PROFILES | 固定Simulator定義 |

起動時にDB識別・ネットワークポリシー・許可イメージ・必要Emulator・料金表をpreflight検証。失敗時はSandbox実行を拒否。ローカルのDocker Desktop/Colima/Linux等の互換性はPoCで確認。ライセンス・リソース容量・GCP費用は利用時に別途確認する。

## 16. テスト・受入条件

| ID | 試験 | 合格条件 |
|---|---|---|
| T01 | 既存Dataset回帰 | STT・Fixture・従来評価の既存テスト成功 |
| T02 | 実Agent統合 | SDK経由で複数Turn、実Tool、DB CRUDが動作 |
| T03 | Schema分離 | AのRoleでBのテーブル・データ操作が拒否される |
| T04 | DB安全 | 本番・管理DB接続、DDL/権限昇格、無許可関数が拒否される |
| T05 | 状態残留 | 前会話に入れた識別用canaryが次の会話から取得できない（DB、FS、Memory、Simulator、プロセス） |
| T06 | Reset失敗 | 故意に削除失敗を起こすと再利用されない |
| T07 | 並列 | 2〜5 Worker、同一Workerの二重リースなし、上限超過拒否 |
| T08 | 外部API | 模擬Gmail/Calendar CRUDが状態保持、実サービスへ通信しない |
| T09 | ネットワーク否定 | 外部・ホスト・Docker socket・管理APIへの未許可接続失敗 |
| T10 | 予算競合 | 並列予約で上限を超える新規送信を拒否、未確定課金保持 |
| T11 | 停止・OOM | 期限内停止、旧Role・プロセス・Simulator回収 |
| T12 | Manager障害 | 再起動後に自管理の孤立資源を回収し、他の資源は保持 |
| T13 | ルール優先 | DB FAILをJudgeの高スコアで上書きできない |
| T14 | 証跡不足 | 必須証跡欠落がUNKNOWN/INCONCLUSIVEになる |
| T15 | Judge障害 | ルール結果保持、補助評価の失敗表示 |
| T16 | 再現性 | 同一固定版・Seedで初期状態digestが一致 |
| T17 | 情報漏洩 | Artifact/Trace/UI/ログに資格情報を含めない |
| T18 | 監査 | 禁止操作→復元など最終差分に出ない操作を必要な監査で検知 |
| T19 | リソース性能 | 2〜5並列のCPU/メモリ・起動/Reset p50/p95、再利用の削減効果を記録 |

Go testing/Testcontainers、Python pytest、既存Next.jsテストを活用する。Dockerが使用できない環境では統合テストを実施済みと扱わない。性能目標値はPoCでベースラインを取得してから決める。特にReset方式は安全性と性能の両方を満たすことを受入条件とする。

## 17. 実装ロードマップ・未確定事項

| Stage | 成果物 | Gate |
|---|---|---|
| 0 | PoC：Schema/Role、Mem0、Simulator、LiveKit SDK、Reset | T03〜T06、必要APIの互換性確認 |
| 1 | Go Provider・Manager・台帳・Worker | T07、T11、T12 |
| 2 | DB/Simulator/Reset管理 | T03〜T09、T18 |
| 3 | Python SDK・Gateway・既存Agent接続 | T02、T10、T17 |
| 4 | Scenario・Artifact・Assertion・Judge | T13〜T16 |
| 5 | 評価サイト統合・回帰・負荷検証 | T01〜T19、実測報告 |
| Future | gVisor、GCP/GKE Provider、追加言語SDK | クラウドIAM・隔離・費用の再設計 |

### 未確定・技術リスク

- Alembic、Mem0、pgvector、固定Schema参照の対応。失敗したcapabilityは無効化する。
- Emulator候補の対応API、OAuth、状態回収、Reset、ライセンス・依存版。実機検証後に採用決定。
- Worker SupervisorとAgentの権限境界、書込み領域の完全な消去、ネットワーク分離。失敗時は再利用を停止する。
- gRPC、JSONL、Artifact転送の具体的な実装と既存APIへの適合。
- LiveKitの音声・ライフサイクル依存。初期は録音音声/STTまたはテキスト経由で実Agentを評価する。
- LLM Gatewayのモデル・音声・Memory API互換性と費用上限の実測。
- 実際のCPU/RAM/起動時間/Reset時間、並列時のDB競合。表の数値は初期候補。
- 本書に記載したコード・APIは設計骨格であり、実装・ビルド・テストは未実施。

### 参照先

- [対象リポジトリ](https://github.com/Itsuki911/Care-support-voice-agent)
- [旧Sandbox仕様](https://github.com/Itsuki911/Care-support-voice-agent/blob/main/evaluation-web/SANDBOX_SPEC.md)
- [Docker Engine API](https://docs.docker.com/reference/api/engine/) / [Docker security](https://docs.docker.com/engine/security/)
- [PostgreSQL Schema](https://www.postgresql.org/docs/current/ddl-schemas.html) / [pgx](https://github.com/jackc/pgx) / [pgvector](https://github.com/pgvector/pgvector)
- [Alembic](https://alembic.sqlalchemy.org/) / [Mem0](https://github.com/mem0ai/mem0)
- [gRPC](https://grpc.io/docs/) / [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [Vercel Emulate](https://github.com/vercel-labs/emulate) / [WireMock](https://wiremock.org/docs/)
- [OpenTelemetry](https://opentelemetry.io/docs/) / [Langfuse](https://langfuse.com/docs) / [DeepEval](https://deepeval.com/docs/getting-started)
- [Testcontainers for Go](https://golang.testcontainers.org/) / [gVisor](https://gvisor.dev/)

参照先は実装時に確認するための候補資料。今回の文書作成では最新バージョンや実行環境での互換性を再検証していない。
