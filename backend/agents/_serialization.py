"""Shared JSON serialization for agent tool return values."""

import json
from datetime import datetime
from typing import Any

from bson import ObjectId


class MongoJSONEncoder(json.JSONEncoder):
    def default(self, o: Any) -> Any:
        if isinstance(o, ObjectId):
            return str(o)
        if isinstance(o, datetime):
            return o.isoformat()
        return super().default(o)


def _agent_fields(value: Any) -> Any:
    # Vector search and Fusion run before serialization. Return their evidence
    # without putting thousands of per-frame numbers into every agent turn.
    if isinstance(value, dict):
        return {
            key: _agent_fields(item) for key, item in value.items()
            if key not in {"embedding", "representations", "auto_pair"}
        }
    if isinstance(value, (list, tuple)):
        return [_agent_fields(item) for item in value]
    return value


def to_json(value: Any) -> str:
    return json.dumps(_agent_fields(value), cls=MongoJSONEncoder, ensure_ascii=False)
