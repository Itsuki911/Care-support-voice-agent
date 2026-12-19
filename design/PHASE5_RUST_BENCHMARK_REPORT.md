# Phase 5 Python ベースライン vs Rust コア 実測比較レポート

- 実施日: 2026-12-19
- 参照設計:
  - [Conversation Controller SDK 詳細設計書](CONVERSATION_CONTROLLER_SDK_DETAILED_DESIGN.md)（D07: 計測ベース選択的 Rust 化）
  - [Rust 内部コンポーネント技術調査](RUST_COMPONENTS_TECHNICAL_REFERENCE.md)（Section 8: ベンチマーク計画）

## 1. 計測環境・条件

- **Python ベースライン**: CPython 3.11.15（[python_baseline.py](../conversation-controller-sdk/benches/python_baseline.py)）
- **Rust コア（単体・FFI 変換コスト除外）**: `rustc 1.83.0` `--release` ビルド（Docker `rust:1.83-alpine`、[bench_baseline.rs](../conversation-controller-sdk/rust/src/bin/bench_baseline.rs)）
- **同等性テスト**: `cargo test` 3/3 PASS（[core_tests.rs](../conversation-controller-sdk/rust/tests/core_tests.rs)）— Controller の Passthrough/Shadow/Active・世代拒否、Guard のループ/予算検知、Audio の無音/440Hz 正弦波 RMS/クリッピング率の一致を確認

## 2. 実測結果

| コンポーネント | 計測条件 | Python p50 / p95 / p99 | Rust (`--release`) p50 / p95 / p99 | 単体高速化倍率 (p50) |
|---|---|---|---|---:|
| `Controller` | 10,000 回 | `6.4 µs` / `9.4 µs` / `14.6 µs` | `0.020 µs` / `0.030 µs` / `0.031 µs` | **~320x** |
| `ExecutionGuard` | 10,000 回 | `8.2 µs` / `8.8 µs` / `19.2 µs` | `0.120 µs` / `0.140 µs` / `0.211 µs` | **~68x** |
| `AudioPreprocessor` | 16kHz/20ms (320 samples) × 1,000 フレーム | `42.4 µs` / `53.4 µs` / `75.2 µs` | `0.361 µs` / `0.371 µs` / `0.441 µs` | **~117x** |

## 3. 方針 D07 に基づく採用判断

1. **`Controller` / `ExecutionGuard`: 現時点では Python 維持（Rust 化見送り）**
   - 単体では 68〜320 倍高速だが、Python 実装の絶対時間が既に `6〜8 µs` と極めて小さく、LLM 推論・ネットワーク I/O 待ちに対して無視できる水準。PyO3 境界のオブジェクト変換・ビルド配布コストに見合わないため、現段階は Python 維持が合理的。
2. **`AudioPreprocessor`: 最有力 Rust 化候補（FFT / リサンプリング導入時に PyO3 採用）**
   - 16kHz/20ms フレームのサンプルループで **~117 倍**（`42.4 µs → 0.361 µs`）の高速化を実測確認。現在は時間領域のみで Python でも余裕があるが、`rustfft` / `rubato` による周波数解析や多並列音声セッションへ拡張する段階で PyO3 + Maturin 経由の Rust 化を採用する明確な根拠が得られた。
