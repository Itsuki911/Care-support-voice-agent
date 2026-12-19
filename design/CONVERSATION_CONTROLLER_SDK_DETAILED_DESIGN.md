# Conversation Controller SDK 詳細設計書

- 版: v1.0（設計方針確定、実装前）
- 日付: 2026-12-18
- 対象: Care-support-voice-agent / evaluation-web / Voice Observability Engine / Agent Evaluation Sandbox
- 図: CONVERSATION_CONTROLLER_ARCHITECTURE.png、CONVERSATION_CONTROLLER_RECOVERY.png
- 本書は実装仕様のベースライン。確定事項と推奨初期値・PoC検証事項を区別する。

## 1. 目的・範囲

高齢者向けVoice Agentの自然な対話制御、安全制御、計算処理を共通化した独立SDKを、既存リポジトリに段階導入する。LiveKit標準を基準とし、音声通信・STT/TTS/VAD・標準割り込み等の再実装を避ける。汎用CoreをLiveKitやLangGraphに依存させず、Adapterを介して接続する。模擬データによる検証を基本とし、実施設の個人データを扱わない。

**独自データセットの作成は必須要件。** Controllerを組み込んだ実Agentを対象に、音声対話に限らず、将来のAgent Sandbox上でのツール実行、DB更新、状態遷移、安全性、障害復旧、コスト等まで広く評価する。

## 2. 確定方針（Decision Register）

| ID | 項目 | 確定仕様 |
|---|---|---|
| D01 | 配置 | 既存リポジトリ内の独立Pythonパッケージ |
| D02 | Native接続 | PyO3 + Maturin |
| D03 | 実行 | Python asyncio主導 |
| D04 | 通信 | プロセス内Event Dispatcher |
| D05 | 状態 | Redisを外部管理の正本とする |
| D06 | 設定 | 評価サイトで一元管理、セッション開始時に取得 |
| D07 | Rust導入 | Pythonベースラインを検証後、性能・リソース・精度を比較し改善確認された処理のみRust化 |
| D08 | Redis障害 | 独自制御と外部操作を停止、LiveKit標準会話のみ継続 |
| D09 | Worker障害 | 別Workerで自動復旧 |
| D10 | Redis環境 | ローカルDocker Redis、GCP移行時にマネージドRedisを検討 |
| D11 | Controller | ルールベース中心、必要に応じて予測モデル・LLM |
| D12 | 独自機能 | Shadowを初期値、機能別にActiveへ移行。相づち・沈黙時の声かけを優先 |
| D13 | Action優先度 | 安全停止 → ユーザー発話 → 通常応答 → 相づち → 能動的声かけ |
| D14 | 個人適応 | 初期から会話履歴を基に自動適応 |
| D15 | Guard | セッション・ターン・タスクの階層制限、重大度別の警告・一時停止・承認・強制停止 |
| D16 | ループ段階 | ルール → 判断特化AI検討 → 高難度Datasetで必要性を確認後LLM導入 |
| D17 | Usage | LLM・STT・TTS・Embedding・判断特化AIを対象 |
| D18 | コスト | 事前推定・予約・実績精算、Provider側とアプリ側の二重制限 |
| D19 | 料金 | 評価サイト管理、セッション開始時に固定 |
| D20 | Executor | 優先度キュー、負荷に応じ動的並列数調整、低優先度の遅延・中断・破棄 |
| D21 | ハードウェア | 評価サイトに専用監視・設定画面 |
| D22 | Audio | 幅広い特徴量、ストリーミング+区間バッファ、制御・個人適応・品質評価 |
| D23 | Trace | 軽量リアルタイム解析+終了後詳細解析。解析はVoice Observability Engineに一元化 |
| D24 | 観測 | OpenTelemetry共通形式、Langfuse Adapter |
| D25 | 評価 | LiveKit標準・Python版・Rust版比較。ルール主軸、LLM Judge・人間補助 |
| D26 | Dataset | 評価サイト一元管理、指定Google Driveへ保存、将来GCS対応 |
| D27 | 統合 | 既存機能維持・段階移行、音声フレームワーク非依存のCore |

