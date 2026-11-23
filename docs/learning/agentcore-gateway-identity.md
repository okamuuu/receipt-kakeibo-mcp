# AgentCore Gateway で、ログインした人を Lambda に届ける

AgentCore Gateway の Lambda ターゲットで、「誰が呼んだか」をツールの Lambda で使えるようにした記録。

## 困ったこと: Lambda には、誰が呼んだかが届かない

Claude は Cognito でログインし、もらったトークンを付けて Gateway を呼ぶ。トークン（JWT）の中には、ログインした人の ID である `sub` が入っている。

```
Claude ──Authorization: Bearer <トークン>──▶ Gateway ──▶ ツールの Lambda
```

Gateway はトークンが正しいか（Cognito が発行したものか、有効期限、クライアント ID）を確かめるが、**トークンの中身は Lambda に渡さない**。

hello world の Lambda で、受け取ったものを CloudWatch Logs に出して確かめた。

```json
{
  "event": {},
  "client_context_custom": {
    "bedrockAgentCoreToolName": "hello___hello",
    "bedrockAgentCoreGatewayId": "hellogateway5120a2bf-nzkrskivcr",
    "bedrockAgentCoreTargetId": "I09VTKPXXT",
    "bedrockAgentCoreMcpMessageId": "4",
    "bedrockAgentCoreAwsRequestId": "4782236b-…",
    "bedrockAgentCoreMessageVersion": "1.0"
  }
}
```

- `event`: ツールの引数そのもの（JSON-RPC の包みは Gateway が外している）
- `context.client_context.custom`: ツール名、Gateway や ターゲットの ID など
- **ログインした人の情報は、どこにもない**

家計簿では「誰のレシートか」を分けるので、`sub` が要る。

## 仕組み: インターセプターでヘッダーを足し、ターゲットで通す

3 つの部品を組み合わせる。

```
Claude ──トークン──▶ Gateway
                      │ ① トークンを確かめる
                      │ ② REQUEST インターセプター（Lambda）を呼ぶ
                      │      トークンから sub を取り出し、x-user-sub ヘッダーを足して返す
                      │ ③ ターゲットで許可したヘッダーだけを、Lambda の context に入れる
                      ▼
                 ツールの Lambda（context から x-user-sub を読む）
```

### ① REQUEST インターセプター

Gateway がターゲットを呼ぶ **前に** 呼ばれる Lambda。Gateway に 1 つだけ付けられる（レスポンスの後に呼ばれる RESPONSE インターセプターもある）。

CDK では、Gateway を作るときに付ける。`passRequestHeaders: true` にしないと、インターセプターに `Authorization` ヘッダーが渡されない。

```ts
const gateway = new agentcore.Gateway(this, 'Gateway', {
  // ...
  interceptorConfigurations: [
    agentcore.LambdaInterceptor.forRequest(interceptorFunction, { passRequestHeaders: true }),
  ],
});
```

インターセプターが受け取るもの（公式ドキュメントの形）:

```json
{
  "interceptorInputVersion": "1.0",
  "mcp": {
    "gatewayRequest": {
      "path": "/mcp",
      "httpMethod": "POST",
      "headers": { "Authorization": "Bearer <トークン>", "...": "..." },
      "body": { "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": { "...": "..." } }
    }
  }
}
```

インターセプターが返すもの。`body` はそのまま返し、`headers` に足したいヘッダーを入れる。

```json
{
  "interceptorOutputVersion": "1.0",
  "mcp": {
    "transformedGatewayRequest": {
      "body": { "...": "受け取った body をそのまま" },
      "headers": { "x-user-sub": "<トークンの sub>" }
    }
  }
}
```

`src/receipt_kakeibo/interceptor.py` では、トークンの真ん中の部分（ペイロード）を base64 で戻して JSON として読み、`sub` を取り出している。

