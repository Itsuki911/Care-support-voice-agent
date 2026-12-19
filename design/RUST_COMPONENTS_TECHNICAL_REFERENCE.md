# Conversation Controller SDK — Rust内部コンポーネント技術調査

2026-12-04 | 技術選定案（未実装）

## 目次
- [1. 前提と選定結果](#1-前提と選定結果)
- [2. Conversation Controller](#2-conversation-controller)
- [3. トークン集計](#3-トークン集計)
- [4. Trace JSON解析](#4-trace-json解析)
- [5. 音声前処理](#5-音声前処理)
- [6. 並列タスク制御](#6-並列タスク制御)
- [7. 実行制限・ループ検知](#7-実行制限ループ検知)
- [8. 内部構成と評価方法](#8-内部構成と評価方法)

## 1. 前提と選定結果

既存の [INITIAL_DESIGN.md v0.3](https://drive.google.com/file/d/1d6v3obMsiABnHn56HFnjgPeT5_xeSUdt/view) に従い、Python主導のイベント駆動、汎用CoreとLiveKit Adapterの分離、機能別のPassthrough / Shadow / Activeを維持する。LiveKitの通信・STT/TTS/VAD・標準発話交代・割り込み処理は再実装しない。Rustは独自判断やCPU負荷の高い処理の候補であり、以下の6領域をすべてRust化することを決定する文書ではない。Python SDKの作成方法は対象外。

| コンポーネント | 第一候補 | 比較用の高速化目標（仮説） | Rust化優先度 |
|---|---|---|---|
| Conversation Controller | 標準ライブラリ enum / match | 2–10倍（ルール処理のみ） | 高：独自Policyの検証後 |
| トークン集計 | std、tiktoken-rs（必要時） | 2–10倍（大量集計）、既存tokenizer比は未確定 | 低 |
| Trace JSON解析 | serde / serde_json、Rayon | 1–4倍（標準json＋Python集計比） | 中：評価系の負荷次第 |
| 音声前処理 | std、rubato、rustfft | 5–30倍（純Pythonサンプルループ比） | 高：独自DSPが必要な場合 |
| 並列タスク制御 | Rayon、標準ライブラリ | 2–3.5倍（4 vCPU、同一Rust逐次処理比） | 中 |
| 実行制限・ループ検知 | std、thiserror | 2–10倍（大量判定のみ） | 高：安全性・決定性重視 |

**倍率は実測でも公開ベンチマークの転用でもなく、PoCで検証する仮の目標レンジ。** 小規模入力や既存ネイティブライブラリとの比較では1倍未満になる可能性もある。性能よりも責務分離、正確性、遅延の安定性を優先する。

コードは各機能の概念を理解するための独立した短い例。コンパイル・実行検証は未実施。`struct` はPythonのdataclass、`enum` は選択肢を表す型、`&T` は借用（コピーせず参照）、`&mut T` は変更可能な借用、`Option<T>` は値またはNone、`Result<T,E>` は成功またはエラーに相当する。

## 2. Conversation Controller

**役割・処理**：会話イベントと予測モデル・LLMの判断結果を受け、独自の適応Policy、AI相づち、沈黙時の声かけなどの候補を調停する。古い応答を破棄し、LiveKit Adapterへ実行候補を返す。意味理解・音声再生そのものは行わない。

**技術**：Rust標準の `enum`, `match`, `struct` で明示的状態と遷移を定義。`serde` は設定・リプレイ用、`thiserror` は型付きエラー。初期は汎用FSMフレームワーク不要。時刻は単調時計、イベントには session ID・turn ID・generation ID を持たせる。機能ごとに最終制御者を一つに限定する。

```rust
#[derive(Clone, Copy)]
enum Mode { Passthrough, Shadow, Active }
enum Action { Wait, Backchannel, Prompt }
struct Context {
    user_speaking: bool,
    agent_speaking: bool,
    silence_ms: u64,
    backchannel_due: bool,
}
fn decide(c: &Context, mode: Mode, expected: u64, generation: u64)
    -> Option<(Action, bool)> {
    // 古いターンと標準制御モードでは独自Actionを出さない
    if expected != generation || matches!(mode, Mode::Passthrough) {
        return None;
    }
    let action = match c {
        // 相づちの実行可否は別途Arbiterで安全確認する
        Context { agent_speaking: true, .. } => Action::Wait,
        Context { user_speaking: true, backchannel_due: true, .. }
            => Action::Backchannel,
        Context { user_speaking: false, silence_ms, .. }
            if *silence_ms > 5000 => Action::Prompt,
        _ => Action::Wait,
    };
    // Shadowでは候補を記録するだけ。trueの場合のみ実行候補
    Some((action, matches!(mode, Mode::Active)))
}
```

閾値は説明用。実際には個人特性、相づち頻度、割り込み状態、権限、Action競合を検証する。速度目標：大量の純Pythonルール評価に対して2–10倍、単一イベントの判定は元々軽量で体感改善は小さい。LLM推論時間は対象外。

参考：[Rust match](https://doc.rust-lang.org/book/ch06-02-match.html)、[thiserror](https://docs.rs/thiserror/latest/thiserror/)、[LiveKit turn handling](https://docs.livekit.io/reference/agents/turn-handling-options/)、[Adaptive interruption](https://docs.livekit.io/agents/logic/turns/adaptive-interruption-handling/)。

## 3. トークン集計

**役割・処理**：モデルから返るusageをセッション別に累積し、実行予算の判断材料を提供する。送信前に必要ならトークン数を推定する。請求値はプロバイダーusageを正とし、推定値とは分離する。

**技術**：標準 `HashMap`、`u64`、`checked_add`、`serde`。OpenAI系の事前推定には `tiktoken-rs`、他モデルは対応するtokenizerまたは提供元のカウントAPIを使用。モデル・encodingを固定し、tokenizerを再利用する。未知のモデルを別encodingに黙ってフォールバックしない。

```rust
use tiktoken_rs::CoreBPE;

fn estimate_text(text: &str, encoder: &CoreBPE) -> usize {
    // テキスト単体の推定。メッセージ構造・Tool定義は別途扱う
    encoder.encode_ordinary(text).len()
}

#[derive(Default)]
struct Usage { input: u64, output: u64 }
impl Usage {
    fn add(&mut self, input: u64, output: u64) -> Option<()> {
        // オーバーフロー時は更新せずNoneを返す
        let i = self.input.checked_add(input)?;
        let o = self.output.checked_add(output)?;
        self.input = i;
        self.output = o;
        Some(())
    }
}
```

本番では request IDによる重複排除、streaming累積値と差分の区別、cached/reasoning/audio tokensなどをproviderごとに正規化する。料金計算は別の価格表と固定小数点で行う。速度目標：大量の純Python usage集計2–10倍。PythonのOpenAI tiktokenもRust実装を利用するため、tokenize自体は高速化を保証できない（同一encodingで実測）。小規模ならPythonを維持してよい。

参考：[tiktoken-rs](https://docs.rs/tiktoken-rs/latest/tiktoken_rs/)、[OpenAI tiktoken](https://github.com/openai/tiktoken)、[token counting cookbook](https://developers.openai.com/cookbook/examples/how_to_count_tokens_with_tiktoken)。

## 4. Trace JSON解析

**役割・処理**：Controllerのイベントログをオフラインで解析し、応答遅延、Action競合、割り込み失敗などの集計を返す。評価サイトのLangfuse TopicsやLLMによる意味分類は独立させる。音声リアルタイム経路では実行しない。

**技術**：`serde` + `serde_json` による型付きJSON解析。大きいNDJSONは行単位で読み込む。独立した大量Traceの並列解析に `rayon`。表形式の高度な分析は必要に応じPolarsを別途比較（Python PolarsもRustベース）。

```rust
use serde::Deserialize;
use std::io::{self, BufRead};

#[derive(Deserialize)]
struct Trace { latency_ms: u64, failed: bool }

fn summarize(reader: impl BufRead) -> Result<(u64, u64), Box<dyn std::error::Error>> {
    let mut count = 0_u64;
    let mut failures = 0_u64;
    for line in reader.lines() {
        let row: Trace = serde_json::from_str(&line?)?;
        count += 1;
        failures += u64::from(row.failed);
        // latency_msからヒストグラムを更新する処理は省略
        let _ = row.latency_ms;
    }
    Ok((count, failures))
}
```

入力は1行1JSONの内部正規化形式の例であり、Langfuseの実際のJSONスキーマとは異なる。実運用ではschema version、サイズ上限、欠損・異常行の記録、個人情報の除去を行う。速度目標：標準Python json＋ループ集計比1–4倍。orjsonやPolars比では差が縮小し、Rust化不要の可能性がある。

参考：[serde_json](https://docs.rs/serde_json/latest/serde_json/)、[Serde](https://docs.rs/serde/latest/serde/)、[Rayon](https://docs.rs/rayon/latest/rayon/)。

## 5. 音声前処理

**役割・処理**：LiveKitから取得したPCMフレームに対し、独自Policyに必要な音量・特徴量を計算。必要時のみサンプルレート変換等を追加する。LiveKit標準のノイズ除去、VAD、STT/TTSを置き換えない。

**技術**：標準slice/iterator（RMS・ピーク・クリッピング率）、`rubato`（リサンプリング）、`rustfft`（周波数特徴量が必要な場合）。FFT planner・作業バッファを再利用。初期はRMSなどの小規模な計測から始める。

```rust
fn rms(pcm: &[i16]) -> f32 {
    if pcm.is_empty() { return 0.0; }
    // 16bit整数PCMを-1〜1に正規化し、二乗平均平方根を計算
    let energy: f32 = pcm.iter().map(|&sample| {
        let x = sample as f32 / 32768.0;
        x * x
    }).sum();
    (energy / pcm.len() as f32).sqrt()
}
// rubatoの変換器はセッションごとに保持し、連続フレームに再利用する
```

16kHz/20msなら320サンプル（モノラル）。フレームごとの割り当て・コピーを避ける。フレーム欠落やサンプルレート変更を処理し、リサンプラーの内部遅延を測定する。RMSだけでは発話終了や発話意図は判断できない。速度目標：純Pythonサンプルループ比5–30倍。NumPy/SciPy・LiveKit native処理比は0.5–2倍程度を検証対象とし、品質劣化は許容しない。

参考：[rubato](https://docs.rs/rubato/latest/rubato/)、[RustFFT](https://docs.rs/rustfft/latest/rustfft/)、[LiveKit turn tuning](https://docs.livekit.io/agents/logic/turns/tuning/)。

## 6. 並列タスク制御

**役割・処理**：独立したCPU計算（複数Traceの解析や独立した特徴量バッチ）を並列化する。Python主導の非同期I/Oと同一会話内の状態遷移は並列化しない。

**技術**：`rayon` の専用 `ThreadPool` と `par_iter`。Rust側に独立した非同期I/Oが必要になった場合のみ `tokio`、`Semaphore`、`tokio-util::CancellationToken` を追加する。初期は二重ランタイムを避ける。

```rust
use rayon::{prelude::*, ThreadPool};

fn batch_energy(pool: &ThreadPool, frames: &[Vec<i16>]) -> Vec<f32> {
    // poolは起動時に一度作成。rmsは前節の関数
    pool.install(|| frames.par_iter().map(|frame| rms(frame)).collect())
}
```

`ThreadPoolBuilder::new().num_threads(n).build()` で専用プールを構築。GCPのvCPU割当と他処理を考慮してnを設定する。処理待ちキューに上限を設け、過負荷時は優先度の低い解析を遅延または破棄。リアルタイム音声をオフライン解析で待たせない。速度目標：4 vCPUで十分大きい独立CPU処理を同一Rust逐次版の2–3.5倍。Python逐次版との比率はアルゴリズム依存で未確定、Python multiprocessing/native並列版とも比較する。1 vCPUでは並列化が逆効果の場合もある。

参考：[Rayon](https://docs.rs/rayon/latest/rayon/)、[Tokio Semaphore](https://docs.rs/tokio/latest/tokio/sync/struct.Semaphore.html)、[CancellationToken](https://docs.rs/tokio-util/latest/tokio_util/sync/struct.CancellationToken.html)。

## 7. 実行制限・ループ検知

**役割・処理**：同じTool呼び出しの反復、最大ステップ数、実行期限、トークン予算を監視して、停止・人間確認の判断を返す。業務操作の認可は既存Harnessが担当する。

**技術**：`std::time::Instant`、`std::collections::VecDeque`、`HashMap`、`thiserror`。短い履歴窓の完全一致検知から開始。Tool名＋正規化引数を指紋化し、結果や進捗も考慮する。並列実行の予算予約は原子的に管理する。

```rust
use std::{collections::VecDeque, time::Instant};

#[derive(Debug)]
enum Stop { Timeout, StepLimit, TokenLimit, Repeat }
struct Guard { deadline: Instant, steps: u32, recent: VecDeque<String> }
impl Guard {
    fn check(&mut self, key: String, remaining_tokens: u64) -> Result<(), Stop> {
        if Instant::now() >= self.deadline { return Err(Stop::Timeout); }
        if self.steps >= 30 { return Err(Stop::StepLimit); }
        if remaining_tokens == 0 { return Err(Stop::TokenLimit); }
        // 直近10件のうち同一操作が既に3回なら停止候補
        if self.recent.iter().filter(|x| *x == &key).count() >= 3 {
            return Err(Stop::Repeat);
        }
        if self.recent.len() >= 10 { self.recent.pop_front(); }
        self.recent.push_back(key);
        self.steps += 1;
        Ok(())
    }
}
```

上限は例示で、正当な再試行との区別が必要。実行前に予算を予約し、usage確定後に精算する。Rustの停止判定は外部APIやPython処理を自動的に中断しないため、実行側のキャンセル・タイムアウト連携が必要。強制隔離は別プロセスなどで行う。速度目標：純Pythonで大量の履歴照合を行う処理比2–10倍。通常の1回の判定は軽量でコスト削減より事故防止が主目的。

参考：[VecDeque](https://doc.rust-lang.org/std/collections/struct.VecDeque.html)、[thiserror](https://docs.rs/thiserror/latest/thiserror/)、[CancellationToken](https://docs.rs/tokio-util/latest/tokio_util/sync/struct.CancellationToken.html)。

## 8. 内部構成と評価方法

```text
rust-core/
  Cargo.toml
  src/
    lib.rs           # 公開するRust内部型・機能
    controller.rs    # 独自Policy・Action調停
    usage.rs         # トークン集計
    trace.rs         # オフライン集計
    audio.rs         # 音声特徴量
    executor.rs      # CPU専用プール
    guard.rs         # 実行制限
  tests/             # 状態遷移・境界・Replay
  benches/           # Criterion
```

初期は単一crate内のモジュール分割を推奨。ControllerがGuardを参照し、Usageが予算判断に値を提供する。Audioは独立した特徴量を返し、Executorは独立CPU処理を担当、Traceは非同期に観測データを集計する。循環依存やセッションをまたぐ状態混在を避ける。依存ライブラリは実際に必要になった時点で追加し、検証済みバージョンを固定する。

### ベンチマーク計画

- Rustはreleaseビルド、Pythonは通常のCPythonと既存最適化ライブラリ版を比較。アルゴリズム・入力・結果品質・vCPUを統一する。Rust単体と呼び出し込みの時間を分ける。
- Controller：同じイベント列1万件、Guard：同じ履歴と予算判定1万件、Usage：同じ日本語・英語テキストおよびusageログ、Trace：100/1,000/10,000件、Audio：16kHz/20msの同一PCM、Executor：1/2/4 vCPU相当で比較する。
- 指標：p50/p95/p99処理時間、CPU秒、peak RSS、スループット、音声フレーム欠落、Action一致率、停止漏れ、誤停止率。CriterionでRust単体、Python側も同等の反復測定を実施。
- 採用判断：正しさ・音声品質・制御権の維持を必須とし、速度と運用コストの改善が確認できた処理のみRust化する。Shadowで比較し、Activeに移行する。
- GCP費用：対象処理が全体の20%で5倍高速化なら全体の時間削減は16%（同一割当・直列・変換費用なし）。LLM/API待ちや固定費、Cloud Runの課金方式、同時実行、メモリ割当を含む実測では異なる。

参考：[Criterion](https://docs.rs/criterion/latest/criterion/)。

本書は既存設計書への追加技術調査であり、既存設計・リポジトリの変更や性能保証を行うものではない。