判断特化AI（Jev、Qwen-Audio-3.1-Jev-Tiny等）はユーザー提示の候補であり、利用可否・モデル実体・日本語精度・入出力適合性・料金は採用前に検証する。現時点で採用確定モデルではない。

## 3. 全体構成・責務分離

![全体アーキテクチャ](CONVERSATION_CONTROLLER_ARCHITECTURE.png)

| 層 | コンポーネント | 責務 |
|---|---|---|
| 公開API | ConversationControllerSDK / SessionHandle | 初期化、セッション、イベント入力、状態参照、終了 |
| 制御基盤 | Session Manager / Recovery Manager | ライフサイクル、所有権、Redis状態保存、復旧 |
| 制御基盤 | Event Dispatcher / Task Manager | イベント配送、セッションごとの直列状態遷移、asyncタスク管理 |
| 制御基盤 | Config Manager | 設定取得・検証・バージョン固定 |
| 機能 | Controller / Guard / Usage / Audio / Executor | 対話判断、安全、使用量、特徴量、CPU計算 |
| 接続 | LiveKit Adapter / LangGraph Adapter / Harness Adapter | 音声・意味判断・外部操作の実行 |
| 接続 | Telemetry Adapter | イベントとOTel Spanの生成・送信のみ |
| 外部 | Redis | 論理セッション状態、所有権、予算・設定のスナップショット |
| 外部 | Voice Observability Engine | Trace Parser、軽量集計、終了後詳細分析 |
| 外部 | Evaluation Web / Backend | 設定・料金・評価・監視・Dataset・Scenarioの管理 |
| 外部 | Agent Evaluation Sandbox | 隔離実行、模擬DB/API、証跡回収、ルール/LLM評価 |

旧技術調査の6領域のうちTrace JSON ParserはD23によりSDKから外部エンジンへ移す。SDK内は5機能コンポーネント＋共通管理基盤とし、Trace処理の二重実装を避ける。SDKは音声・テキストの転送や業務ロジック自体を担当しない。

### 3.1 パッケージ構成

```text
conversation-controller-sdk/
  pyproject.toml
  Cargo.toml                 # 必要時にRust拡張を有効化する単一crate
  python/conversation_controller/
    __init__.py
    sdk.py
    models/{events,actions,session,config,usage}.py
    interfaces/{adapter,component,repository,config_provider}.py
    core/{session_manager,recovery_manager,event_dispatcher,task_manager,config_manager}.py
    components/
      controller/
      execution_guard/
      token_usage/
      audio_processor/
      parallel_executor/
    adapters/{livekit,langgraph,harness,telemetry}/
    infrastructure/{redis_repository,http_config_provider,metrics}.py
    errors.py
  rust/src/                 # Cargo.tomlでパス指定、初期は最小限
    lib.rs                  # PyO3公開境界
    controller.rs           # 計測後に追加
    usage.rs
    audio.rs
    executor.rs
    guard.rs
  tests/{unit,contract,integration,replay,failover}/
  benches/
  examples/
```

Maturinの混合プロジェクトとしてpython-sourceとmodule-nameを設定する（例: conversation_controller._native）。初期はPythonのみで動作する開発経路を確保し、Rust導入後もPython版を比較用に残す。Python対応バージョン・wheel対象（開発機macOS ARM/Windows、Linuxコンテナ）・CIの固定バージョンはPoCで決定する。Rust側の外部I/Oは原則禁止し、変換コスト込みで計測する。重いネイティブ処理はイベントループ外で実行、Python GIL解放が安全な箇所を検証する。

### 3.2 公開インターフェース（設計案）

```python
class ConversationControllerSDK:
    async def initialize(self): ...
    async def create_session(self, request: SessionRequest) -> SessionHandle: ...
    async def recover_session(self, request: RecoveryRequest) -> SessionHandle: ...
    async def shutdown(self): ...

class SessionHandle:
    async def publish_event(self, event: Event) -> PublishResult: ...
    async def get_state(self) -> SessionSnapshot: ...
    async def close(self, reason: str) -> None: ...

class ControllerBackend(Protocol):
    def decide(self, context: DecisionContext) -> DecisionResult: ...

class VoiceAdapter(Protocol):
    async def execute(self, action: Action) -> ActionResult: ...
    async def stop(self, generation_id: int) -> None: ...
```

