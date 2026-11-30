# PostgreSQL のクラウド移行設計（検証: Supabase / 将来: GCP）

> 作成日: 2026-11-30  
> 状態: ローカルバックアップ、接続診断、Supabase の権限調整、スキーマ作成、当該 PC のデータ転送・照合を実施済み。アプリの接続先切替、もう一方の PC のデータ統合、GCP 構築は未実施。  
> 対象: このリポジトリの LiveKit Agent、長期メモリ、RAG、TEST-Secretary。対象外: Langfuse Cloud の観測データ移行。

## 1. 方針

2 台の開発 PC のデータを共有するため、検証期間は **Supabase が提供する PostgreSQL** を利用する。Care Voice Agent の本開発では GCP への移行を予定し、DB の第一候補を **Cloud SQL for PostgreSQL + pgvector** とする。GCP の構成・製品選定は将来の設計で確定する。

アプリは既存の SQLAlchemy / psycopg 3、Alembic、PostgreSQL、pgvector を境界とし、DB の移行に Supabase 固有の SDK、Auth、Data API、Edge Functions、Realtime、Storage を必須にしない。Supabase は検証用 DB のホスティング先として扱う。PostgreSQL 標準機能に加え、**pgvector は PostgreSQL 拡張への依存**として明示し、Cloud SQL 側の対応バージョン・インデックス互換を事前に検証する。接続先だけで移行が完了すると仮定しない。

```text
 PC A / PC B                     検証環境
 LiveKit Agent ─┐
 評価サイト     ├─ サーバー側 psycopg / SQLAlchemy ── TLS ── Supabase PostgreSQL + pgvector
 Alembic       ─┘                 ↑ 同じ検証 DB

 将来: 同じ DB 境界 ── TLS / 認証 ── Cloud SQL for PostgreSQL + pgvector
```

- データへの操作はバックエンドに限定し、ブラウザーから DB へ直接接続させない。現行評価サイトには独自のユーザー認証がないため、クラウドや共有ネットワークへの公開前に認証・認可を別途実装する。
- 既存の Gmail / Calendar 等の操作承認は `approvals.py` を通す。DB 移行に伴って承認やユーザー分離を緩めない。
- 本番利用の認証・認可、監査、個人情報の保護、ネットワーク、バックアップは別途設計・検証する。2 台が同一の DB を使えることだけで、本番向けの安全性が保証されるわけではない。

## 検証用 Supabase プロジェクトの準備状況（利用者からの報告）

- プラン: Free
- リージョン: Northeast Asia (Seoul) / `ap-northeast-2`
- Database: Primary Database、Nano
- Project 作成済み。`vector` 拡張、Session Pooler の TLS 接続、Alembic スキーマ、当該 PC からのデータ転送を確認済み。もう一方の PC とアプリ実行時の互換性は未確認。
- 実施結果は「7. 2026-11-30 実装・バックアップ記録」を参照。アプリの接続先は未変更。

## 2. 現状とクラウド化の範囲

| データ・機能 | 現在の実装 | 移行後の想定 / 注意点 |
|---|---|---|
| 長期記憶・会話・監査履歴 | `users`, `conversations`, `memories`, `memory_history` を PostgreSQL に保存 | 対象 DB にデータを移行し両 PC から共有。ユーザー ID の重複・紐付けを確認 |
| Mem0 OSS | `mem0_memories`, `mem0_memory_id_map`, `memory_history` 等に保存。pgvector を使用 | DB データと移行マッピングを維持。Mem0 の設定・接続・移行後 CRUD を検証 |
| RAG | `rag_corpora`, `rag_documents`, `rag_chunks`、`vector(768)`・HNSW | 元文書とチャンク・ベクトルの対応を確認。埋め込みモデルを変更する場合は再埋め込み・再取り込みを計画 |
| TEST-Secretary | `secretary_employees`, `secretary_events`, `secretary_tasks` | 対象データの要否を確認。実在の職員情報を検証 DB へ無条件に移さない |
| 評価サイトのメモリ画面 | `memory_dashboard.py` が psycopg で `DATABASE_URL` に読み取り接続 | DB 接続先の変更に加え、権限・TLS・接続と表示を検証 |
| 埋め込み | Ollama / `embeddinggemma-2:270m` が各 PC 側で動作 | DB を共有しても Ollama は自動共有されない。両 PC のモデル・バージョン・次元・前処理を揃える |
| Mem0 内部履歴 | `Test-LiveKit/.mem0/history.db` のローカル SQLite と PostgreSQL 監査履歴が併存 | DB 切替だけでは SQLite は統合されない。正本・可搬性・バックアップ・複数 PC の扱いを別途検証 |
| Agent 設定・認証情報・エクスポート | `.env`、`.agent-runtime-config.json`、`.secrets/`、ローカル transcript / `export/` | DB 化されない。秘密情報や会話本文は Git に登録しない。必要な共有方法は別途決める |
| Langfuse | トレース・スコアは Langfuse Cloud | 今回の DB 移行対象外。`LANGFUSE_ALLOW_PII=false` を維持 |