- **署名は確かめない**: Gateway が同じトークンを Cognito で確かめてからターゲットを呼ぶので、偽のトークンはツールの Lambda まで届かない
- **クライアントが送ったヘッダーは上書きされる**: Claude が `x-user-sub` を送ってきても、インターセプターが足したものが優先される。なので、`x-user-sub` の値はいつもトークンから来る
- **ツール以外の呼び出しでも動く**: 動作確認では、ツールの呼び出し 7 回に対して、インターセプターは 14 回呼ばれていた。`initialize` や `tools/list` でも呼ばれているらしい。`body` をそのまま返すので困らない

### ② ターゲットでヘッダーを許可する

Gateway は、インターセプターが足したヘッダーでも、勝手には Lambda に渡さない。ターゲットの `MetadataConfiguration.AllowedRequestHeaders` に書いたものだけを通す。

- ヘッダーの名前は英数字、`_`、`-` だけ
- `X-Amzn-` で始まるものや、`Authorization`、`Content-Type` など、許可できない名前がある
- 1 つのターゲットに、最大 10 個まで

### ③ L2 にない設定を L1 で書く

CDK の部品には 2 つの段階がある。

| 段階 | 中身 | 例 |
|---|---|---|
| L2 | 使いやすく包んだ部品 | `gateway.addLambdaTarget(...)` |
| L1 | CloudFormation の設定をそのまま書く部品。名前が `Cfn` で始まる | `CfnGatewayTarget` |

`addLambdaTarget` の項目には、ヘッダーの許可がまだない。なので、L2 で作ったターゲットの中から L1 の部品（`node.defaultChild`）を取り出し、直接書く。

```ts
const target = gateway.addLambdaTarget('KakeiboTarget', {
  gatewayTargetName: 'kakeibo',
  lambdaFunction: toolsFunction,
  toolSchema: agentcore.ToolSchema.fromInline(KAKEIBO_TOOLS),
});
const cfnTarget = target.node.defaultChild as agentcore.CfnGatewayTarget;
cfnTarget.metadataConfiguration = { allowedRequestHeaders: ['x-user-sub'] };
```

### ツールの Lambda で読む

許可したヘッダーは、`context.client_context.custom["bedrockAgentCorePropagatedHeaders"]` に入る。

- 既定では辞書（`{"x-user-sub": "..."}`）。設定によっては JSON の文字列で届くことがあるので、`src/receipt_kakeibo/lambda_handler.py` は両方を受け付ける
- ヘッダーの名前の大文字・小文字の決まりは、ドキュメントに書かれていなかった。小文字にそろえてから読む
- `x-user-sub` が届かなかったときは、決まった利用者に落とさずに、エラーを返す。誰のデータを読み書きするかわからないまま進めないため

```python
custom = context.client_context.custom if context.client_context else {}
tool_name = str(custom.get("bedrockAgentCoreToolName", "")).split("___")[-1]
user_sub = _propagated_headers(custom).get("x-user-sub")
if not user_sub:
    return {"error": "the signed-in user is unknown"}
```

## 確かめたこと

- Claude Code から Gateway 経由でツールを呼んだあと、DynamoDB の usage テーブルを見ると、利用者のキーが `USER#<Cognito のユーザーの sub>` になっていた。ローカルの MCP サーバー（利用者は `me` に固定）とは別の利用者として数えられていた
- インターセプターだけを直接呼ぶテストもした。テスト用のトークン（`sub` は `verify-user`）を渡すと、`headers` に `{"x-user-sub": "verify-user"}` が入って返ってきた

## 調べてもわからなかったこと

- インターセプターが、Gateway のトークンの確認の前に呼ばれるのか後に呼ばれるのか（ドキュメントに書かれていない）。どちらにしても、偽のトークンではターゲットまで届かない
- Lambda ターゲットで例外を投げたときに、Claude にどう見えるか。業務上のエラーは `{"error": "..."}` を返すことにした。これは、ツールの結果として Claude に届いた

## 参考

- [Gateway interceptor types](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-interceptors-types.html)
- [Gateway headers](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-headers.html)
- [Gateway Lambda targets](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-lambda.html)