ComponentはProtocolで依存を逆転し、Backend FactoryでPython/Rustを選択する。Action実行前の再検証はAdapter/Harnessで行う。LLMやモデルによる非同期の判断はTask Manager経由で候補イベントとして返す。SDKの公開APIは互換性を維持し、破壊的変更は明示的なバージョン管理を行う。

## 4. イベント・Action共通契約

イベントは不変の型付きPydanticモデルとし、以下の必須フィールドを持たせる。

| フィールド | 意味 |
|---|---|
| schema_version, event_id, event_type | スキーマ版・一意ID・種類 |
| session_id, turn_id, generation_id | 論理セッション・ターン・応答世代（不要時null） |
| owner_epoch, sequence | 所有世代・セッションの論理順序 |
| occurred_at, received_at | UTC時刻、受信時刻 |
| source, trace_id, span_id | 発生源と観測相関 |
| payload | イベント種類に応じた型付きデータ |

処理時間・タイマーにはプロセス内単調時計を使い、他Worker復旧時は過去の単調時計値を再利用しない。復旧後のタイマーは現在の状態・時刻で再評価する。event_idによる重複抑止、owner_epoch/generation_idによる古い結果の無効化、順序矛盾の検知を行う。

| 種別 | イベント例 |
|---|---|
| Session | SESSION_STARTED, SESSION_RECOVERED, SESSION_CLOSING, SESSION_CLOSED |
| Voice | USER_SPEECH_STARTED/ENDED, AGENT_SPEECH_STARTED/ENDED, OVERLAP_DETECTED |
| Transcript | TRANSCRIPT_PARTIAL, TRANSCRIPT_FINAL |
| Model | INFERENCE_STARTED/COMPLETED/FAILED, USAGE_REPORTED |
| Tool | TOOL_REQUESTED, APPROVAL_REQUIRED, TOOL_COMPLETED/FAILED |
| Safety/System | LIMIT_EXCEEDED, LOOP_DETECTED, TIMEOUT, LEASE_LOST, QUEUE_OVERLOAD |

Actionはaction_id、action_type、source_policy、priority、session/turn/generation/owner_epoch、valid_until、reason_code、parameters、config_versionを持つ。候補と実行結果を別イベントで記録する。例: WAIT, BACKCHANNEL, PROMPT, REQUEST_REPLY, INTERRUPT_REQUEST, STOP, REQUEST_APPROVAL, NO_OP。LiveKitが担当する標準発話制御を独自Actionで重複発火しない。

### 4.1 Event Dispatcher

セッションごとにbounded queueと単一state reducerを設ける。Critical（停止・認可）とRealtime（会話）を優先し、Background（観測配送）は分離。PCMフレームは専用ローカル経路。Criticalがキューに入らない場合は即座に安全停止フラグを立て、実行ゲートを閉じる。通常イベントは意味を失わない範囲でpartial/coalescingを許可し、確定イベントやUsageを安易に破棄しない。長いI/O・モデル推論・CPU処理はReducer内で待たず、完了イベントを戻す。各キューの上限、遅延、ドロップ数を観測する。

## 5. Redis状態管理・Worker復旧

![復旧アーキテクチャ](CONVERSATION_CONTROLLER_RECOVERY.png)

### 5.1 Redis Store

論理session_idはJob IDと分離し、Room・認証済みユーザー/会話識別子との対応を保存する。Key例：ccsdk:v1:{session_id}:state、config、owner、usage、guard、loop_history、checkpoint。cluster対応時も同一セッションキーは同一hash slotとする。状態・所有権・予約の関連更新は原子的に行う。

| データ | 方式 |
|---|---|
| state | status, worker_id, owner_epoch, generation_id, revision, turn_id, user/agent states, config_version, recovery_count |
| config | 検証済み不変設定・料金表版・ハッシュ |
| owner | Worker識別子、ランダムlease token、TTL。所有権獲得時に世代を更新 |
| usage/guard | 確定・予約・未精算使用量、制限カウンタ、期限、操作ID |
| checkpoint | 確定済み対話履歴または参照、適応プロファイル、完了/未確定操作状態 |
| loop_history | サイズ上限付き正規化操作の指紋と結果・進捗分類 |

