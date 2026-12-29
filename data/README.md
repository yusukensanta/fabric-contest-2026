# データの配置

データ本体はこのリポジトリに含めない。公式配布 ZIP を取得し、`data/contoso-coffee-dummy-data/` に展開する。

- 配布元: Zenn 記事投稿コンテスト「Microsoft Fabric 2026」公式ページ
  https://zenn.dev/contests/microsoft-fabric-2026
- ZIP 直リンク: https://static.zenn.studio/permanent/contest/microsoft-fabric-2026/contoso-coffee-dummy-data.zip
- ライセンス: データ・ドキュメントは CC BY 4.0（出典：Zenn × Microsoft Fabric 記事投稿コンテスト ダミーデータ v1.0.0、日本マイクロソフト株式会社）、コードは MIT
- 展開後 約380 MB / 376 ファイル

ローカル検証:

```bash
python src/local_trial.py --data data/contoso-coffee-dummy-data/data
```
