"""Lambda target behind AgentCore Gateway.

The gateway handles MCP. This function receives one tool call:
- event: the tool arguments as JSON
- context.client_context.custom["bedrockAgentCoreToolName"]: "<target>___<tool>"
- context.client_context.custom["bedrockAgentCorePropagatedHeaders"]: allowlisted headers.
  USER_HEADER carries the Cognito `sub`, set by the REQUEST interceptor (interceptor.py)
"""

import json
from typing import Any

from receipt_kakeibo import tools
from receipt_kakeibo.errors import DomainError
from receipt_kakeibo.service import Caller, ReceiptService

USER_HEADER = "x-user-sub"
TOOL_NAME_KEY = "bedrockAgentCoreToolName"
HEADERS_KEY = "bedrockAgentCorePropagatedHeaders"

_service: ReceiptService | None = None


def service() -> ReceiptService:
    """Created on first use and kept while the Lambda instance lives."""
    global _service
    if _service is None:
        _service = tools.service_from_env()
    return _service


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    custom = context.client_context.custom if context.client_context else {}
    tool_name = str(custom.get(TOOL_NAME_KEY, "")).split("___")[-1]
    user_sub = _propagated_headers(custom).get(USER_HEADER)
    if not user_sub:
        # Never fall back to a fixed user: do not read or write data for an unknown caller
        return {"error": "the signed-in user is unknown"}
    tool = tools.TOOLS.get(tool_name)
    if tool is None:
        return {"error": f"unknown tool: {tool_name}"}

    caller = Caller(user_sub)
    try:
        # Count before running the tool, so failed calls count too (as the local server does)
        service().increment_usage(caller)
        return tool(service(), caller, event or {})
    except DomainError as exc:
        # The gateway passes the returned JSON to Claude as the tool result
        return {"error": str(exc)}


def _propagated_headers(custom: dict[str, Any]) -> dict[str, str]:
    """Headers as a dict with lowercase names. The gateway may send them as a JSON string."""
    raw = custom.get(HEADERS_KEY) or {}
    if isinstance(raw, str):
        raw = json.loads(raw)
    return {str(k).lower(): str(v) for k, v in raw.items()}
