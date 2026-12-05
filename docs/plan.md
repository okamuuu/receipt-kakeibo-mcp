# 実装の計画

AgentCore Gateway を試すための練習用のプロジェクト。段階に分け、各段階はさらに小さく分けて、動かして確かめてからコミットする。

| 段階 | 内容 | 状況 |
|---|---|---|
| 1 | ひな形（uv、ruff、pytest、mypy、CI） | 済 |
| 2 | モデル・上限・集計・service | 済 |
| 3 | DynamoDB のリポジトリ | 済 |
| 4 | MCP サーバーと AWS の環境（CDK で DynamoDB → AgentCore Gateway、Lambda、Cognito の順に作る） | 済（2026-11-23 で一区切り） |

## 次回の進め方（2026-11-23 にメモ）

今回は迷走したが、次の順番で開発すれば、もっとも効率的だった。次回はこの順番で進める。

**手順**
| # | 作るもの | ポイント |
|---|---|---|
| 1 | **MCP の入口を作る**。`HelloAgentCoreGateway` スタック（Gateway + Cognito + Lambda）で、ログインして `hello` が返る | 入口はツールの中身と関係なく作れる。Gateway の認証の種類はあとから変えられないので、最初に Cognito を付けて固める。土台は `infra/lib/hello-gateway-stack.ts`。インターセプターもここで足し、`hello, <sub>` が返るところまで確かめる（[learning/agentcore-gateway-identity.md](learning/agentcore-gateway-identity.md)） |
| 2 | **ツールの処理を、CLI（ローカルの MCP サーバー）と moto で作る** | AWS の待ち時間なしで回せる。Lambda のハンドラーの形もここで作り、Gateway と同じ形の `event` と `context` を渡すテストで確かめておく（`tests/unit/test_lambda_handler.py` の形） |
| 3 | **CLI と DynamoDB をつなぐ** | デプロイするのはテーブルだけ。ローカルの MCP サーバーから、本物の DynamoDB に読み書きする |
| 4 | **最後に Lambda をつなぐ** | 中身は 2 と 3 で確かめ終わっているので、つなぐだけ。AWS でしか確かめられないこと（下の表）だけを見る |

**進め方の決まり**
- 1 段ごとに、確かめたことを `docs/learning/` に記録する
- AWS で試したら destroy して区切る（リソースは `cdk destroy` で全部消えるようにしておく）

**moto で確かめられること、AWS でしか確かめられないこと**
| moto で確かめられる（手元） | AWS でしか確かめられない |
|---|---|
| ツールの処理（service、モデルの検証） | Gateway が、その形の `event` と `context` で Lambda を呼ぶか |
| DynamoDB の読み書き、利用者ごとにデータが分かれること | Gateway に登録したスキーマで、Claude が正しく引数を渡せるか |
| Gateway と同じ形の入力でのハンドラーの動き | Lambda に、テーブルを読み書きする権限が付いているか |
| インターセプターが `sub` をヘッダーに入れること | `src/` を上げただけで、Lambda の上で import が通るか |
| | Cognito、インターセプター、ヘッダーの許可が、つながって動くか |

**やらないと決めたこと**
- Lambda でメールアドレスなどの利用者の情報を使うこと。データを分けるのは `sub` で足りる。アクセストークンには `email` が入っていないはずなので、使うなら Cognito への問い合わせが要る

## 環境の分け方

| 用途 | 使うもの |
|---|---|
| 単体テスト | moto（AWS をメモリ上でまねる） |
| 動かして試す | 本物の AWS の `ReceiptKakeibo` スタック1つ |

- dev と prod には分けない（2026-11-22 に決めた）。練習用なので、スタックが2つになる手間に見合わないため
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
| 4-8 | 家計簿のツールを Lambda ターゲットとして AgentCore Gateway の後ろに置き、Cognito でログインし、`sub` を `Caller` にする | 済 |

