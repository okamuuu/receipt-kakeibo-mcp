"""Lambda target behind AgentCore Gateway.

The gateway handles MCP. This function receives one tool call:
- event: the tool arguments as JSON
- context.client_context.custom["bedrockAgentCoreToolName"]: "<target>___<tool>"

The gateway does not tell the function who signed in, so the caller is fixed for now,
as in the local server.
"""

from typing import Any

from receipt_kakeibo import tools
from receipt_kakeibo.errors import DomainError
from receipt_kakeibo.service import Caller, ReceiptService

TOOL_NAME_KEY = "bedrockAgentCoreToolName"

caller = Caller("me")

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
    tool = tools.TOOLS.get(tool_name)
    if tool is None:
        return {"error": f"unknown tool: {tool_name}"}

    try:
        # Count before running the tool, so failed calls count too (as the local server does)
        service().increment_usage(caller)
        return tool(service(), caller, event or {})
    except DomainError as exc:
        # The gateway passes the returned JSON to Claude as the tool result
        return {"error": str(exc)}
