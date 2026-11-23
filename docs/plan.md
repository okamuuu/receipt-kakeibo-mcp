# 実装の計画

最小構成を段階1〜6に分けて進める。各段階はさらに小さく分け、動かして確かめてからコミットする。

| 段階 | 内容 | 状況 |
|---|---|---|
| 1 | ひな形（uv、ruff、pytest、mypy、CI） | 済 |
| 2 | モデル・上限・集計・service | 済 |
| 3 | DynamoDB のリポジトリ | 済 |
| 4 | MCP サーバーと AWS の環境（CDK で DynamoDB → Cognito → Lambda の順に作る） | 進行中 |
| 5 | 本番の準備と監視（開発中だけの設定を戻す。中身は要見直し） | |
| 6 | Claude のコネクタにつなぐ | |

## 環境の分け方

| 用途 | 使うもの |
|---|---|
| 単体テスト | moto（AWS をメモリ上でまねる） |
| 開発・本番 | 本物の AWS の `ReceiptKakeibo` スタック1つ |

- dev と prod には分けない（2026-11-22 に決めた）。個人で使う家計簿で、スタックが2つになる手間に見合わないため。必要になったら dev を足す
- LocalStack や DynamoDB Local は使わない。オンデマンドの DynamoDB なら個人の利用量でほぼ料金がかからず、まね物と本物の違いに悩まされないため
- 最初に AWS Budgets で予算のアラートを設定する。Cognito などの料金の条件は、作る前に公式の料金ページで確かめる

## 段階4の分け方

| # | やること | 状況 |
|---|---|---|
| 4-1 | MCP のライブラリを入れ、`create_receipt` だけのサーバーを作る（認証なし、保存先はメモリ） | 済 |
| 4-2 | REPL からツールを呼び、`input_schema` と引数の確認を見る | 済 |
| 4-3 | ローカルで MCP サーバーを起動し、Claude Code につないで試す | 済 |
| 4-4 | `create_receipt` で `items` を受け取れるようにする | 済 |
| 4-5 | 残りのツールを1つずつ足し、`instructions` を書く | 済 |
| 4-6 | レシートに購入時刻を足して保存する | 済 |
| 4-7 | CDK で DynamoDB のスタックを作り、ローカルの MCP サーバーからつなぐ | 済 |
| 4-8 | Cognito（Google ログイン）をスタックに足し、その結果から `Caller` を作る | 次 |
| 4-9 | Lambda をスタックに足し、MCP サーバーを AWS の上で動かす | |

## 4-7 の記録

MCP サーバーの保存先をメモリから DynamoDB に替え、再接続してもデータが残るようにする。MCP サーバーはローカルで動かしたまま、AWS に置くのは DB だけ。

| # | やること | 状況 |
|---|---|---|
| 1 | AWS Budgets で予算のアラートを設定する（`monthly-cost`、月 10 USD。実額が 80%・100%、予測が 100% を超えたらメール。AWS CLI で作った） | 済 |
| 2 | CDK のひな形を作り、`dynamodb.py` と同じテーブルをスタックに定義する | 済 |
| 3 | `cdk deploy` でテーブルを作る | 済 |
| 4 | `server.py` の保存先を DynamoDB にする | 済 |
| 5 | Claude Code を再接続し、登録したレシートが再接続のあとも残るか試す | 済 |

**決めたこと**
- CDK は TypeScript で書き、`infra/` に置く（CDK の本来の言語で、例と型の補完が多い。アプリの Python と依存を混ぜない）
- スタック名は `ReceiptKakeibo`。デプロイ後に変えるとリソースが作り直されるので、最初に決めた
- テーブルは receipts（レシートと件数）と usage（月ごとの利用回数）の2つに分ける。1つのテーブルにまとめて得をする読み方をしていないため。件数はレシートと同じトランザクションで書き換えるので receipts に置く
- テーブル名は CDK が自動で付け、`CfnOutput` で出す。MCP サーバーには `.mcp.json` の環境変数（`RECEIPT_KAKEIBO_RECEIPTS_TABLE` / `RECEIPT_KAKEIBO_USAGE_TABLE`）で渡す
- サーバーからメモリ版の保存先は外した。テストは moto の上で動かし、本物の AWS には接続しない。メモリ版の Repository は、service の単体テストと Repository の共通テストで使っている
- テーブルの定義は `dynamodb.py` と CDK の2か所になる。食い違いはテストで見つける（まだない）
- `TableViewer`（テーブルの中身を表示する construct）を試したが外した。URL に認証がなく、中の Lambda が Node.js 18 で、中身は AWS コンソールで見られるため

**開発中だけの設定（本物のデータを入れる前に戻す）**
- テーブルの `removalPolicy: DESTROY`。`cdk destroy` でテーブルもデータも消え、きれいに片付くようにするため。`RETAIN` に戻す
- `server.py` の `DEV_LIMITS`（月の呼び出し上限 30 回）。上限に届いたときの動きを確かめるため。外して既定の 300 回に戻す

## 4-6 の記録

レシートに印字された購入時刻（`purchased_at_time: time | None`、印字されていなければ None）を、モデル、DynamoDB の項目、ツールの引数と返す値、`instructions` に足した。

- 時刻は分までにする（秒は持たない。レシートの多くは分までしか印字されないため）
- 並べ方は変えない。同じ日の中は今のまま `receipt_id` の順で、時系列にはならない。時系列に並べる必要が出てから考える（そのときは BE で並べる。一覧はページに分けて返すので、全体の順番を決められるのは DB だけだから）
- Claude Code を再接続して試すのは後回しにした
- 要件定義書への反映（FR-06 の項目、FR-08 の並び順）が残っている

## 4-5 の記録

`service.py` にある残りの操作を、ツールとして1つずつ足す。1つ足すごとに、テストを書き、Claude Code を再接続して試し、コミットする。

| 順 | ツール | 要件 | 呼ぶもの | 状況 |
|---|---|---|---|---|
| 1 | `get_receipt` | FR-09 | `service.get` | 済 |
| 2 | `list_receipts` | FR-08 | `service.search` | 済 |
| 3 | `update_receipt` | FR-07 | `service.update` | 済 |
| 4 | `delete_receipt` | FR-11 | `service.delete` | 済 |
| 5 | `summarize_spending` | FR-10 | `service.summarize` | 済 |
| 6 | `get_usage` | FR-12 | `service.usage` | 済 |

- ツールの名前は要件定義書の「MCPツールとの対応」の表に合わせた
- どのツールも `with tool_errors():` で囲み、業務上のエラーのメッセージを Claude に届ける
- 最後に、サーバー全体の使い方を `instructions` に書く（済。全ツールの名前が入っていることをテストで確かめる）

保存先はメモリのまま。認証もまだ入れない。