HelloGateway の試しの結果を受けて、もとの 4-8〜4-11（HTTP の MCP サーバーを Lambda に載せる → Gateway と Cognito → `sub` → Google）を 4-8 にまとめた。詳しくは「家計簿のスタックの構成」。

**全体の形**

```
Claude ──MCP──▶ AgentCore Gateway ──▶ Lambda（lambda_handler.py）──▶ DynamoDB
                  ↑        │
       Cognito でログイン └─ インターセプター（interceptor.py）がトークンの sub をヘッダーに入れる
```

**決めたこと（2026-11-22）**
- 認証の入口に AgentCore Gateway を使う。料金が安いため（1,000 回の呼び出しで 0.005 USD、Gateway 経由の Identity は無料。公式の料金ページで確かめた）
- Lambda を先に作る。Gateway は後ろの MCP サーバーを URL で呼ぶので、PC の中の stdio のサーバーには届かないため
- Google ログインは最後にする。それまではメールとパスワードのテスト用ユーザーで試し、Google 側と Gateway 側の問題を分けて確かめられるようにする


## Bedrock は使わない（2026-11-23 に決めた）

この題材では、自分の AWS で Bedrock を使わない。

- 画像の読み取りやカテゴリの判断は、MCP のクライアントである Claude がする。MCP サーバーの側に AI がいなくても、機能はそろう
- 検討した使い方と、見送った理由
  - 登録のときに Bedrock がカテゴリを付ける: 基準がぶれない利点はあるが、Claude でもできることをサーバーに移すだけになりやすい
  - 埋め込みで意味の検索をする（RAG の検索の部分）: レシートの品目名は短く略されていて、埋め込みが効きにくい。個人のレシートは年に数百件で、Claude が一覧を読んで判断できてしまう
  - 画像を S3 に置いて Bedrock で読み取る: Claude を通さない入口（メールやアプリからの投稿）を作るときだけ意味がある
- 見直すとき: Claude を通さずに、自分の AWS の中で AI に仕事をさせる入口を作るとき（メールで受け取ったレシートを自動で登録する、など）

## レシートの画像から登録する（2026-12-05 に決めた）

Textract でレシートの画像を読み取り、DynamoDB に保存する。ブランチ `receipt-image-upload` で作業する。

```
1. Claude ──MCP──▶ get_upload_url              → S3 の署名付きの POST の URL を返す
2. Claude Code ──curl で POST──▶ S3            （画像のバイト列は Claude を通らない）
3. Claude ──MCP──▶ read_receipt_image(key)     → Lambda が Textract を呼び、
                                                  extract_receipt と check_amounts の結果を返す
4. 利用者が確かめて直す → Claude ──MCP──▶ create_receipt（今のまま。DynamoDB に保存）
```

**決めたこと**
- 画像は MCP のツールの引数で送らない。ツールの引数は JSON なので base64 にするしかなく、Claude が書けない長さになる（1 MB の画像で約 130 万文字）
- 画像は S3 に、署名付きの POST で送る。S3 への認証は署名付き URL そのもの。URL をもらえるのは、Gateway で Cognito の確認を通った人だけ
- 署名付きの PUT ではなく POST にする。POST は大きさの上限（`content-length-range`）を署名に入れられるため
- URL の条件: キーは Lambda が `<sub>/<uuid>.jpg` に決める、Content-Type は画像だけ、大きさに上限を付ける、期限は 5 分
- バケットは `blockPublicAccess: BLOCK_ALL`、`enforceSSL: true`
- `read_receipt_image` は、キーが呼んだ人の `sub/` から始まるかを確かめる。ほかの人の画像を読ませないため
- `read_receipt_image` は保存しない。名前の読み違いはロジックでは直せず、登録の前に利用者が確かめるため（[learning/textract-line-items.md](learning/textract-line-items.md)）。保存は今の `create_receipt` でする
- S3 の画像は消す前提にする。バケットには数日で消すライフサイクルを付ける
  - なので、画像を見るツールは作らない。登録したあとに本人が見られるのは、DynamoDB のデータ（`get_receipt`、`list_receipts`）だけ
  - レシートの項目に画像のキーは足さない。`models.py`、`dynamodb.py`、`create_receipt` は変えない
