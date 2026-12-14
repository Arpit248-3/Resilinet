"""Persistent Ed25519 key management, RFC 8785 canonical receipts, and read-only verification."""

import base64
import hashlib
import os
import re
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import rfc8785
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import AwareDatetime, Field, StrictInt, StrictStr, field_validator
from sqlalchemy import select, update

from backend.canonical import normalize
from backend.config import Settings, local_path
from backend.errors import Problem
from backend.persistence.db import now, stamp, write
from backend.persistence.v1 import disasters
from backend.persistence.v2 import keys as trusted_keys
from backend.persistence.v3 import commands
from backend.persistence.v8 import (
    delivery_records,
    delivery_states,
    key_events,
    receipt_records,
    signing_key_metadata,
)
from backend.schemas import V1, Model
from backend.security import authorize, reading
from backend.service import trace

RECEIPT_DOMAIN = b"ResiliNet.receipt.v1\n"
_B64URL_PUB_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")


class SigningKeyUnavailableError(Exception):
    """Configured or persisted signing private key material is unavailable."""


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(text: str) -> bytes:
    if not text or not text.isascii() or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", text):
        raise ValueError("Malformed base64url value")
    padded = text + ("=" * ((-len(text)) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def effective_signing_key_dir(settings: Settings) -> Path | None:
    """Resolve persistent private key storage; never auto-falls back in production."""
    if settings.signing_key_dir is not None:
        return local_path(settings.signing_key_dir)
    if settings.environment == "production":
        return None
    return local_path(settings.db_path.parent / "signing_keys")


def _private_key_path(key_dir: Path, disaster_id: str, key_id: str) -> Path:
    return local_path(key_dir / disaster_id / f"{key_id}.pem")


def _ensure_private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        os.chmod(path, 0o700)


def _write_private_key_file(path: Path, private_key: Ed25519PrivateKey) -> None:
    _ensure_private_dir(path.parent)
    pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, pem)
    finally:
        os.close(fd)
    if os.name == "posix":
        os.chmod(path, 0o600)


def _load_private_key(path: Path) -> Ed25519PrivateKey:
    if not path.is_file():
        raise SigningKeyUnavailableError(f"Signing private key missing at {path}")
    data = path.read_bytes()
    loaded = serialization.load_pem_private_key(data, password=None)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise SigningKeyUnavailableError("Loaded private key is not Ed25519")
    return loaded


def decode_public_key(public_key_b64: str) -> Ed25519PublicKey:
    raw = _b64u_decode(public_key_b64)
    if len(raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)


class ReceiptLine(Model):
    resource_id: UUID
    resource_name: str = Field(min_length=1, max_length=120)
    stock_id: UUID
    quantity: StrictInt = Field(gt=0, le=1000000000)
    unit: Literal["piece", "mL", "g"]


class ReceiptPayload(Model):
    receipt_schema_version: Literal[1] = 1
    receipt_id: UUID
    delivery_id: UUID
    event_id: UUID
    assignment_id: UUID
    disaster_id: UUID
    warehouse_ids: tuple[UUID, ...] = Field(min_length=1, max_length=50)
    custody_refs: tuple[UUID, ...] = Field(min_length=1, max_length=50)
    volunteer_id: UUID
    attestation_type: Literal["server_attested"] = "server_attested"
    issuer_id: StrictStr = Field(min_length=1, max_length=120)
    key_id: UUID
    items: tuple[ReceiptLine, ...] = Field(min_length=1, max_length=50)
    reported_at: AwareDatetime
    recorded_at: AwareDatetime
    issued_at: AwareDatetime
    supersedes_delivery_id: UUID | None = None
    supersedes_receipt_id: UUID | None = None

    @field_validator("warehouse_ids", "custody_refs", mode="after")
    @classmethod
    def sort_unique_uuids(cls, vals: tuple[UUID, ...]) -> tuple[UUID, ...]:
        return tuple(sorted(set(vals), key=str))

    @field_validator("items", mode="after")
    @classmethod
    def sort_items(cls, vals: tuple[ReceiptLine, ...]) -> tuple[ReceiptLine, ...]:
        return tuple(sorted(vals, key=lambda x: (str(x.resource_id), str(x.stock_id), x.unit)))


def canonical_receipt_dict(payload: ReceiptPayload) -> dict:
    """Return deterministically ordered, UTC microsecond normalized dict ready for RFC 8785."""
    raw = payload.model_dump(mode="python")
    raw["warehouse_ids"] = sorted({str(u) for u in payload.warehouse_ids})
    raw["custody_refs"] = sorted({str(u) for u in payload.custody_refs})
    raw["items"] = [
        line.model_dump(mode="python")
        for line in sorted(
            payload.items, key=lambda x: (str(x.resource_id), str(x.stock_id), x.unit)
        )
    ]
    return normalize(raw)


def canonical_receipt_jcs_bytes(payload: ReceiptPayload) -> bytes:
    """RFC 8785 canonical UTF-8 JSON bytes for the immutable receipt payload."""
    return rfc8785.dumps(canonical_receipt_dict(payload))


def canonical_receipt_signing_bytes(payload: ReceiptPayload) -> bytes:
    """Domain-separated immutable bytes signed and verified by Ed25519."""
    return RECEIPT_DOMAIN + canonical_receipt_jcs_bytes(payload)


def sign_receipt_payload(
    private_key: Ed25519PrivateKey, payload: ReceiptPayload, expected_public_b64: str
) -> tuple[str, str, str, str]:
    """Produce canonical JCS JSON, base64url payload, SHA-256, and verified base64url Ed25519 signature."""
    jcs_bytes = canonical_receipt_jcs_bytes(payload)
    signing_bytes = RECEIPT_DOMAIN + jcs_bytes
    pub_expected = decode_public_key(expected_public_b64)
    if private_key.public_key().public_bytes_raw() != pub_expected.public_bytes_raw():
        raise SigningKeyUnavailableError("Private key does not match registered public key")
    signature = private_key.sign(signing_bytes)
    # Verify immediately before accepting or persisting the signature.
    pub_expected.verify(signature, signing_bytes)
    payload_sha256 = hashlib.sha256(jcs_bytes).hexdigest()
    return (
        jcs_bytes.decode("utf-8"),
        _b64u_encode(jcs_bytes),
        payload_sha256,
        _b64u_encode(signature),
    )


class PublicKeyView(V1):
    key_id: UUID
    disaster_id: UUID
    issuer_id: str
    issuer_type: Literal["server", "coordinator", "volunteer"]
    algorithm: Literal["Ed25519"]
    public_key_b64: str
    status: Literal["active", "retired", "revoked"]
    activated_at: str
    retired_at: str | None = None
    revoked_at: str | None = None
    compromised: bool
    revocation_reason: str | None = None
    rotated_from_key_id: UUID | None = None
    version: int


class KeyRotateRequest(V1):
    request_id: UUID
    issuer_id: StrictStr = Field(default="resilinet-server", min_length=1, max_length=120)
    reason: StrictStr = Field(min_length=3, max_length=250)


class KeyRevokeRequest(V1):
    request_id: UUID
    expected_version: StrictInt = Field(ge=1, le=2147483647)
    compromised: bool = Field(default=True, strict=True)
    reason: StrictStr = Field(min_length=3, max_length=250)


class VerifyReceiptRequest(V1):
    receipt: ReceiptPayload
    signature_b64: StrictStr = Field(min_length=86, max_length=88)

    @field_validator("signature_b64")
    @classmethod
    def check_sig_format(cls, value: str) -> str:
        raw = _b64u_decode(value)
        if len(raw) != 64:
            raise ValueError("Ed25519 signature must be 64 bytes")
        return value


class ReceiptVerifyResponse(V1):
    receipt_id: UUID
    delivery_id: UUID
    disaster_id: UUID
    key_id: UUID
    attestation_type: Literal["server_attested"]
    cryptographic_valid: bool
    trusted_issuer: bool
    trust_status: Literal[
        "valid_active",
        "valid_retired",
        "revoked_untrusted",
        "unknown_issuer",
        "invalid_signature",
        "key_issuer_mismatch",
    ]
    key_status: Literal["active", "retired", "revoked", "unknown"]
    compromised: bool
    record_status: Literal[
        "current",
        "superseded",
        "corrected",
        "unknown_record",
        "record_mismatch",
    ]
    physical_delivery_evidence_status: Literal[
        "none",
        "submitted",
        "needs_review",
        "verified_evidence",
        "rejected",
        "unknown",
    ]
    physical_delivery_confirmed: bool
    warnings: list[str]


def _key_view(row) -> PublicKeyView:
    return PublicKeyView(
        schema_version=1,
        key_id=UUID(row.key_id),
        disaster_id=UUID(row.disaster_id),
        issuer_id=row.issuer_id,
        issuer_type=row.issuer_type,
        algorithm=row.algorithm,
        public_key_b64=row.public_key_b64,
        status=row.status,
        activated_at=row.activated_at,
        retired_at=row.retired_at,
        revoked_at=row.revoked_at,
        compromised=bool(row.compromised),
        revocation_reason=row.revocation_reason,
        rotated_from_key_id=UUID(row.rotated_from_key_id) if row.rotated_from_key_id else None,
        version=row.version,
    )


def provision_signing_key(
    engine,
    settings: Settings,
    disaster_id: str | UUID,
    *,
    actor_id: str | None = None,
    issuer_id: str = "resilinet-server",
    reason: str = "explicit_provisioning",
    correlation: UUID | None = None,
    retire_existing: bool = False,
) -> PublicKeyView:
    """Generate a persistent Ed25519 keypair outside Git/DB and register the public key in SQLite."""
    scope = str(disaster_id)
    key_dir = effective_signing_key_dir(settings)
    if key_dir is None:
        raise SigningKeyUnavailableError(
            "RESILINET_SIGNING_KEY_DIR must be explicitly configured before provisioning keys in production"
        )
    kid = str(uuid4())
    priv = Ed25519PrivateKey.generate()
    pub_b64 = _b64u_encode(priv.public_key().public_bytes_raw())
    key_file = _private_key_path(key_dir, scope, kid)
    _write_private_key_file(key_file, priv)
    try:
        with write(engine) as s:
            if not s.scalar(
                select(disasters.c.disaster_id).filter_by(disaster_id=scope, status="active")
            ):
                raise Problem(404, "not_found")
            at = stamp(now())
            existing_active = s.execute(
                select(signing_key_metadata).filter_by(disaster_id=scope, status="active")
            ).all()
            if existing_active and not retire_existing:
                raise Problem(409, "active_key_exists")
            rotated_from = existing_active[0].key_id if existing_active else None
            for old in existing_active:
                s.execute(
                    update(trusted_keys)
                    .filter_by(disaster_id=scope, key_id=old.key_id, version=old.version)
                    .values(status="retired", version=old.version + 1)
                )
                s.execute(
                    update(signing_key_metadata)
                    .filter_by(disaster_id=scope, key_id=old.key_id, version=old.version)
                    .values(
                        status="retired",
                        retired_at=at,
                        version=old.version + 1,
                        updated_at=at,
                    )
                )
                s.execute(
                    key_events.insert().values(
                        disaster_id=scope,
                        event_id=str(uuid4()),
                        key_id=old.key_id,
                        action="retired",
                        actor_id=actor_id,
                        reason=f"Retired on rotation to {kid}: {reason}",
                        recorded_at=at,
                    )
                )
            s.execute(
                trusted_keys.insert().values(
                    disaster_id=scope,
                    key_id=kid,
                    algorithm="Ed25519",
                    public_key_b64=pub_b64,
                    status="active",
                    version=1,
                )
            )
            s.execute(
                signing_key_metadata.insert().values(
                    disaster_id=scope,
                    key_id=kid,
                    issuer_id=issuer_id,
                    issuer_type="server",
                    algorithm="Ed25519",
                    public_key_b64=pub_b64,
                    status="active",
                    activated_at=at,
                    retired_at=None,
                    revoked_at=None,
                    compromised=0,
                    revocation_reason=None,
                    rotated_from_key_id=rotated_from,
                    version=1,
                    updated_at=at,
                )
            )
            s.execute(
                key_events.insert().values(
                    disaster_id=scope,
                    event_id=str(uuid4()),
                    key_id=kid,
                    action="rotated_in" if rotated_from else "provisioned",
                    actor_id=actor_id,
                    reason=reason,
                    recorded_at=at,
                )
            )
            trace(
                s,
                scope,
                "key.rotated" if rotated_from else "key.provisioned",
                kid,
                correlation or uuid4(),
                actor_id,
            )
            row = s.execute(
                select(signing_key_metadata).filter_by(disaster_id=scope, key_id=kid)
            ).first()
            return _key_view(row)
    except Exception:
        key_file.unlink(missing_ok=True)
        raise


def resolve_active_signing_key(
    s, settings: Settings, scope: str
) -> tuple[str, str, str, Ed25519PrivateKey]:
    """Resolve the active registered keypair + persistent private PEM key from local storage."""
    key_dir = effective_signing_key_dir(settings)
    if key_dir is None:
        raise SigningKeyUnavailableError("Signing key directory not configured in production")

    stmt = (
        select(signing_key_metadata)
        .filter_by(disaster_id=scope, status="active")
        .order_by(signing_key_metadata.c.activated_at.desc())
    )
    if settings.signing_active_key_id is not None:
        stmt = select(signing_key_metadata).filter_by(
            disaster_id=scope, key_id=str(settings.signing_active_key_id), status="active"
        )
    row = s.execute(stmt).first()
    if not row:
        raise SigningKeyUnavailableError(f"No active signing key registered for disaster {scope}")
    path = _private_key_path(key_dir, scope, row.key_id)
    priv = _load_private_key(path)
    pub = decode_public_key(row.public_key_b64)
    if priv.public_key().public_bytes_raw() != pub.public_bytes_raw():
        raise SigningKeyUnavailableError("Registered public key mismatches private key file")
    return row.key_id, row.issuer_id, row.public_key_b64, priv


def rotate_key_command(
    engine,
    settings: Settings,
    scope: str,
    identity,
    item: KeyRotateRequest,
    correlation: UUID,
) -> PublicKeyView:
    """Authorized coordinator/administrator controlled rotation while retaining historical keys."""
    req_id = str(item.request_id)
    fp = hashlib.sha256(rfc8785.dumps(item.model_dump(mode="json"))).hexdigest()
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator", "administrator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                scope,
                "key.rotated",
                fp,
            ):
                raise Problem(409, "conflict")
            return PublicKeyView.model_validate_json(prior.result_json)

    res = provision_signing_key(
        engine,
        settings,
        scope,
        actor_id=actor.user,
        issuer_id=item.issuer_id,
        reason=item.reason,
        correlation=correlation,
        retire_existing=True,
    )
    with write(engine) as s:
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=scope,
                action="key.rotated",
                fingerprint=fp,
                result_json=res.model_dump_json(),
            )
        )
    return res