音声フレーム、Socket、Task、実行中推論を保存しない。会話履歴は必要最小限の模擬データとし、秘密情報・個人情報・生音声をRedisや外部Traceに含めない。永続化/アクセス制御/バックアップは環境別に設計する。

### 5.2 ライフサイクル

CREATED → INITIALIZING → ACTIVE → CLOSING → CLOSED。
障害時は ACTIVE → DEGRADED（Redis断）または RECOVERING（Worker再割当）→ ACTIVE / FAILED。
FAILEDも停止・回収処理を経由する。

1. Session作成: 設定API検証 → owner lease獲得 → Redis checkpoint → Adapter bind。
2. ACTIVE: 状態遷移・Usage集計・外部操作の状態を更新。重要な状態は実行前に記録する。
3. close: Action受付停止 → cancel/await（期限付き）→ 最終使用量・状態記録 → listener解除・バッファ破棄 → lease解放・TTL設定。closeは冪等。

### 5.3 復旧手順

1. LiveKitの再割当機能を優先利用し、互換性・実際の再dispatch挙動をPoCで確認。
2. 新Workerは論理session_idから保存済みcheckpointと元のconfig_versionを取得。
3. 所有権の期限切れを確認し、新しいowner_epochとlease tokenを原子的に獲得。旧Workerの更新を拒否。
4. 使用量・予算・会話確定履歴・個人適応状態を復元。generation_id更新で旧推論を無効化。
5. 未確定Tool実行は照合するまで再実行しない。副作用操作は外部システム固有の冪等キー、永続操作台帳、照合が必要。
6. LiveKit Roomへ接続し、古い音声の再生を行わず、現在状態を再評価して復旧する。
7. 復旧不能時は新規外部操作停止、失敗記録、安全な終了またはユーザーへの再接続案内。

Redis leaseだけで分散環境の厳密な排他は保証されない。Harness/実行ゲートでも世代・操作IDを確認し、所有権不明時は副作用を起こさない。Redis障害時には独自Actionと外部操作を止め、既に確立された単一のLiveKit標準会話だけ継続。安全に単一Agentと確認できない場合は発話も停止する。Redis復旧後は所有権を再確認してから独自制御を再開する。Redisデータ自体が失われた場合の無損失復旧は保証しない。

### 5.4 初期値（暫定、負荷/障害テストで変更）

Heartbeat 5秒、lease TTL 15秒、復旧目標30秒以内、再試行3回、終了状態24時間、セッション最大120分、Redis通信タイムアウト1秒。ネットワーク遅延等でleaseが誤失効しないよう計測する。ローカルはDocker Redis + volume、必要な永続化設定を検証。将来のマネージドRedisは価格・耐障害性・接続性を評価して選択。

## 6. Config Manager・評価サイト連携

設定・料金の正本は評価サイトのバックエンド。Agent/環境ごとに版を発行し、セッション開始時に取得して検証、Redisに不変スナップショット保存。通常セッション中の設定変更は禁止し、次回から反映。復旧時は同じ版を使用。動的な負荷調整やユーザー特性の更新は、固定された許容範囲・安全ポリシー内のruntime stateとして扱う。

設定契約案（値は例）：

```json
{
  "schema_version": 1,
  "config_version": 3,
  "agent_id": "care-voice-agent",
  "controller": {
    "features": {"backchannel": "shadow", "silence_prompt": "shadow"},
    "policy_backend": "python"
  },
  "guard": {"policy_version": 1, "loop_detector": "rules"},
  "usage": {"price_version": "price-v1", "budget_policy": "default"},
  "audio": {"feature_profile": "wide", "enabled": true},
  "executor": {"min_workers": 1, "max_workers": 4, "dynamic": true},
  "telemetry": {"schema_version": 1}
}
```

各種閾値、最大回数、予算、対応モデル、価格単位、音声特徴量、並列数等を設定対象にする。安全必須制限の無効化は禁止。設定APIの認証・版管理・範囲検証・失敗時の扱いを実装する。未知の版・無効値はActiveにしない。設定取得障害時の検証済みキャッシュ使用条件は実装時のレビュー対象とする。

