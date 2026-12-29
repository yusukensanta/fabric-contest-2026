# fabric-contest-2026

**止まらなかった空調を探す — Microsoft Fabric で「停止イベントの欠落」を検知し、回避できた損失を金額化する**

Zenn 記事投稿コンテスト「Microsoft Fabric 2026」への応募作。
コンテスト公式ページ：https://zenn.dev/contests/microsoft-fabric-2026
架空企業 Contoso Coffee のダミーデータ（施設・エネルギー）を題材に、空調の運転ログから「状態」を復元し、24.5日間止まらなかった空調を検知するまでの記録。

## 見つけたもの

- 空調ログ30,810件から運転区間14,296本を復元したところ、16時間を超える区間は **1本だけ** だった
- 京都四条店（S10）：2026-06-10 07:30 開始 → 07-04 20:15 停止、**588.75時間（約24.5日）の連続運転**。毎朝の「運転開始」は記録され続けるのに、夜の「運転停止」が24日分欠落していた
- 時間外運転は合計240時間で、その全てがこの1件。他15店は0時間
- 深夜ベースロードを差し引いた超過電力は **654 kWh**、30円/kWh の仮置きで **約19,600円**
- 検知ルールは単純で、「前日の停止がないまま翌日の開始が来た」時点で確定できる。2026-06-11 の朝に検知できていれば、約23日分の損失は回避できた

## 構成

![構成図](docs/architecture.svg)

![S10 京都四条店の深夜電力](docs/s10-night-electricity.svg)

- 取り込み：Data Factory パイプライン → OneLake Files（Raw）
- 保管：Lakehouse の Bronze / Silver / Gold（Delta Table）
- 加工：Notebook 2本（整形／状態復元・as-of 結合・検知・金額化）。処理は Polars で行う（データ量に対して Spark は過剰。as-of 結合は Polars の `join_asof` が担う）
- 提供：Direct Lake の Semantic Model → Power BI（単価はパラメータ化し、前提を動かせる形にする）
- 使わないもの（判断として明示）：Real-Time Intelligence（対象は履歴バッチ）、Data Agent（試用版対象外かつ必然性が薄い）

## リポジトリの歩き方

| 場所 | 中身 |
|---|---|
| `terraform/` | ワークスペース・Lakehouse・Notebook・Pipeline の定義（microsoft/fabric プロバイダ 1.16、`terraform validate` 通過済み） |
| `fabric/` | Fabric アイテム定義（Git 統合形式）。Notebook のコードと Pipeline 定義 |
| `src/local_trial.py` | Fabric の外で同じ数字を再現する Polars 版（検証用） |
| `tests/expected_values.md` | 合格ライン（区間数・超過kWh・金額） |
| `data/README.md` | ダミーデータの入手先と配置方法（データ本体は含まない） |
| `docs/` | 構成図・設計ドキュメント（冪等性・拡張性・データモデル）・記事アウトライン・スクリーンショット |

## 再現手順

1. データを取得して `data/contoso-coffee-dummy-data/` に展開する（`data/README.md` 参照）
2. ローカル検証：依存管理は uv（`pyproject.toml` ＋ `uv.lock` が正）。`uv sync` → `uv run python src/local_trial.py --data data/contoso-coffee-dummy-data/data` で `tests/expected_values.md` の数字が出ることを確認

   実行結果（2026-12-29 実測）：

   ```
   運転区間: 14296 本（閉じた区間 14296）
   区間長の中央値: 11.75 h / 99%: 16.0 h
   16時間超の区間: 1 本
     S10 客席 2026-06-10 07:30:00 -> 2026-07-04 20:15:00 = 588.75 h（重複開始 24 件）
   時間外運転の合計: 240 h（内訳: {'S10': 240.0}）
   時間外コマ合計: 1,501 kWh / ベースロード差引の超過: 654 kWh
   金額化（30円/kWh 仮置き）: 約 19,605 円
   ```
3. Fabric へ載せる：`terraform/` で器を用意し、`fabric/` の Notebook を実行する（試用版キャパシティの場合はワークスペースをポータルで作成し、`workspace_id` 変数で渡す）

## 前提

- 金額は推定である。電力単価は30円/kWh の仮置き、超過電力は同店の深夜（2〜4時）中央値をベースロードとして差し引いた保守的な推定
- 電力30分値には欠損が432件ある。補完せず欠損として扱う
- 「開始の重複」はデータの汚れとして捨てない。それが停止欠落の指紋そのものだからである

## ライセンス

- コード：MIT（`LICENSE`）
- データ：Contoso Coffee ダミーデータ v1.0.0（Zenn × Microsoft Fabric 記事投稿コンテスト配布、日本マイクロソフト株式会社）は CC BY 4.0。本リポジトリには含めない
