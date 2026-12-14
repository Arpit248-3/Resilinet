"""Reference bytes for schema-validated v1 events. No storage or signing keys."""

import json
from hashlib import sha256


def validate_event_ids(events: list[dict], *, acks: list[dict] | None = None) -> None:
    """Check schema-valid batch IDs before writes, or pair a reply in any order."""
    ids = {event["event_id"] for event in events}
    if len(ids) != len(events):
        raise ValueError("Duplicate event_id in batch")
    if acks is not None:
        if len(acks) != len(ids) or {ack["event_id"] for ack in acks} != ids:
            raise ValueError("Expected one acknowledgement per event_id")


def _canonical(body: dict) -> bytes:
    # Event v1 has only ASCII member names and no floating-point fields.
    if body["schema_version"] != 1:
        raise ValueError("Expected event schema version 1")
    # JSON Schema also accepts 1.0 as integer 1. Encode the version consistently.
    return json.dumps(
        {**body, "schema_version": 1},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def event_digest(event: dict) -> str:
    """Hash the whole event, including any signature, for exact retries."""
    return sha256(_canonical(event)).hexdigest()


def delivery_message(event: dict, *, issuer_id: str) -> bytes:
    """Sign/verify these bytes with the authenticated responder's Ed25519 key."""
    if event["kind"] != "delivery.recorded":
        raise ValueError("Expected a delivery.recorded v1 event")
    payload = event["payload"]
    unsigned = {
        **event,
        "issuer_id": issuer_id,
        "payload": {"reservation_id": payload["reservation_id"], "key_id": payload["key_id"]},
    }
    return b"ResiliNet.delivery.v1\n" + _canonical(unsigned)