## 7. Conversation Controller

初期はルールベース中心、意思決定と実行は分離。LiveKit標準制御をPassthrough、独自PolicyをShadowで比較し、所定の合格基準に達した機能をActiveにする。

### 7.1 状態・判断

UserState（IDLE, SPEAKING, PAUSED, AWAY）とAgentState（IDLE, THINKING, SPEAKING, INTERRUPTED）を独立管理し、同時発話を表現する。turn/generation、最近の相づち、沈黙経過、発話特徴量、推論候補、個人プロファイルを判断Contextに持つ。決定的ルールは同期・短時間で実行、モデル推論はasyncタスクとして期限付きで起動する。Action Arbiterが候補の競合・鮮度・モード・安全性を再判定する。

| 優先度 | Action |
|---:|---|
| 1 | 安全停止・必須ガード |
| 2 | ユーザー発話・割り込み（標準LiveKitを尊重） |
| 3 | 通常応答 |
| 4 | AI相づち |
| 5 | 沈黙時の能動的声かけ |

相づちだけはユーザー発話中に許容される可能性があるため、通常応答や割り込みと区別し、頻度上限・直近状態・重複・被せ具合を検証する。古い候補・期限切れ・他Worker起源は実行しない。Shadowでは実行命令を発火させず、候補と標準動作結果を観測に残す。Execution GuardはShadowで無効化しない。

### 7.2 相づちと沈黙

相づちの内容・タイミング、沈黙時の待機と声かけを先行開発する。推奨初期実装は、定型相づちを中心に文脈・発話特徴量・頻度制限で候補を選び、必要時のみ意味判断を追加。沈黙は経過・直前の発話・会話状況・個人特性から判断し、離席・考え中・発話の切れ目を区別する。閾値と頻度は検証用初期値を評価サイトで管理する。定型/LLMの比率や詳細閾値は未確認のためPoCで決める。

### 7.3 個人適応

会話履歴から発話速度、間、応答長、相づちへの反応等を集計し、透明性のあるユーザー特性を更新。既存Memoryとプロファイル保存の責務を分離する。Session開始時にベースプロファイルを取得し、セッション内の観測で許容範囲内調整を行う。推定が不確かな場合は標準値を使う。適応の理由・変化幅・版を記録し、初期化・リセットに対応する。安全制限を自動適応で緩めない。

## 8. Execution Guard

セッション・ターン・タスクの各レベルで時間、ステップ、Tool回数、使用量を制限する。最も厳しい制約が有効。判断と実行停止は別責務のため、Tool/LLM送信前ゲートと、実行中の協調キャンセル・タイムアウト、外部操作の認証/承認を組み合わせる。

Phase 1: Tool名＋正規化引数で操作指紋を生成。結果/エラー、進展有無、短い時間窓、同一・交互反復、正当なretry回数を評価。単純な回数超過のみで全ケースを異常と断定しない。Phase 2: 判断特化AIの適合性を確認し、ルールを補完。Phase 3: 高難易度Datasetで不要反復や高回数に対する不足を確認した場合のみLLM判定を追加。モデル出力は補助判断で、必須上限を解除しない。

| 結果 | 動作 |
|---|---|
| WARN | ログ・UI通知、継続可 |
| PAUSE | 新規操作停止、原因確認 |
| REQUIRE_APPROVAL | 既存Approval Manager接続。期限切れ/拒否なら実行しない |
| STOP | 新規API禁止、協調キャンセル、実行済み副作用は照合 |

不明な外部実行状態は自動再試行しない。実行期限、権限、予算などハード制限は人間承認でも原則解除不可。解除が必要なら新たな上位権限・明示的設定として管理する。

## 9. Token Usage Manager

対象: LLM、STT、TTS、Embedding、判断特化AI。すべてをtokenとして扱うのではなくprovider/model/usage unit（input/output/cached/reasoning/audio tokens、秒、文字、リクエスト等）で正規化する。料金表には通貨、単位、価格版、モデル識別子、適用範囲を含む。固定小数点で計算。推定・確定・未確認を区別する。