- 画像を Claude Code から curl で送るので、claude.ai のカスタムコネクタからは使えない

**わかっていること**
- Gateway の Lambda ターゲットは戻り値を JSON の文字列で返すので、MCP の `ImageContent` で画像を返せない

## AgentCore Gateway の試し（HelloGateway スタック）

家計簿のツールを載せる前に、hello world を返すだけの小さな構成で AgentCore Gateway を試す。`ReceiptKakeibo` とは別のスタックにして、終わったら `npx cdk destroy HelloGateway` で丸ごと消す。

```
Claude ──MCP──▶ AgentCore Gateway ──▶ Lambda（src/receipt_kakeibo/hello.py。hello world を返すだけ）
```

| # | やること | 状況 |
|---|---|---|
| 1 | 認証なしで、Claude Code から `hello` を呼んで hello world が返るか確かめる | 済（2026-11-22） |
| 2 | Cognito のユーザープールを作り、Gateway の入口に設定する（メールとパスワードでログイン） | 済（2026-11-22） |
| 3 | Google の OAuth クライアントを作り、Cognito に Google ログインを足す | 済（2026-11-22） |
| 4 | Claude Code から Google でログインして、`hello` が返るか確かめる | 済（2026-11-23） |
| 5 | Google ログインをやめ、メールとパスワードだけに戻す | 済（2026-11-23） |

5 は、外に頼るもの（Google Cloud、Secrets Manager）を減らすため。2〜4 の順番は AWS の AI の案（Cognito → Google → Gateway の設定 → Claude から確かめる）をもとにした。Lambda は変えなくていい。

**1 で確かめたこと**
- CDK は `aws-cdk-lib/aws-bedrockagentcore` の正式版の部品で書ける（`Gateway`、`addLambdaTarget`、`ToolSchema.fromInline`）。入口の認証なしは `GatewayAuthorizer.withNoAuth()`
- Gateway の URL は `https://<gateway id>.gateway.bedrock-agentcore.ap-northeast-1.amazonaws.com/mcp`。ブラウザで開くと Method Not Allowed になる（MCP は POST で送るため。GET は断られる）
- `instructions` は Gateway の MCP の設定（`GatewayProtocol.mcp({ instructions })`）で渡せて、`initialize` の返事に入って Claude に届く
- ツール名の頭にターゲット名が付く（`hello___hello` = ターゲット名 + `___` + ツール名）
- Lambda の戻り値は、JSON の文字列としてテキストで返る（`structuredContent` にはならない）
- Lambda が受け取るもの（CloudWatch Logs で見た）
  - `event`: ツールの引数そのまま（JSON-RPC の包みは Gateway が外す）
  - `context.client_context.custom["bedrockAgentCoreToolName"]`: ツール名（`hello___hello`）
  - ほかに Gateway の ID、ターゲットの ID、MCP のメッセージ ID、リクエスト ID
  - 誰が呼んだかの情報は入らない
- Lambda のロググループは、CDK の既定だと `cdk destroy` で残る。自分で作って `removalPolicy: DESTROY` にした
- Python のコードは Lambda 用でも `src/receipt_kakeibo/` に置く。CDK からは `src/` を渡し、ハンドラーは `receipt_kakeibo.hello.handler` と書く

