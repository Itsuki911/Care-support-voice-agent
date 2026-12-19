# Agent Evaluation Sandbox — 技術要件・基本設計書

- 作成日：2026-12-13
- 対象：Care-support-voice-agent / evaluation-web
- 版：1.0（基本方針確定・実装前）
- 関連：[詳細設計書](02_detailed_design.md) ／ [全体アーキテクチャ](03_architecture.png)

## 目次
1. [目的・対象範囲](#1-目的対象範囲)
2. [決定事項・技術要件](#2-決定事項技術要件)
3. [全体構成・責務](#3-全体構成責務)
4. [評価実行フロー](#4-評価実行フロー)
5. [テスト環境・安全性](#5-テスト環境安全性)
6. [評価方式](#6-評価方式)
7. [技術スタック](#7-技術スタック)
8. [開発順序・完了条件](#8-開発順序完了条件)

## 1. 目的・対象範囲

既存のDataset評価を、実際のAI Agentが隔離環境内でツールを実行し、DBや外部サービスの状態変化まで検証できる統合評価基盤へ拡張する。評価サイトの既存機能（Dataset管理、2段階承認、コスト見積もり、予算制御、結果表示）を再利用する。

初期対象は信頼済みの自作Agent。ローカルで開発・実行し、LLM等の従量課金APIを除く基盤費用は原則無料・OSSとする。将来の複数Agent対応・GCP移行を考慮する。任意の第三者コード実行サービス、本番DB・実Gmail等への書き込み、リアルタイム音声通話の完全再現は初期対象外とする。録音音声のSTT経由評価は既存経路を維持する。

## 2. 決定事項・技術要件

| Phase | 確定した方向性 |
|---|---|
| 1 | Agent全体をSandbox内で実行。管理・評価は外部に配置 |
| 2 | 本番とは別の検証専用PostgreSQLを共通利用し、会話ごとにSchema・Roleを分離 |
| 3 | 実ツールを実行し、外部サービスの接続先をOSS中心のシミュレーターへ切替 |
| 4 | 独自Agent Evaluation SDKによる共通接続 |
| 5 | Test ScenarioをDatasetから独立管理し、公開済みDataset版を参照 |
| 6 | Dataset実行単位でSandboxを再利用。会話間でResetと隔離検証を必須化 |
| 7 | ルールベース評価を主軸とし、整備済みデータとルール結果をLLMが補助評価 |
| 8 | Python＋Go。既存AI・評価処理はPython、新規インフラ管理はGo |

非機能要件：初期並列数2、最大5（全体上限）。同一Workerの会話は直列実行。再現可能な設定の固定、全実行の相関ID、予算上限・停止、異常時の回収、最小権限、外部への副作用防止を必須とする。性能・隔離性はPoCで検証する。

## 3. 全体構成・責務

![全体アーキテクチャ](03_architecture.png)

| 層 | 主要責務 |
|---|---|
| Evaluation Web（既存） | Dataset / Scenario / 実行承認 / 結果・進捗表示 |
| Python Application | 既存API・Dataset Runner、Scenario管理、承認・予算管理、評価パイプライン |
| Go Sandbox Engine | Worker、Docker、Test DB、Simulator、Reset、リソース・ネットワーク、回収管理 |
| Sandbox Worker | Evaluation SDK、Agent、実ツール、MCP、Memory/RAG、セッション専用の模擬サービス |
| Test DB | 検証専用DB。Schemaと専用Roleで会話単位に分離 |
| LLM Gateway | 外部APIへの唯一の許可経路。使用量予約・計測・停止を強制 |
| Evaluation Engine（Python） | 証跡回収、ルール判定、Judge Context Builder、LLM補助評価、結果保存 |

GoはコンテナやDBのライフサイクルを管理し、Python側は何を評価するかを管理する。Agentは管理API・Dockerソケット・本番資格情報を持たない。

## 4. 評価実行フロー

1. Dataset版・Scenario版・Agent版・モデル・並列数を選択し、1回目の実行承認を行う。
2. Agent・Memory・評価LLM・必要なSTT/TTS等の最大使用量を見積もり、2回目の承認で設定と予算を固定する。
3. Go EngineがWorkerを生成し、各会話に専用Schema・Role・Seed・シミュレーター状態を準備する。
4. SDKを介して会話を実行。実ツールが検証用接続先を操作する。
5. 書き込みを停止して実行証跡・DB/APIの差分を回収する。
6. Agentプロセス、認証情報、DB Schema、一時領域、Simulator状態をResetし、検証PASS後のみ同じWorkerを次の会話へ割り当てる。失敗時は隔離・破棄する。
7. Sandbox外でルール評価を実行し、必要な場合だけLLM補助評価を行う。結果は既存評価サイトへ保存・表示する。
8. Dataset終了・停止・異常時に全Workerを回収する。

## 5. テスト環境・安全性

### Test Scenario

Datasetは既存の入力・期待応答・期待ツール名を保持する。Scenarioは初期DB/API状態、必要機能、期待状態・操作、禁止操作、障害注入、模擬承認条件を定義する。公開版は不変とし、会話IDに対応する条件を設定できるようにする。

### 隔離と再利用

- 専用Test DBは本番DB・評価結果DBと分離。会話ごとにSchema・Role・認証情報を生成／削除する。`search_path`だけに依存せずDB権限を強制する。
- Workerの読み取り専用イメージは再利用し、Agentプロセスと会話用の書き込み領域は毎回新しくする。1 Workerに同時に複数会話を割り当てない。
- 実Gmail/Calendar等へ接続せず、状態を持つEmulatorやMock Serverを用いる。OSSの不足部分は必要なAPIだけ補完する。
- Resetの検証に失敗した場合は再利用しない。管理者権限、ホストマウント、Dockerソケット、本番資格情報を渡さず、外部通信は許可されたGatewayに限定する。

Schema分離・コンテナ再利用は完全なセキュリティ境界ではない。初期の信頼済みAgentという前提を維持し、残留・干渉が防げない依存機能は有効化しない。

## 6. 評価方式

| 順序 | 処理 |
|---|---|
| 1 | Artifact Collector：ツール実行、DB/APIの前後状態、承認、エラー、使用量を回収 |
| 2 | Assertion Engine：実行結果、必須操作、禁止操作、状態変化、安全性、隔離性を確定評価 |
| 3 | Judge Context Builder：ルール結果と必要な証拠を抽出・正規化・マスキング・圧縮 |
| 4 | LLM-as-a-Judge / DeepEval：意図理解、応答品質、結果との整合性、障害対応の妥当性を補助評価 |
| 5 | Aggregator：確定評価と補助評価を分けて保存し、最終判定をプログラムで算出 |

必須ルールFAILはLLM評価で覆せない。証跡不足はPASSとしない。LLM評価が失敗・未実施の場合もルール結果を保存する。

## 7. 技術スタック

| 用途 | 採用方針・候補 |
|---|---|
| UI / API | Next.js / TypeScript、既存Python API・FastAPI（新規管理API候補） |
| 制御基盤 | Go、Docker Engine API / Go SDK、context・goroutine・channel |
| DB | PostgreSQL、pgx（Go）、SQLAlchemy / psycopg / Alembic（Python）、pgvector |
| SDK | Python、Pydantic、言語非依存JSON Lines |
| 内部通信 | gRPC / Protocol Buffers（推奨案） |
| API再現 | Vercel Emulate、WireMock OSS、MCP Python SDK（互換性検証後に採用） |
| 評価・観測 | 独自Assertion Engine、DeepEval、OpenTelemetry、Langfuse |
| テスト | Go testing / Testcontainers for Go、pytest |
| 将来 | gVisor、GCP / GKE、Kubernetes Provider |

## 8. 開発順序・完了条件

| Stage | 開発内容 |
|---|---|
| 0 | Schema権限、Mem0/pgvector、SDK、Emulator、ResetのPoC |
| 1 | Go Engine、Docker Provider、Worker管理、停止・回収 |
| 2 | Test DB / Simulator Manager、Session Reset Engine |
| 3 | SDKと既存Agent接続、Gateway予算制御 |
| 4 | Scenario管理、Assertion、Judge Context、評価結果統合 |
| 5 | 既存UI・Dataset Runner統合、2段階承認、負荷・安全性テスト |
| 将来 | gVisor・GCP対応、リアルタイム音声評価、追加Agent・Simulator |

**初期完了条件：** Datasetから実Agentを実行し、実ツールによるTest DB更新・模擬API状態を検証できること。2〜5並列で実行・停止でき、再利用時に状態残留検査が動作し、異常時に回収できること。必須ルールのFAILがLLMで上書きされず、予算超過時に新規外部API呼び出しを拒否できること。

### 設計のステータス

8 Phaseの方向性は確定。具体的なAPI、初期制限値、ディレクトリ、通信方式、ライブラリは詳細設計上の提案であり、PoCで調整する。既存の[旧Sandbox設計](https://github.com/Itsuki911/Care-support-voice-agent/blob/main/evaluation-web/SANDBOX_SPEC.md)から、会話単位のコンテナ生成をDataset単位の再利用へ、管理言語をPythonからGoへ変更する。本書は実装済みの機能を示すものではない。
