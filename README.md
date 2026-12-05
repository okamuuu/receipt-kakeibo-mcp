# receipt-kakeibo-mcp

レシートを記録・集計する MCP サーバーです。Claude（Claude Code、claude.ai）がレシートの画像を読み取り、このサーバーのツールで登録・検索・集計します。

AWS の上では、**Amazon Bedrock AgentCore Gateway** を MCP の入口にし、ツールの処理を Lambda で、データを DynamoDB で持ちます。ログインは Cognito（メールアドレスとパスワード）です。インフラはすべて AWS CDK（TypeScript）で書いています。

> AgentCore Gateway を試すための練習用のプロジェクトです。一区切りついたところで、作り方と知見を残しています。経緯と判断の記録は [docs/plan.md](docs/plan.md) にあります。

## 構成

```
Claude（Claude Code / claude.ai）
    │ MCP（Streamable HTTP）+ Cognito のトークン
    ▼
AgentCore Gateway ── Cognito（ログイン。トークンを確かめる）
    │ ① REQUEST インターセプター（Lambda）: トークンの sub を x-user-sub ヘッダーに入れる
    │ ② Lambda ターゲット: ツールの引数（JSON）と、ツール名・x-user-sub（context）を渡す
    ▼
ツールの Lambda ──▶ DynamoDB（receipts、usage）
```

- MCP のやりとり（`initialize`、`tools/list`、`tools/call`）は Gateway が受け持ちます。Lambda は「ツールの引数を受け取って JSON を返す関数」です。
- ログインした人の `sub` は、Gateway から自動では Lambda に届きません。インターセプターでヘッダーに入れ、ターゲットで許可したヘッダーとして Lambda に届けています。
- 自分の AWS で AI（Bedrock）は使いません。読み取りや判断は Claude がします（理由は [docs/plan.md](docs/plan.md) の「Bedrock は使わない」）。

## ツール

| ツール | 内容 |
|---|---|
| `create_receipt` | レシートを1件登録する。品目の合計が合わないときや、同じ店・同じ日・同じ合計のレシートがあるときは、登録したうえで警告を返す |
| `get_receipt` | レシートを1件、品目つきで返す |
| `update_receipt` | レシートを修正する（渡した項目だけ変わる） |
| `delete_receipt` | レシートを削除する |
| `list_receipts` | 購入日と店名で検索する（ページ分け） |
| `summarize_spending` | 期間の支出を月ごとに集計する |
| `get_usage` | 今月の呼び出し回数と、保存しているレシートの数を、上限とあわせて返す |

Gateway を通すと、ツール名の頭にターゲット名が付きます（`kakeibo___create_receipt`）。呼び出しは利用者ごとに月の上限があり（30 回）、失敗した呼び出しも数えます。

## ディレクトリ

```
src/receipt_kakeibo/
  tools.py            7 つのツールの処理（ローカルと Lambda で共通。標準ライブラリと boto3 だけを使う）
  instructions.txt    Claude への指示（ローカルの MCP サーバーと Gateway で共通）
  lambda_handler.py   Gateway の Lambda ターゲット
  interceptor.py      Gateway の REQUEST インターセプター
  server.py           ローカルの MCP サーバー（stdio）。利用者は "me" に固定
  service.py          業務の処理（登録、検索、集計、上限）
  models.py           レシートのモデルと入力の検証
  dynamodb.py         DynamoDB のリポジトリ
  repository.py       リポジトリの形と、メモリ版の実装（テスト用）
  hello.py            Gateway を試すための hello world の Lambda
tests/                pytest（AWS は moto でまねる）
infra/                AWS CDK（TypeScript）
  lib/infra-stack.ts        ReceiptKakeibo スタック（DynamoDB、Lambda、Cognito、Gateway）
  lib/kakeibo-tools.ts      Gateway に登録するツールのスキーマ
  lib/hello-gateway-stack.ts HelloGateway スタック（試し用）
scripts/create-test-user.sh Cognito にユーザーを作る
scripts/update-mcp-config.sh デプロイしたスタックに合わせて MCP の設定を書き換える
docs/plan.md          計画、判断、つまずいたことの記録
docs/learning/        学んだことの詳しい記録（MCP と Claude Code、Gateway で利用者を届ける仕組み）
```

## 開発

