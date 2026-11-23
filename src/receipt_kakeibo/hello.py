"""Lambda target for the HelloGateway experiment. Returns a fixed greeting."""

import json
from typing import Any


def handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    # Log what AgentCore Gateway sends, so we can see the shape in CloudWatch Logs
    custom = context.client_context.custom if context.client_context else None
    print(json.dumps({"event": event, "client_context_custom": custom}, default=str))
    return {"message": "hello world"}