**2 で確かめたこと**
- Cognito はユーザープール（Lite）、ドメイン（ログイン画面と OAuth の窓口）、アプリクライアントの3つを作る。新しいユーザープールは指定しないと Essentials になるので、`featurePlan: LITE` を明示した
- アプリクライアントはシークレットなし、認可コード + PKCE、コールバックは `http://localhost:8080/callback`
- Gateway の入口は `GatewayAuthorizer.usingCognito({ userPool, allowedClients: [client] })`
- 既存の Gateway は認証の種類を変えられない（`Authorizer type cannot be updated`）。CDK の ID を変えて作り直した（URL も変わる）
- トークンなしで呼ぶと 401 になり、`www-authenticate` で `/.well-known/oauth-protected-resource` を知らせる。そこには Cognito が認可サーバーとして書いてある
- テスト用のユーザーは `EMAIL=<メールアドレス> scripts/create-test-user.sh` で作る（パスワードは画面に出さずに聞く）
- Claude Code への登録は `claude mcp add-json` で、`oauth` に `clientId`、`callbackPort: 8080`、`authServerMetadataUrl`（Cognito の `openid-configuration`）、`scopes: "openid email"` を渡した。`/mcp` でブラウザが開き、ログインして `hello` が返った

**3 で確かめたこと**
- Google Cloud の OAuth 同意画面は外部・テスト中にし、テストユーザーに自分のアカウントを足した
- OAuth クライアントはウェブ アプリケーション。リダイレクト URI は Cognito のドメインの `/oauth2/idpresponse`（Google はログインの結果を Cognito に返す）。別の Cognito を作ったら、同じクライアントに URI を1行足せばいい
- クライアント ID は秘密ではないので CDK のコードに書く（`GOOGLE_OAUTH_CLIENT_ID`）
- クライアントシークレットは Secrets Manager に、コンソールで手で作った（キー/値で `client_id` と `client_secret`）。スタックの外なので `cdk destroy` では消えず、Google ログインをやめた後に手で消した
- CDK は `UserPoolIdentityProviderGoogle` で Google を足し、アプリクライアントの `supportedIdentityProviders` に `GOOGLE` を足した（メールとパスワードも残している）
- つまずいたこと
  - `Secret.fromSecretNameV2()` は末尾の6文字のない ARN で参照するので、CloudFormation がシークレットを見つけられなかった。`SecretValue.secretsManager(<名前>)` で名前で参照する
  - キー/値で保存したシークレットは、中身が1本の JSON の文字列になる。キーを指定しないと JSON 全体が Google に送られて `invalid_client` になる。`jsonField: 'client_secret'` でキーを指定する
  - シークレットの値はデプロイのときに一度だけ読まれる。値を直しただけでは Cognito に反映されない（テンプレートが変わるデプロイが要る）
  - スタックを削除するときも、CloudFormation は動的参照を読みにいく。シークレットを先に消したら `cdk destroy` が失敗した。シークレットは、参照するスタックを全部消してから消す
- 確かめ方: シークレットウィンドウで `<Cognito のドメイン>/oauth2/authorize?...&identity_provider=Google` を開くと、Cognito の画面を飛ばして Google のログイン画面に行く。最後に `http://localhost:8080/callback?code=...` になれば成功。Cognito に `Google_<数字>` のユーザー（状態 `EXTERNAL_PROVIDER`）ができる

**4 で気をつけること**
- ふだんのブラウザに、メールとパスワードでログインした Cognito のセッションが残っていて、Claude Code からログインすると Google の画面を飛ばしてしまう。ブラウザの Cognito のログイン状態を消すか、メールとパスワードのユーザーを消してから試す

**わかったことから見えた家計簿のスタックの形**
- 家計簿のツールも Lambda ターゲットにする（MCP の仕組みは Gateway に任せる）。ハンドラーはツール名の `___` の後ろを見て service を呼び、`event` を引数として渡す
- ローカルで Claude Code から試すときは、今の `server.py`（stdio）を Gateway の代わりに使う

## 家計簿のスタックの構成（4-8。2026-11-23 に実装）

ログインした人を Lambda に届ける仕組みは、[learning/agentcore-gateway-identity.md](learning/agentcore-gateway-identity.md) に詳しく書いた。

