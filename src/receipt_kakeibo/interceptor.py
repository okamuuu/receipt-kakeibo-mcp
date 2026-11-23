"""REQUEST interceptor for AgentCore Gateway: tells the Lambda target who the user is.

The gateway gives this function the request headers (passRequestHeaders) and the JSON-RPC body.
It reads `sub` from the bearer token and returns the request with USER_HEADER set, which the
target allowlists. A header set here overrides one the client sent, so the user always comes
from the token.

The token's signature is not checked here: the gateway validates the same token against
Cognito before calling the target, so a forged token never reaches the target.
"""

import base64
import json
from typing import Any

from receipt_kakeibo.lambda_handler import USER_HEADER


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    request = event.get("mcp", {}).get("gatewayRequest", {})
    headers = {str(k).lower(): v for k, v in (request.get("headers") or {}).items()}
    transformed: dict[str, Any] = {"body": request.get("body")}
    sub = _sub_from_bearer(headers.get("authorization"))
    if sub:
        transformed["headers"] = {USER_HEADER: sub}
    return {"interceptorOutputVersion": "1.0", "mcp": {"transformedGatewayRequest": transformed}}


def _sub_from_bearer(authorization: Any) -> str | None:
    if not isinstance(authorization, str) or not authorization.lower().startswith("bearer "):
        return None
    parts = authorization.split(" ", 1)[1].strip().split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * (-len(parts[1]) % 4)
        claims = json.loads(base64.urlsafe_b64decode(padded))
    except (ValueError, UnicodeDecodeError):
        return None
    sub = claims.get("sub") if isinstance(claims, dict) else None
    return sub if isinstance(sub, str) and sub else None