現在の `DATABASE_URL` の例は localhost、DB の管理は `database/connection.py`、スキーマは Alembic `0001`〜`0004`。`memory_dashboard.py` と Mem0 の接続も同一の接続設定を参照するが、それぞれの URL 解釈や TLS を実機で確認する。Agent 設定の一部はローカルファイル優先のため、両 PC で同じ挙動になるとは限らない。

## 3. 接続・可搬性の設計

1. **接続設定**: `DATABASE_URL` から PostgreSQL の接続先を注入する。PC ごとにローカル・検証用の設定を明示し、検証 DB とテスト用 DB を分離する。`TEST_DATABASE_URL` に共有検証データを指定しない。パスワードは `.env` や OS の秘密情報ストアに保管し、チャット・Git・ログへ出さない。
2. **接続方式**: 長時間動作する Agent は、IPv6 が使えるなら direct connection、IPv4 のみなら Supabase の session pooler を候補にする。実際のネットワークと各ドライバーで検証する。transaction pooler は prepared statement 等の制約があるため、Alembic / psycopg / Mem0 で互換性を検証するまでは採用しない。接続文字列は Supabase の **Connect** から確認する。
3. **TLS**: Cloud DB は暗号化だけでなく接続先の証明書・ホスト名の検証を設計する。対象接続方式が提供する CA と `sslmode=verify-full` の動作、CA ファイルの配布・更新を各 PC、psycopg、SQLAlchemy、Mem0、Alembic で検証する。現行コードで検証済みとは扱わない。
4. **接続数と障害**: 各 Agent の SQLAlchemy プールに加え、Mem0 側に独立した接続プール（現状 `maxconn=5`）がある。2 PC と同時セッション数を含む接続上限・タイムアウト・再接続を計測し、必要に応じて設定を追加する。DB 障害時は音声会話・検索・書き込みがどう劣化するか確認する。
5. **スキーマと権限**: Alembic をアプリ側のスキーマ履歴の正本とし、マイグレーション用と実行用の DB ロールを分け、実行用は必要最小限とする。`vector` のインストール先スキーマ、`search_path`、HNSW 演算子クラス、バージョン、拡張作成権限を両環境で検証する。Supabase 側の管理スキーマはアプリの移行対象に含めない。
6. **公開境界**: Supabase の Data API を使わない方針でも公開設定・`anon` / `authenticated` の権限を必ず確認する。公開スキーマのテーブルを Data API に公開する場合は RLS と利用者ごとの適切なポリシーが必要。DB オーナー等は RLS を迂回し得るため、バックエンド経由の権限分離も個別に検証する。Supabase 専用の `auth.uid()` 等をアプリの移植可能な DB 設計に埋め込まない。
7. **データ整合性**: 既存 Mem0 のユーザー単位ロックはプロセス内なので、2 PC 間の排他を保証しない。同時更新、重複抽出、DB トランザクションと一意制約を確認し、必要なら PostgreSQL 上で排他・再試行を設計する。切替中の二重書き込みは行わない。

## 4. 移行の進め方（今後の作業）

### A. 現状と対象の棚卸し