実行フロー:
1. 構成・入力量・モデルに応じ最大想定使用量を見積もる。
2. session/turn/taskの全予算で原子的に予約。上限超えなら拒否。
3. 可能なProvider側の上限・レート/予算設定も適用（Providerごとの差を記録）。
4. request_idで実績を照合、累積Usageと差分を識別して重複防止。
5. 実績精算、未使用予約解放。使用量が取得できないケースは未確認のまま保守的に制御。

Provider側制限で全体の支出上限が保証できるとは限らない。送信済みAPIの課金を取り消せないことを前提とし、Sandbox LLM Gatewayの予約・計測と二重課金集計を避けるため実行IDを共有する。

## 10. Parallel Task Executor

Task Manager: asyncioによる非同期I/O、Task追跡、キャンセル、セッション単位の監督。Parallel Task Executor: 独立したCPU計算。単一セッションReducerの状態更新を並列化しない。初期Python実装では計算処理特性に合ったスレッド/プロセス実行を比較、Rust導入時は必要に応じRayon専用pool。

キュー優先度: 必須安全/音声制御 > 対話推論 > 音声特徴量 > バッチ/解析。クラス別同時実行上限を設け、低優先度を遅延/中断/破棄可能にする。安全イベントや確定Usageは破棄しない。負荷の平滑化・ヒステリシス・上下限により並列数の頻繁な変動を抑える。Rust/外部APIの実行をTask.cancelだけで強制終了できない場合は協調停止または隔離プロセスで扱う。

評価サイトにHardware/Runtime専用画面を設置:
- CPU、RAM、利用可能なGPU/VRAM（対応デバイスに限定）、CPU割当と対象Host/Container
- キュー長、待機時間、並列数、タスク状態、CPU秒、RSS
- 許容並列数の上下限、負荷閾値、キュー上限、動的調整の有効化
- セッションごとの負荷、過負荷履歴、ドロップ・キャンセル理由
- 通常設定はセッション開始時固定、実行中の自動調整は固定範囲内。

## 11. Audio Preprocessing

LiveKit等AdapterからPCMフレームを専用経路で受け、必要な区間をbounded ring bufferで扱う。フォーマット（sample rate、channel、encoding、frame duration、presentation timestamp）を明示して変換。初期比較条件の例: 16kHz mono int16 / 20ms（実際の取得形式に合わせ調整）。リサンプリングは必要な場合のみ。

抽出対象:
- 時間領域: RMS、peak、clipping率、エネルギー変動
- 時系列: 発話区間、沈黙長、発話速度（STTやアラインメントと連携）
- 周波数領域: F0/pitch、スペクトル重心、帯域エネルギー、必要に応じMFCC等
- 品質: 音量不足、フレーム欠損、処理遅延、推定SNR等（算出可能な条件で）

各特徴量には計測窓、単位、有効性、欠損、時刻を含める。複数の窓や抽出周期を設定可能にする。リアルタイム処理の遅延予算・過負荷時の優先度、欠損時の縮退を検証する。PCMをTraceやRedisに常時保存しない。STT/TTS/VAD/ノイズ除去等LiveKit標準処理を置き換えない。音声から医療的な状態を推定することは対象外。

## 12. Observability / Trace JSON Parser（SDK外）

SDKは正規化されたイベント・Traceの生成/配送のみ。Voice Observability Engineでリアルタイム軽量解析（遅延、エラー、安全制御件数）と終了後詳細解析（Action適切性、競合、回復、セッション比較、分布）を実施する。イベントをOpenTelemetryのSpan/Eventと属性へマッピングし、Langfuse Adapterで連携する。定義する相関ID: session_id, turn_id, generation_id, owner_epoch, action_id, request_id, trace_id, config_version, agent_version, dataset_version, scenario_version, run_id。標準OTel属性を使用できる場合は優先し、独自属性にはnamespaceを付ける。

Trace Parserはスキーマ版検証・欠損/重複データ処理・型変換・集計を担当。Insights Engineによる意味分類/LLM要約とは分離。重大な安全証跡を優先し、ログ不達が対話をブロックしないよう非同期キューを設ける。ただし証跡不足の評価ケースはPASSとしない。マスキング、保持期間、アクセス制御を評価サイトのポリシーに従う。