def revoke_key_command(
    engine,
    scope: str,
    key_id: UUID,
    identity,
    item: KeyRevokeRequest,
    correlation: UUID,
) -> PublicKeyView:
    """Authorized coordinator/administrator key revocation with compromise tracking."""
    kid = str(key_id)
    req_id = str(item.request_id)
    fp = hashlib.sha256(rfc8785.dumps(item.model_dump(mode="json"))).hexdigest()
    with write(engine) as s:
        actor = authorize(s, scope, identity, "coordinator", "administrator")
        prior = s.execute(select(commands).filter_by(disaster_id=scope, request_id=req_id)).first()
        if prior:
            if (prior.user_id, prior.entity_id, prior.action, prior.fingerprint) != (
                actor.user,
                kid,
                "key.revoked",
                fp,
            ):
                raise Problem(409, "conflict")
            return PublicKeyView.model_validate_json(prior.result_json)

        row = s.execute(
            select(signing_key_metadata).filter_by(disaster_id=scope, key_id=kid)
        ).first()
        if not row:
            raise Problem(404, "not_found")
        if row.version != item.expected_version:
            raise Problem(409, "stale_version")
        if row.status == "revoked":
            raise Problem(409, "already_revoked")

        at = stamp(now())
        new_ver = row.version + 1
        s.execute(
            update(trusted_keys)
            .filter_by(disaster_id=scope, key_id=kid)
            .values(status="revoked", version=new_ver)
        )
        s.execute(
            update(signing_key_metadata)
            .filter_by(disaster_id=scope, key_id=kid, version=row.version)
            .values(
                status="revoked",
                revoked_at=at,
                compromised=int(item.compromised),
                revocation_reason=item.reason,
                version=new_ver,
                updated_at=at,
            )
        )
        s.execute(
            key_events.insert().values(
                disaster_id=scope,
                event_id=str(uuid4()),
                key_id=kid,
                action="revoked",
                actor_id=actor.user,
                reason=item.reason,
                recorded_at=at,
            )
        )
        trace(s, scope, "key.revoked", kid, correlation, actor.user)
        updated = s.execute(
            select(signing_key_metadata).filter_by(disaster_id=scope, key_id=kid)
        ).first()
        res = _key_view(updated)
        s.execute(
            commands.insert().values(
                disaster_id=scope,
                request_id=req_id,
                user_id=actor.user,
                entity_id=kid,
                action="key.revoked",
                fingerprint=fp,
                result_json=res.model_dump_json(),
            )
        )
        return res


