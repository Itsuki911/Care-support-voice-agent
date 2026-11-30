# Insights Engine (`insights-engine/`)

Voice Agent Lab の **Conversation Insights** バックエンドサービスです。
`evaluation-web/INSIGHTS_MVP_SPEC.md` に基づき、以下の構成で実装されています。

- **Topics解析の主体**: Langfuse Cloud Hobby Topics（4観点: Intent / Sentiment / Outcome / Issues）
- **データ取得**: Langfuse 公開 Topics REST API (`/api/public/unstable/topic-*`) を専用アダプターで隔離
- **散布図座標**: 実測により公開APIに native 座標が存在しないことを確認済み（2026-11-30）。匿名化済み facet 要約を Embedding（既定: ローカル Ollama `embeddinggemma-2:270m`）+ `umap-learn` で条件付き2D投影し、Parquet キャッシュを保存します。
- **集計・永続化**: Polars + PostgreSQL（`insights_runs`, `insights_results`, `insights_reports`, `insights_config_snapshots`）+ Bronze/Silver Parquet
- **Insights Agent**: LangGraph + 5種の読み取り専用 Analytics Tool + OpenRouter (`anthropic/claude-haiku-5.5` 等) + プログラム側での根拠ID・件数照合
- **個人情報保護**: Presidio + 日本語向け認識ルール（電話番号・メール・郵便番号・住所・マイナンバー・介護保険被保険者番号・氏名敬称・APIキー/トークン）

## 座標取得の実測記録（2026-11-30）

`https://jp.cloud.langfuse.com/generated/api/openapi.yml` および実エンドポイントを検証した結果:
- `GET /api/public/unstable/topic-facets` (`200 OK`)
- `GET /api/public/unstable/topic-rules` (`200 OK`)
- `GET /api/public/unstable/topics` (`200 OK`)
- `GET /api/public/unstable/topic-summaries` (`200 OK`)
- `GET /api/public/unstable/topic-assignments` (`200 OK`)
- いずれのスキーマにも散布図用の `x`/`y` 座標および `embedding` フィールドは含まれていません。
- したがって `INSIGHTS_COORDINATE_SOURCE=auto` では native 座標を自動確認した後、取得不可の場合のみ匿名化済み要約の Embedding + UMAP 投影 (`local_umap`) を実行します。サンプル不足（4件未満）や Embedding 未接続時は `unavailable` となり、Treemap のみを表示します。

## Langfuse Cloud UI での Topics 有効化手順

1. [Langfuse Cloud (JP)](https://jp.cloud.langfuse.com) の対象プロジェクト (`My Project`) を開く。
2. **Topics** 画面で LLM Connection（Summary / Embedding / Grouping 用モデル）を設定する。
3. **Topic Rule** を作成し、対象 Trace フィルタ（Insights 自身の Trace を除外）とサンプリング率を設定する（Hobby 枠: 月 50,000 units、4 観点で 1 Trace あたり 4 units のため、初期は 100 Trace 規模から開始）。
4. 4 観点（**Intent / Sentiment / Outcome / Issues**）を有効化し、Cloud 側で初回マップ生成が完了したら `/insights` 画面から「分析を実行」を押して同期する。

## 起動方法

```bash
uv --directory insights-engine run uvicorn insights_engine.main:app --host 127.0.0.1 --port 8010
```

## テスト実行

```bash
uv --directory insights-engine run pytest -q
```