## 13. 独自Dataset・Sandbox評価

### 13.1 必須要件

完成したControllerを統合した実Voice Agentを対象に独自Datasetを作成する。既存Dataset Studioを活用し、入力テキスト/音声、期待応答、期待Action、時間情報、難易度、対象機能を収録。Datasetは評価サイトで版管理し、指定Google Driveフォルダにファイルを保存する（フォルダIDは別途設定する）。Google Driveの管理者権限ではなく必要なアクセス権のみ付与。StorageAdapterを定義し、将来GCSへ移行/拡張してもDataset論理ID・版・checksumを維持する。公開版を不変にし、datasetとtest scenarioを分離する。

### 13.2 評価ケース

| 領域 | ケース例 / 期待結果 |
|---|---|
| 対話 | 発話中の相づち、沈黙、割り込み、会話修復、発話途中のpause |
| 個人適応 | 速度・間・対話特性が異なる模擬ユーザーでの安定した適応 |
| 音声 | 雑音、音量、話速、周波数差、フレーム欠損への対応 |
| Tool/MCP | 実Toolと模擬外部APIの状態変化、禁止操作なし |
| DB/RAG/Memory | 専用テストDBの前後差分、会話間の隔離、期待結果 |
| Guard | 同一・交互ループ、正当retry、期限超過、承認拒否 |
| Usage | モデル別使用量、重複、予約競合、予算超過、Provider障害 |
| Worker/Redis | 障害注入、自動復旧、旧Worker拒否、未確定操作重複なし |
| Performance | 高負荷、キュー飽和、低優先度処理の縮退 |

低難易度（単一機能）→ 中（複数ターン・複数条件）→ 高（複数Tool・状態依存・障害/競合）へ拡張。音声/イベントReplayは決定論的ルールとタイミングの検証に使用。実Agentの連携評価はSandboxで実施する。リアルタイムLiveKit通話の完全再現は既存Sandbox基本設計の初期対象外のため、録音音声評価から開始し、リアルタイム評価環境を後続で拡張する。

### 13.3 Sandboxとの境界

既存Agent Evaluation SDK・Go Sandbox Engineとは別のSDKであり、Sandboxには音声Controllerを統合したAgentを配置する。Go EngineがDocker/test DB/schema-role/Simulator/resetを管理し、評価側PythonがDataset/Scenario/承認/予算/判定を管理する。Controller SDKは実行判断と観測を担当。実Toolの接続先は検証環境、外部サービスは模擬、ネットワークはGateway経由。会話単位にRedis論理状態や名前空間・個別権限も隔離し、reset時の残留検査に含める。評価側の2段階承認、予算上限、2〜5並列など既存Sandbox方針を維持する。

### 13.4 判定・比較方式

同じDataset/Scenario/モデル/環境/設定版で LiveKit標準（Passthrough）、Python独自版（Shadow/Active）、Rust版（同等機能・モード）を比較。Shadowは判断一致と候補品質、Activeは実際の音声/Actionを測る。ルールによる事実検証を主軸とし、必須FAILをLLM Judgeや人間主観で上書きしない。LLM Judgeは会話品質・意図・自然さの補助、人間評価は標本の妥当性確認や一致度評価。評価データは模擬のみとし、高齢者への有効性そのものはこのテストだけで断定しない。

## 14. テスト、合格基準、段階導入

| 種別 | 検証対象 |
|---|---|
| 単体 | 状態遷移、Policy、時間窓、Guard、Usage重複防止、Audio数値 |
| 契約 | Python/Rustの入出力/例外、全Adapter、Redis/Config schema |
| Replay | 同一入力・時刻・設定で判断が再現されること |
| 統合 | 既存LiveKit、LangGraph、Approvals、Memory/RAG、評価サイト |
| 障害 | Worker強制終了、Redis断、古いlease、重複イベント、未確定Tool |
| 負荷 | 連続音声とバックグラウンド処理、フレーム欠損、キュー飽和 |
| E2E | 挙動評価、Sandbox Tool/DB差分、reset、ルール/LLM補助 |

