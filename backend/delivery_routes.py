"""REST endpoints for validated delivery lifecycle, persistent Ed25519 keys, receipt signing, and verification."""

from uuid import UUID

from fastapi import APIRouter, Request

from backend import delivery_ops, trust_ops
from backend.delivery_ops import (
    ConfirmObservationRequest,
    DeliveryConfirmRequest,
    DeliveryCorrectionRequest,
    DeliveryDetailView,
    SignedReceiptView,
)
from backend.router import errors
from backend.security import Required
from backend.trust_ops import (
    KeyRevokeRequest,
    KeyRotateRequest,
    PublicKeyView,
    ReceiptVerifyResponse,
    VerifyReceiptRequest,
)

router = APIRouter(prefix="/api", responses=errors)
BASE = "/disasters/{disaster_id}"


@router.post("/deliveries")
@router.post(BASE + "/deliveries")
def confirm_delivery(
    disaster_id: UUID,
    item: DeliveryConfirmRequest,
    identity: Required,
    request: Request,
) -> DeliveryDetailView:
    """Confirm validated delivery atomically against in-transit custody and enqueue receipt signing."""
    return delivery_ops.confirm_delivery(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/delivery-observations/{event_id}/confirm")
def confirm_observed_delivery(
    disaster_id: UUID,
    event_id: UUID,
    item: ConfirmObservationRequest,
    identity: Required,
    request: Request,
) -> DeliveryDetailView:
    """Validate and promote an offline/synced delivery observation into custody deduction + signing job."""
    return delivery_ops.confirm_observed_delivery(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        event_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.get(BASE + "/deliveries/{delivery_id}")
def get_delivery(
    disaster_id: UUID, delivery_id: UUID, identity: Required, request: Request
) -> DeliveryDetailView:
    return delivery_ops.get_delivery_detail(
        request.app.state.engine, str(disaster_id), delivery_id, identity
    )


@router.post(BASE + "/deliveries/{delivery_id}/correct")
def correct_delivery(
    disaster_id: UUID,
    delivery_id: UUID,
    item: DeliveryCorrectionRequest,
    identity: Required,
    request: Request,
) -> DeliveryDetailView:
    """Reverse or replace an erroneous delivery with compensating custody adjustments while preserving history."""
    return delivery_ops.correct_or_reverse_delivery(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        delivery_id,
        identity,
        item,
        request.state.correlation_id,
    )


@router.get(BASE + "/receipts/{receipt_id}")
def get_receipt(
    disaster_id: UUID, receipt_id: UUID, identity: Required, request: Request
) -> SignedReceiptView:
    """Return immutable signed receipt envelope, attestation type, and separate physical evidence status."""
    return delivery_ops.get_signed_receipt(
        request.app.state.engine, str(disaster_id), receipt_id, identity
    )


@router.post(BASE + "/receipts/process")
def process_receipts(disaster_id: UUID, identity: Required, request: Request) -> dict:
    """Coordinator/administrator endpoint to drain pending receipt-signing jobs."""
    return delivery_ops.process_pending_receipts(
        request.app.state.engine, request.app.state.settings, str(disaster_id), identity
    )


@router.post("/receipts/verify", openapi_extra={"security": [{}]})
def verify_receipt(item: VerifyReceiptRequest, request: Request) -> ReceiptVerifyResponse:
    """Read-only Ed25519 signature, issuer trust, and operational status check without exposing private data."""
    return trust_ops.verify_receipt(request.app.state.engine, item)


@router.get(BASE + "/keys", openapi_extra={"security": [{}]})
def list_keys(disaster_id: UUID, request: Request) -> list[PublicKeyView]:
    """List registered public Ed25519 keys with status, retirement, and revocation metadata."""
    return trust_ops.list_public_keys(request.app.state.engine, str(disaster_id))


@router.post(BASE + "/keys/rotate")
def rotate_key(
    disaster_id: UUID, item: KeyRotateRequest, identity: Required, request: Request
) -> PublicKeyView:
    """Controlled coordinator/administrator key rotation retaining prior trusted public keys."""
    return trust_ops.rotate_key_command(
        request.app.state.engine,
        request.app.state.settings,
        str(disaster_id),
        identity,
        item,
        request.state.correlation_id,
    )


@router.post(BASE + "/keys/{key_id}/revoke")
def revoke_key(
    disaster_id: UUID, key_id: UUID, item: KeyRevokeRequest, identity: Required, request: Request
) -> PublicKeyView:
    """Coordinator/administrator revocation marking compromise status without hiding historical issuance."""
    return trust_ops.revoke_key_command(
        request.app.state.engine,
        str(disaster_id),
        key_id,
        identity,
        item,
        request.state.correlation_id,
    )