- 2 台それぞれの PostgreSQL / pgvector / Alembic 版、DB サイズ、テーブル・件数、ユーザー ID、重複、RAG の元文書と埋め込みモデルを確認する。認証情報やデータ本文は調査ログに残さない。
- 移行する検証データの範囲を決定し、個人情報・メール・予定・会話本文などは適切に除外または匿名化する。`export/` や SQLite の Git 管理外データも別に棚卸しする。
- 両 PC にそれぞれデータがある場合、単純な上書きをせず、どちらを正本とするか・ID 衝突や重複をどう解決するかを先に決める。

### B. 検証環境の準備

- Supabase に専用プロジェクトを用意し、接続方式、PostgreSQL / pgvector の版、拡張スキーマ、利用可能な権限を確認する。アプリ側の接続設定と秘密情報の保管手順を両 PC に用意する。
- 空の検証 DB で Alembic `0001`〜`0004` とインデックス作成をリハーサルする。`vector` をどのスキーマに置くか、既存の非修飾 SQL と `search_path` の互換性を確認し、必要な変更は両クラウドで動く形で別途実装する。
- テスト専用の DB / プロジェクトを別に確保する。マイグレーションや破壊的テストが共有検証 DB や将来の本番 DB を参照しないことを検証する。

### C. データの移行・照合

- 旧 DB を安全にバックアップし、復元を実証する。停止・切替時刻を決め、両 PC の Agent とバッチの書き込みを止めてから最終スナップショットを作る。
- **どちらか一方**の方式を検証後に選択する。(1) 空 DB に Alembic を適用し、互換な対象テーブルのデータだけを復元する。(2) PostgreSQL の論理バックアップからアプリスキーマとデータを復元し、`alembic_version` を含む状態・拡張・所有権を照合する。両方式を重ねて適用しない。Supabase 管理スキーマ・ロールは復元対象に含めない。
- 件数、ID、外部キー、履歴、ベクトル次元、サンプルの検索結果を比較する。Mem0 の `history.db` と DB 側監査履歴は別々に扱い、正本・復元方法を確定する。秘密情報を含み得るバックアップは暗号化し、Git や共有チャットに置かない。

### D. 接続切替と検証

- 両 PC のバックエンドに同じ検証 DB の接続情報をそれぞれ安全に設定し、別々の `TEST_DATABASE_URL` でテストを行う。接続情報をこの設計書やチャットに貼り付けない。
- TLS・接続権限・Alembic・pgvector・RAG 検索・メモリ CRUD・Mem0・ユーザー分離・Calendar / Gmail の承認を確認する。2 PC 間の読み書きと同時更新、接続断、復旧、接続数を検証する。実際の個人情報ではなくテストデータを使用する。
- 問題発生時は書き込みを停止し、検証 DB の変更を退避したうえで元 DB の接続設定へ戻す。クラウド切替後の書き込みはローカルへ自動同期されないため、差分の扱いを決めるまでは双方で並行運用しない。

### E. 将来の GCP 移行

- Cloud SQL for PostgreSQL の PostgreSQL / pgvector バージョン、拡張と権限、ネットワーク、認証、TLS、コスト、バックアップ、復旧を検証する。必要に応じて Cloud SQL Auth Proxy 等を比較する。
- Supabase 側から **アプリの PostgreSQL スキーマと必要データ** を移す。Supabase の管理スキーマ、DB ロール、独自 API を移行前提にしない。移行後も Alembic の版と `vector(768)`・インデックス・検索結果を照合する。
- Ollama をローカルで継続するか、GCP 側の埋め込みへ置き換えるかは別途判断する。モデルや次元が変わる場合、検索の互換性を前提にせず再生成する。Cloud SQL から Vertex AI RAG Engine へ切り替える場合も別設計・再取り込みが必要。

## 5. Supabase で利用者が行う準備

以下は当初の準備手順。現在の進捗は「7. 2026-11-30 実装・バックアップ記録」を参照。

