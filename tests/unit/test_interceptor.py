import base64
import json
from typing import Any

from receipt_kakeibo import interceptor


def token(claims: dict[str, Any]) -> str:
    def part(data: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256'})}.{part(claims)}.signature"


BODY = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "x"}}


def request(headers: dict[str, str]) -> dict[str, Any]:
    """The event AgentCore Gateway sends to a REQUEST interceptor."""
    return {
        "interceptorInputVersion": "1.0",
        "mcp": {"gatewayRequest": {"path": "/mcp", "headers": headers, "body": BODY}},
    }


def test_sets_user_header_from_token_sub() -> None:
    event = request({"Authorization": f"Bearer {token({'sub': 'user-123'})}"})
    result = interceptor.handler(event, None)
    assert result == {
        "interceptorOutputVersion": "1.0",
        "mcp": {"transformedGatewayRequest": {"body": BODY, "headers": {"x-user-sub": "user-123"}}},
    }


def test_overrides_user_header_sent_by_client() -> None:
    event = request(
        {
            "authorization": f"bearer {token({'sub': 'user-123'})}",
            "x-user-sub": "someone-else",
        }
    )
    headers = interceptor.handler(event, None)["mcp"]["transformedGatewayRequest"]["headers"]
    assert headers == {"x-user-sub": "user-123"}


def test_passes_body_through_without_user_when_token_is_missing_or_broken() -> None:
    for headers in [{}, {"Authorization": "Bearer not-a-jwt"}, {"Authorization": "Basic abc"}]:
        result = interceptor.handler(request(headers), None)
        assert result["mcp"]["transformedGatewayRequest"] == {"body": BODY}