必要なもの: [uv](https://docs.astral.sh/uv/)、Node.js 22 以上（CDK 用）、AWS CLI、jq（`make deploy` で MCP の設定を書き換えるため）

```sh
make install   # 依存をインストール
make check     # Lint、型、テスト（CI と同じ）
make help      # コマンドの一覧
```

### ローカルで Claude Code から試す

`.mcp.json` の `receipt-kakeibo` が、ローカルの MCP サーバー（stdio）を起動します。`.mcp.json.example` を `.mcp.json` にコピーして使います。保存先は AWS の DynamoDB なので、先に `ReceiptKakeibo` スタックをデプロイし、出力のテーブル名を `.mcp.json` の環境変数に書いてください。AWS の認証には、ふだんの AWS CLI のプロファイルを使います。

## デプロイ

リポジトリの直下で実行します。リージョンは `ap-northeast-1`（東京）に固定しています。AWS の認証が切れていると、`aws sso login` を促して止まります。

```sh
make deploy                       # ReceiptKakeibo スタック
make deploy STACK=HelloGateway    # 試し用のスタック
```

`ReceiptKakeibo` をデプロイすると、作り直すたびに変わる値に合わせて、Claude Code の MCP の設定も書き換えます（`scripts/update-mcp-config.sh`）。

| 設定 | 書き換える内容 |
|---|---|
| `.mcp.json` の `receipt-kakeibo`（ローカルの MCP サーバー） | テーブル名とバケット名。`.mcp.json` がなければ `.mcp.json.example` からコピーする |
| ユーザーの設定の `kakeibo-aws`（Gateway） | 消してから、新しい `GatewayUrl`、`ClientId`、`UserPoolId` で登録し直す |

デプロイが終わると、次に実行するユーザー作成のコマンドが表示されます。

```sh
# パスワードは画面に出さずに聞かれる。もう一度実行すると、パスワードだけ設定し直す
EMAIL=<メールアドレス> STACK=ReceiptKakeibo scripts/create-test-user.sh
```

Claude Code を起動し直し、`/mcp` を開いて `kakeibo-aws` を選ぶと、ブラウザで Cognito のログイン画面が開きます。

後片付けは `make destroy` です（確認が出ます）。スタックが消えたら、使えなくなった Claude Code の MCP の登録（`kakeibo-aws`）も消します。テーブル、ユーザープール、ロググループは `cdk destroy` で消えるようにしています（データも消えます）。

## 主な判断

| 判断 | 理由 |
|---|---|
| MCP の入口に AgentCore Gateway を使う | MCP のやりとりと、トークンの検証を任せられる。料金は 1,000 回の呼び出しで 0.005 USD |
| Gateway の後ろは Lambda ターゲット | HTTP の MCP サーバーを自分で動かす仕組み（関数 URL など）が要らない |
| Lambda は標準ライブラリと boto3 だけ | 依存をまとめる仕組みが要らず、`src/` をそのまま Lambda に上げられる |
| ログインはメールアドレスとパスワード | サインアップを閉じ、ユーザーは `scripts/create-test-user.sh` で作る。Google ログインも試したが、外に頼るもの（Google Cloud、Secrets Manager）を減らすためにやめた |
| 利用者がわからない呼び出しは断る | 誰のデータを読み書きするかわからないまま進めないため |
| Cognito は Lite プラン | 新しいユーザープールは指定しないと Essentials になるので、明示している |

## 知見（つまずいたこと）

- **Gateway の認証の種類は、作ったあとに変えられない**（`Authorizer type cannot be updated`）。CDK の ID を変えて作り直した
- **Gateway から Lambda には、誰が呼んだかが届かない**。`context` に入るのはツール名や Gateway の ID だけ。REQUEST インターセプターでヘッダーを足し、ターゲットの `MetadataConfiguration.AllowedRequestHeaders` で許可する（CDK の L2 にないので L1 で書く）。詳しくは [docs/learning/agentcore-gateway-identity.md](docs/learning/agentcore-gateway-identity.md)
- **ツール名は `<ターゲット名>___<ツール名>` で届く**。Lambda は `___` の後ろを見て振り分ける
- **Lambda の戻り値は、JSON の文字列としてテキストで Claude に届く**
- **ブラウザで Gateway の URL を開くと Method Not Allowed**。MCP は POST で送るため
- **Claude Code から Cognito につなぐ**には、`oauth` に `clientId`、`callbackPort`、`authServerMetadataUrl`（Cognito の `openid-configuration`）、`scopes` を渡す。Lite プランでは動的クライアント登録が使えないため
- **Lambda のロググループは、CDK の既定だと `cdk destroy` で残る**。自分で作って `removalPolicy: DESTROY` にする
- **Secrets Manager の動的参照**（Google ログインを試したとき）
  - `Secret.fromSecretNameV2()` は末尾の 6 文字のない ARN で参照するので、CloudFormation が見つけられない。`SecretValue.secretsManager(<名前>)` を使う
  - キー/値で保存したシークレットは 1 本の JSON の文字列なので、`jsonField` でキーを指定する
  - 値はデプロイのときに読まれるので、値を直しただけでは反映されない
  - スタックの削除のときも参照を読みにいく。シークレットは、参照するスタックを全部消してから消す

## まだやっていないこと

- claude.ai のカスタムコネクタからつなぐ（コールバック URL は Cognito に登録済み）
- Gateway のスキーマ（`infra/lib/kakeibo-tools.ts`）と Python のツールの食い違いを見つけるテスト
