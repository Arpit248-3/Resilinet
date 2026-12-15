"""Version 1 canonicalization. Keep normalization stable across HTTP transports and upgrades."""

import hashlib
import json
import math
from datetime import UTC, datetime, timedelta
from uuid import UUID

from backend.schemas import SOS


def normalize(value):
    """Normalize datetimes to UTC microseconds, -0.0 to 0.0, UUIDs to str, and reject NaN/Inf."""
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="microseconds")
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {k: normalize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [normalize(v) for v in value]
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite float")
        if value == 0:
            return 0.0
    return value


def canonical_json(payload: dict) -> bytes:
    """Serialize normalized payload as compact deterministic UTF-8 JSON."""
    return json.dumps(
        normalize(payload),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def fingerprint(scope: str, item: SOS) -> str:
    """Hash scope, event_type, and immutable SOS fields (excluding retry/batch/server metadata)."""
    payload = item.model_dump()
    if payload.get("zone_id") is None:
        payload.pop("zone_id", None)
    payload["disaster_id"] = scope
    payload["event_type"] = "correction" if item.corrects_event_id else "sos"
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def event_values(scope, item, received: datetime):
    event = str(item.event_id)
    candidate = str(item.corrects_event_id) if item.corrects_event_id else None
    return dict(
        disaster_id=scope,
        event_id=event,
        fingerprint=fingerprint(scope, item),
        candidate_id=candidate,
        event_version=(item.expected_version or 0) + 1,
        root_id=None if candidate else event,
        status="pending_dependency" if candidate else "ready",
        late=int(
            received - min(item.captured_at, item.occurred_at or item.captured_at)
            > timedelta(hours=24)
        ),
    )