初期の品質ゲート: 必須安全ルール漏れ0（対象テスト内）、副作用重複0（対象テスト内）、不正な旧世代Action0、必須結果の欠損をPASSにしない。性能指標はp50/p95/p99、CPU秒、peak RSS、スループット、フレーム欠損、発話遮断、割り込み成功、自然さ、誤停止。具体的な音声品質・遅延・Rust採用閾値は基準測定後に設定する。過去の技術調査の速度倍率は仮説であり保証しない。

| Stage | 内容 | 完了条件 |
|---|---|---|
| 0 | LiveKit版・イベント・復旧、Redis、SDK buildのPoC | 互換性と既存経路のベースライン |
| 1 | SDK共通基盤、Redis所有権、設定・イベント契約 | unit/contract tests PASS |
| 2 | 既存Agent Adapterと観測、Guard/Usage基盤 | Passthrough維持、危険な副作用なし |
| 3 | Controller、AI相づち・沈黙、個人適応 | Shadowで比較データ収集、ルール基準 |
| 4 | Audio、Executor、Hardware画面 | 負荷・遅延・品質計測、管理画面 |
| 5 | Worker自動復旧・Observer解析・設定/評価統合 | 障害注入と再現性テスト |
| 6 | 独自DatasetとSandbox連携 | 実Agent比較、Tool/DB/安全評価 |
| 7 | 機能単位Active化、Rust化候補比較 | 性能・品質・安全基準を満たす機能だけ採用 |

既存コードの移行対象: Test-LiveKit/agent.py（SDK導入・LiveKitイベント）、voice_telemetry.py（観測と直接制御の切り分け）、session_monitor.py/observability.py（Usage/Trace）、agent_runtime_config.py（設定Provider）、approvals.py（Harness）、evaluations/dataset_runner.py（将来Sandbox/E2E）、evaluation-web（管理UI）。現在の設定画面にはプレビューのみの箇所があり、実設定保存・配信APIを追加する。LangGraph統合とVoice Observability Engine/Sandboxは各設計に従い段階的に接続する。リポジトリは未変更。

## 15. 実装前の要確認・推奨値

- LiveKitのSDKバージョン、標準制御と独自Actionの実行境界、再dispatchの実動作。
- Redisクラッシュ時の耐久性、lease/fencingの実装と外部操作台帳の整合性。
- 評価サイト設定APIの認証/版/キャッシュ、設定と価格表のスキーマ、指定DriveフォルダID。
- 相づちの定型/モデル生成方式、Policyの詳細閾値、特徴量抽出周期、モデルの候補・予算、動的負荷調整値。
- Rust NativeのGIL・FFI境界、対象OS、ビルドCI、Python/Rust同等性。
- Dataset件数・難易度配分・人間評価手順・合格値は別途決定。
- GPU監視対応性、Redis接続監視と復旧性能、外部サービスが提供する予算制限機能。
- 整合性・権限・障害を含むテスト完了前に本番Activeへ移行しない。

## 16. 参照資料

- [初期設計書 v0.3](https://drive.google.com/file/d/1d6v3obMsiABnHn56HFnjgPeT5_xeSUdt/view)
- [Rust内部コンポーネント技術調査](https://docs.google.com/document/d/1dRZM7G7j7MW8FrEX4zUXxPPHgrJhux1d/edit)
- [Agent Evaluation Sandbox 基本設計書](https://docs.google.com/document/d/1djgdR2eQwBX84H7kbIpo3gDxh0q6aq0x/edit)
- [Care-support-voice-agent](https://github.com/Itsuki911/Care-support-voice-agent)（先行静的調査時のmain tree SHA: 9e19434a2f66827d22e93045b954aff0538e2aff）
- [LiveKit server lifecycle](https://docs.livekit.io/agents/server/lifecycle/)
- [Redis transactions](https://redis.io/docs/latest/manual/transactions/)、[distributed locks](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)、[replication](https://redis.io/docs/latest/manual/replication/)
- [Maturin](https://www.maturin.rs/)、[redis-py](https://redis.io/docs/latest/develop/clients/redis-py/)

本書は会話で確定した方針と設計提案を統合したものであり、実装済み仕様や性能保証を示すものではない。