**Python（`src/receipt_kakeibo/`）**
| ファイル | 役割 |
|---|---|
| `tools.py` | 7 つのツールの処理。JSON の引数を受け取り、service を呼び、JSON にして返す。ローカルと Lambda で共通 |
| `instructions.txt` | Claude への指示。ローカルの MCP サーバーと Gateway（CDK が読む）で共通 |
| `lambda_handler.py` | Lambda ターゲット。ツール名は `context` の `bedrockAgentCoreToolName` の `___` の後ろ、利用者は `x-user-sub` ヘッダー。利用者がわからないときは断る |
| `interceptor.py` | Gateway の REQUEST インターセプター。トークンの `sub` を `x-user-sub` ヘッダーに入れる。クライアントが送った同じ名前のヘッダーは上書きする |
| `server.py` | ローカルの MCP サーバー（stdio）。`tools.py` を呼ぶだけ。利用者は `me` に固定 |

- Lambda は標準ライブラリと boto3 だけを使う（`server.py` は import しない）。なので依存ライブラリをまとめる必要がなく、`src/` をそのまま Lambda に上げる
- インターセプターはトークンの署名を確かめない。Gateway が同じトークンを Cognito で確かめてからターゲットを呼ぶので、偽のトークンはターゲットまで届かない
- ツールの業務上のエラーは `{"error": "..."}` で返す（Lambda ターゲットのエラーの返し方は、ドキュメントに書かれていなかった）

**CDK（`infra/lib/infra-stack.ts`、`infra/lib/kakeibo-tools.ts`）**
- `ReceiptKakeibo` スタックに、ツールの Lambda、インターセプターの Lambda、Cognito（Lite、メールとパスワード）、Gateway を足した
- ツールのスキーマは `kakeibo-tools.ts` に手で書いた。Gateway のスキーマには日付の形式がないので、説明文に書いた。ツール名は `kakeibo___<tool>` になる
- `x-user-sub` をターゲットに通す設定（`MetadataConfiguration.AllowedRequestHeaders`）は、L2 の部品にないので L1（`CfnGatewayTarget`）で書いた
- コールバックは `http://localhost:8080/callback`（Claude Code）と `https://claude.ai/api/mcp/auth_callback`（claude.ai のカスタムコネクタ）
- Cognito のドメインは `receipt-kakeibo-4m8t2w`

**デプロイと確認の手順**
1. `infra/` で `npx cdk deploy ReceiptKakeibo`
2. `EMAIL=<メールアドレス> STACK=ReceiptKakeibo scripts/create-test-user.sh` でユーザーを作る
3. 出力の `GatewayUrl`、`ClientId`、`UserPoolId` で、Claude Code に登録する（HelloGateway と同じ `claude mcp add-json`）
4. `/mcp` でログインし、`get_usage` と `create_receipt` を呼ぶ
5. CloudWatch Logs で、インターセプターとツールの Lambda が動いたか、`x-user-sub` が届いたかを見る

**デプロイして確かめたこと（2026-11-23）**
- Claude Code から Gateway 経由で、`get_usage`、`create_receipt`（品目と時刻つき）、重複の警告、`delete_receipt`、`list_receipts` が動いた
- usage テーブルの利用者は `USER#<Cognito の sub>` になっていた。インターセプター → `x-user-sub` → Lambda の経路で、ログインした人が届いている
- 業務上のエラーは `{"error": "tax must not exceed total"}` のように、ツールの結果として Claude に届く
- インターセプターは、ツールの呼び出し（7 回）より多く呼ばれていた（14 回）。ツール以外の呼び出しでも動くが、ボディをそのまま返すので問題は出ていない
- Claude Code の MCP の登録で、同じ名前が `local` と `user` の両方にあると `local` が優先される。また、一度「このプロジェクトでは無効」にした名前は、登録し直しても無効のまま残り、`/mcp` の一覧に出てこない。名前を変えて登録し直した（`kakeibo-aws`）

**まだ確かめていないこと**
- claude.ai のカスタムコネクタからつなげるか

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
