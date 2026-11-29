from __future__ import annotations

from datetime import datetime

MANIFEST = {
    "id": "get_time",
    "type": "tool",
    "version": "1.0",
    "capabilities": ["current_time"],
    "permissions": [],
    "entry": "pai_agent.tools.get_time:run",
    "schema": {"type": "object", "properties": {}, "required": []},
}


def run(root, **kwargs) -> dict:
    now = datetime.now()
    return {"iso": now.isoformat(timespec="seconds"), "date": now.strftime("%Y-%m-%d")}