def list_public_keys(engine, scope: str) -> list[PublicKeyView]:
    """Read-only public key registry listing (never exposes private key material)."""
    with reading(engine) as s:
        if not s.scalar(select(disasters.c.disaster_id).filter_by(disaster_id=scope)):
            raise Problem(404, "not_found")
        rows = s.execute(
            select(signing_key_metadata)
            .filter_by(disaster_id=scope)
            .order_by(signing_key_metadata.c.activated_at.desc(), signing_key_metadata.c.key_id)
        ).all()
        return [_key_view(r) for r in rows]


def verify_receipt(engine, item: VerifyReceiptRequest) -> ReceiptVerifyResponse:
    """Strictly read-only verification separating Ed25519 signature validity, key trust, and physical evidence."""
    rec = item.receipt
    scope = str(rec.disaster_id)
    kid = str(rec.key_id)
    rid = str(rec.receipt_id)
    did = str(rec.delivery_id)
    jcs_bytes = canonical_receipt_jcs_bytes(rec)
    signing_bytes = RECEIPT_DOMAIN + jcs_bytes
    submitted_sha = hashlib.sha256(jcs_bytes).hexdigest()
    sig_bytes = _b64u_decode(item.signature_b64)

    warnings: list[str] = []
    with reading(engine) as s:
        meta = s.execute(
            select(signing_key_metadata).filter_by(disaster_id=scope, key_id=kid)
        ).first()
        legacy_key = s.execute(
            select(trusted_keys).filter_by(disaster_id=scope, key_id=kid)
        ).first()

        key_status: Literal["active", "retired", "revoked", "unknown"] = "unknown"
        compromised = False
        crypto_valid = False
        issuer_ok = True

        if meta:
            key_status = meta.status
            compromised = bool(meta.compromised)
            issuer_ok = meta.issuer_id == rec.issuer_id
            try:
                decode_public_key(meta.public_key_b64).verify(sig_bytes, signing_bytes)
                crypto_valid = True
            except (InvalidSignature, ValueError):
                crypto_valid = False
        elif legacy_key:
            key_status = legacy_key.status
            try:
                decode_public_key(legacy_key.public_key_b64).verify(sig_bytes, signing_bytes)
                crypto_valid = True
            except (InvalidSignature, ValueError):
                crypto_valid = False

        if key_status == "unknown":
            trust_status: Literal[
                "valid_active",
                "valid_retired",
                "revoked_untrusted",
                "unknown_issuer",
                "invalid_signature",
                "key_issuer_mismatch",
            ] = "unknown_issuer"
            trusted_issuer = False
            warnings.append("Issuer key identifier is not in the trusted key registry.")
        elif not crypto_valid:
            trust_status = "invalid_signature"
            trusted_issuer = False
            warnings.append("Ed25519 signature does not verify against registered public key.")
        elif not issuer_ok:
            trust_status = "key_issuer_mismatch"
            trusted_issuer = False
            warnings.append("Receipt issuer_id does not match the registered key owner.")
        elif key_status == "revoked":
            trust_status = "revoked_untrusted"
            trusted_issuer = False
            warnings.append(
                "Key is revoked"
                + (" and marked compromised" if compromised else "")
                + "; unverified timestamps do not prove signing occurred before compromise."
            )
        elif key_status == "retired":
            trust_status = "valid_retired"
            trusted_issuer = True
            warnings.append(
                "Signed with a retired historical key (still trusted for prior records)."
            )
        else:
            trust_status = "valid_active"
            trusted_issuer = True

        # Check corresponding operational delivery & immutable receipt records cleanly.
        rec_row = s.execute(
            select(receipt_records).filter_by(disaster_id=scope, delivery_id=did)
        ).first()
        d_row = s.execute(
            select(delivery_records).filter_by(disaster_id=scope, delivery_id=did)
        ).first()
        st_row = s.execute(
            select(delivery_states).filter_by(disaster_id=scope, delivery_id=did)
        ).first()

        if d_row is None or rec_row is None:
            record_status: Literal[
                "current",
                "superseded",
                "corrected",
                "unknown_record",
                "record_mismatch",
            ] = "unknown_record"
            evidence_status: Literal[
                "none",
                "submitted",
                "needs_review",
                "verified_evidence",
                "rejected",
                "unknown",
            ] = "unknown"
            warnings.append("No matching authoritative delivery/receipt record found in database.")
        elif (
            rec_row.receipt_id != rid
            or rec_row.payload_sha256 != submitted_sha
            or rec_row.key_id != kid
            or rec_row.signature_b64 != item.signature_b64.rstrip("=")
        ):
            record_status = "record_mismatch"
            evidence_status = st_row.evidence_status if st_row else d_row.evidence_status_at_commit
            warnings.append("Submitted receipt fields diverge from authoritative server record.")
        else:
            record_status = st_row.record_status if st_row else "current"
            evidence_status = st_row.evidence_status if st_row else d_row.evidence_status_at_commit
            if record_status in ("superseded", "corrected"):
                warnings.append(
                    f"Operational delivery record status is '{record_status}'; check linked replacement record."
                )

        physical_confirmed = evidence_status == "verified_evidence"
        warnings.append(
            "Server-attested Ed25519 receipt proves record integrity only, not physical handoff without independent evidence."
        )
        return ReceiptVerifyResponse(
            schema_version=1,
            receipt_id=rec.receipt_id,
            delivery_id=rec.delivery_id,
            disaster_id=rec.disaster_id,
            key_id=rec.key_id,
            attestation_type=rec.attestation_type,
            cryptographic_valid=crypto_valid,
            trusted_issuer=trusted_issuer,
            trust_status=trust_status,
            key_status=key_status,
            compromised=compromised,
            record_status=record_status,
            physical_delivery_evidence_status=evidence_status,
            physical_delivery_confirmed=physical_confirmed,
            warnings=warnings,
        )