1. Supabase にサインインし、検証用の Organization / Project を新規作成する。プロジェクト名、プラン、2 PC からのネットワークと遅延を考慮したリージョンを選ぶ。課金や無料枠の条件は作成時に確認する。
2. DB パスワードを安全に保管し、Dashboard の **Connect** で direct / session pooler の接続情報を確認する。接続文字列・パスワード・API キーはチャットに送らない。
3. 利用予定 PC が IPv6 に対応しているか確認し、対応しない場合は session pooler の接続情報も確認する。TLS の CA 証明書を用意できることを確認する。
4. Dashboard の Database / Extensions で `vector` が利用可能か確認する。**この時点ではアプリのテーブル作成・データ投入は不要**。Data API の公開範囲は確認するが、アプリの DB を公開する設定は追加しない。
5. Project が作成できたら、作成完了・選んだプラン・リージョン・2 PC の IPv6 利用可否だけ共有する。Project ID 等は必要になった段階で扱い、秘密情報は送らない。

Free プランは利用制限があり、低稼働時の停止やバックアップ機能の制約がある。容量・費用・復旧方法を運用前に確認し、無料枠をバックアップの代替にしない。

## 6. 未確定・検証事項

- 移行元 PC の正本、既存データの統合方針、機微情報をクラウドへ置く範囲。
- Supabase の Postgres / pgvector と Alembic `0001`〜`0004`、Mem0 `2.2.1` の互換性。拡張スキーマ、作成権限、HNSW、TLS、IPv4 / IPv6、接続プールの動作。
- `history.db` の必要性・共有せず使う場合の影響・復元方法。Mem0 の複数 PC 同時更新と排他。
- バックアップの保管先・頻度・暗号化・復旧目標、検証 DB とテスト DB の分離、運用費・無料枠。
- 本開発時の GCP リージョン、ネットワーク、秘密情報管理、Cloud SQL 構成、可用性と移行日程。

## 参考資料

