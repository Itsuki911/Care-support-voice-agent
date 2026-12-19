# Phase 0 横断 PoC 検証レポート

- 実施日: 2026-12-19
- 対象設計:
  - [Conversation Controller SDK 詳細設計書](CONVERSATION_CONTROLLER_SDK_DETAILED_DESIGN.md)
  - [Agent Memory System 詳細設計書](AGENT_MEMORY_SYSTEM_DETAILED_DESIGN.md)
  - [Agent Evaluation Sandbox 詳細設計書](02_detailed_design.md)

## 1. 実装・整備した共通土台

- **ローカル検証インフラ**:
  - `infrastructure/compose.phase0.yaml`: Test PostgreSQL (`pgvector/pgvector:pg16`, port `127.0.0.1:55432`, DB `agent_test`) と Local Redis (`redis:7-alpine`, port `127.0.0.1:56379`, AOF 有効) を独立ポート・専用 volume で構成。
  - `infrastructure/postgres/init/01_init_extensions.sql`: 管理側専用スキーマ `extensions` に `vector` 拡張を事前導入し、`PUBLIC` から DB `CONNECT`/`TEMP` および `public` スキーマ `USAGE`/`CREATE` を剥奪。
- **3設計横断の共通契約**:
  - `Test-LiveKit/shared_contracts.py`: 不変の `CorrelationContext`（`session_id`, `owner_epoch`, `generation_id`, `config_version`, `turn_id`, `request_id`, `run_id`, `trace_id`, `span_id`）、非衝突 Redis Namespace ヘルパー（`ccsdk:v1:` / `am:v1:` / `am:v1:streams:`）、Test DB 安全識別子生成（`s_<token>`, `r_<token>`）。
- **追加パッケージ**:
  - `Test-LiveKit/pyproject.toml` に `redis>=5.2,<6` (`redis==5.3.1`) を追加。

## 2. 実機 PoC 検証結果（`Test-LiveKit/tests/test_phase0_poc.py`）

全 7 件 PASS（Docker Test PostgreSQL + Local Redis 稼働環境で実測）。

| 検証項目 | 結果 | 判明した技術仕様・後続 Phase への反映事項 |
|---|---|---|
| Test DB Schema/Role 最小権限・隔離・Reset | PASS | `r_<token>` に `DML` のみ付与することで他 Schema 参照・自 Schema DDL・`public` DDL・`CREATE EXTENSION` をすべて `InsufficientPrivilege` で遮断。破棄時に `pg_terminate_backend` + `DROP SCHEMA CASCADE` + 存在確認付き `REVOKE`/`DROP ROLE` で冪等に回収し、旧資格情報での再接続が失敗することを確認。 |
| Mem0 v2.2.1 + pgvector Schema 分離 | PASS | **重要発見**: (1) `PGVector.create_col()` は `CREATE EXTENSION` / `CREATE TABLE` を叩くため DDL 権限なしロールでは失敗する → 管理側が事前作成し、アダプタで `_collection_ensured = True` を設定することで非 DDL ロールで全操作（`insert`/`get`/`search`/`keyword_search`）が動作。(2) `PGVector.search` / `keyword_search` の件数引数は `limit` ではなく `top_k`。(3) `psycopg` 接続 URL の `options` はスペース入り `-c search_path=...` を `quote_plus` すると `+` が誤解釈されるため、`-csearch_path=s_...,extensions` 形式を使用する。 |
| Mem0 `AsyncMemory.add(..., infer=False)` | PASS | LLM を一切呼ばずに直接 pgvector へ書き込み、`metadata` の `operation_id` / `app_memory_id` / `memory_type` がそのまま保存・再取得できることを実証（Memory System の冪等照合に利用可能）。 |
| Redis AOF / 原子的 Lease Fencing / Streams | PASS | `appendonly=yes` を確認。Lua スクリプトによる `owner_epoch` CAS で旧 Worker 更新を拒否。`am:v1:streams:*` で `XADD` → `XREADGROUP` → 未 ACK 状態からの `XAUTOCLAIM` → `XACK` の復旧フローを実証。 |
| LiveKit SDK v1.8 ベースライン | PASS | `livekit-agents==1.8.12` で `AgentSession` (`on`/`start`/`aclose`/`generate_reply`), `JobContext.add_shutdown_callback`, `Agent`, `AgentServer` の互換を確認。 |

## 3. 未導入環境・後続 Phase での対応事項

- **LangGraph PostgreSQL Checkpointer**: `services/memory-system/` を独立パッケージとする設計方針に従い、`Test-LiveKit` には混在させず **Phase 2 開始時に `services/memory-system/` 専用環境で PoC** を実施する。
- **Go / Rust ツールチェーン**: ローカル環境に `go` / `rustc` が未インストールのため、Phase 3（Go Sandbox Engine）前に Go、Phase 5（選択的 Rust 化）前に Rust + Maturin を導入する。
