# receipt-kakeibo-mcp

レシートの内容を記録・集計するリモートMCPサーバーです。Claude などのMCPクライアントがレシート画像を読み取り、このサーバーのツールで登録・検索・集計します。

> 開発中です。利用方法、収集する情報、データの削除方法は公開時に追記します。

## 開発

必要なもの：[uv](https://docs.astral.sh/uv/)、Node.js 22 以上（インフラ用）

```sh
make install   # 依存をインストール
make check     # Lint とテスト
make help      # コマンドの一覧
```