- [Supabase: PostgreSQL への接続と接続方式](https://supabase.com/docs/guides/database/connecting-to-postgres)
- [Supabase: Data API の公開範囲と保護](https://supabase.com/docs/guides/api/securing-your-api)
- [Supabase: Free project の自動停止](https://supabase.com/docs/guides/platform/free-project-pausing)
- [Supabase: バックアップ](https://supabase.com/docs/guides/platform/backups)
- [Google Cloud: Cloud SQL の PostgreSQL 拡張](https://cloud.google.com/sql/docs/postgres/extensions)
- [ローカル Memory 設計](MEMORY_README.md) / [ローカル RAG 設計](RAG_README.md)

## 7. 2026-11-30 実装・バックアップ記録

- 移行元 PostgreSQL 18 の一貫したスナップショットを `Test-LiveKit/.secrets/backups/migration-snapshot-20261130-152346.dump` にバックアップした。10 テーブルのデータを Supabase PostgreSQL 17 にトランザクションで転送し、テーブルごとに全対象列の内容ハッシュと件数を照合した。`users` 1、`conversations` 89、`memories` 6、`memory_history` 6、`rag_corpora` 1、`rag_documents` 5、`rag_chunks` 21、`secretary_employees` 2、`secretary_events` 5、`secretary_tasks` 4 件。移行後のローカル・クラウド件数も一致し、ベクトル次元 768 と HNSW インデックス 3 個を確認した。
- 転送は当該 PC のスナップショット時点のデータのみ。バックアップの別 DB への実復元、実アプリの読み書き、もう一方の PC のデータ、スナップショット後の変更の同期は未検証。ローカルとクラウドは自動同期されないため、並行書き込みに注意する。
- 移行前の追加バックアップ `Test-LiveKit/.secrets/backups/pre-cloud-migration-20261130-150420.dump` を PostgreSQL 18 の pg_dump で取得し、アーカイブを読み取り確認した。実復元は未検証。
- Supabase に Alembic head `0004_mem0_memory_schema` を適用し、13 テーブルに RLS を有効化した。ポリシーは未作成のため通常ロールからは行にアクセスできず、所有者は RLS を迂回する。`anon` / `authenticated` の SELECT 権限がないことを確認。Security Advisor はポリシー未作成を INFO として報告する。実行ロール分離と個別認可は今後必要。
- ローカル DB は Alembic `0003_secretary_schema`、Supabase は `0004_mem0_memory_schema`。アプリの DB 接続先は未変更。
- この PC のローカル PostgreSQL 18 を `Test-LiveKit/.secrets/backups/local-postgres-20261130-140550.dump` にバックアップした。ファイルは Git 管理外・権限 `0600`。`pg_restore` でアーカイブ全体の読み取りを確認済みだが、別 DB への実復元は未検証。ロール・権限の完全な復元を目的とするバックアップではなく、取得後の書き込みは含まれない。別の PC にのみ存在するデータや `.mem0/history.db` は含まれない。今回の PC の既定の Mem0 履歴 DB は存在しなかった。
- Supabase の対象プロジェクトは PostgreSQL 17、`extensions` スキーマの pgvector 0.8.2。利用者の PC から TLS 接続と `vector` 型・cosine 演算子・HNSW を確認済み。
- `postgres` が `public` に作成するテーブルへの `anon` / `authenticated` の既定権限を Supabase 側で取り消し、既定権限の読み取りと Security Advisor で確認した。既存テーブルや別ロールが作成するテーブルの権限は変更していない。Data API・ロール継承・RLS の完全な監査は別途必要。
- `scripts/check_cloud_postgres.py` は明示的な別ファイルの `DATABASE_URL` を読み取り、`sslmode=verify-full` と CA 指定を必須としたうえで、読み取り専用で PostgreSQL / pgvector / search_path / Alembic 版 / API ロールへの権限を確認する。接続文字列・パスワード・アプリデータは出力しない。既定権限または既存アプリテーブルに広い API ロール権限がある場合は非ゼロ終了する。この診断は RLS ポリシーやロール継承、Data API 設定を完全に監査するものではない。
- `scripts/run_with_cloud_db.py` は指定したプロファイルから `DATABASE_URL` だけを子プロセスに渡す。元の `.env` を書き換えない。実際の切替は、TLS 接続・権限・スキーマ・データを検証してから行う。
- RAG / メモリの PostgreSQL 統合テストは `TEST_DATABASE_URL` を必須とし、ホスト・DB 名または同一 Supabase project の direct / pooler がアプリの DB と一致する場合は拒否する。ただし別名 DNS や未知のプロキシまで同一と判定できるわけではないため、テスト専用 DB の確認は引き続き必要。
- ローカル PostgreSQL 18 と移行先 PostgreSQL 17 のため、18 のスキーマを 17 にそのまま復元しない。独立した検証先で Alembic を適用してから互換性を確認したアプリデータのみの移行を検討し、元バックアップの復元試験・データ照合を行う。

### 次に利用者が行う準備（切替前）

1. Supabase の Database 設定からサーバーの CA 証明書をダウンロードし、各 PC の安全な場所に保管する。Session pooler 向けの接続情報を使う。[公式 TLS 手順](https://supabase.com/docs/guides/database/psql#connecting-with-ssl)
2. `Test-LiveKit/.secrets/supabase.env` を各 PC 上で作成し、`DATABASE_URL` に Session pooler の PostgreSQL URL と `sslmode=verify-full`、`sslrootcert` の**絶対パス**を設定する。パスワード中の URI 特殊文字は URL エンコードする。権限は所有者のみ読み書き可能にし、接続文字列をコマンド引数・チャット・Git・ログに出さない。既存の `.env` とローカル DB はまだ変更しない。
3. ローカルの `Test-LiveKit` ディレクトリを基準に次のコマンドで読み取り診断する。警告や非ゼロ終了が出る場合も想定どおりであり、マイグレーションは実行しない。

   ```sh
   uv --directory Test-LiveKit run python scripts/check_cloud_postgres.py --env-file .secrets/supabase.env
   ```

4. 接続結果と、表示された `vector_schema`・`vector_version`・`vector_type_visible`・`vector_cosine_operator_visible`・`hnsw_available`・`broad_default_table_roles`・`broad_existing_table_roles` の値だけを共有する。接続文字列、パスワード、証明書の内容は共有しない。こちらでアクセス制御を整える方法と、専用テスト DB・移行手順を確認してから進める。
