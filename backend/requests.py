"""Allowlisted request and response fields. No ORM or engine payload is serialized directly."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    Field,
    SecretStr,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from backend.schemas import V1, ClientTime, Location, Model
from backend.units import Unit, validate_exact_input

Username = Annotated[str, Field(min_length=3, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]+$")]
Role = Literal["citizen", "volunteer", "coordinator", "administrator"]
Version = Annotated[StrictInt, Field(ge=1, le=2147483647)]
Reason = Literal[
    "field_records", "coordinator_witness", "insufficient_evidence", "conflicting_records"
]


class Login(Model):
    username: Username
    password: SecretStr = Field(min_length=1, max_length=256)


class TokenResult(Model):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"]
    expires_at: AwareDatetime


class NewAccount(V1):
    username: Username
    password: SecretStr = Field(min_length=15, max_length=256)


class PasswordChange(V1):
    current_password: SecretStr = Field(min_length=1, max_length=256)
    new_password: SecretStr = Field(min_length=15, max_length=256)


class Command(V1):
    request_id: UUID
    expected_version: Version


class Grant(Command):
    role: Role
    inventory_write: bool = Field(False, strict=True)
    active: bool = Field(strict=True)

    @model_validator(mode="after")
    def restrict(self):
        if self.inventory_write and self.role != "coordinator":
            raise ValueError("Inventory requires coordinator permission")
        return self


class Reassign(Command):
    volunteer_id: UUID


class ReceiveStock(Command):
    quantity: StrictInt | StrictStr
    unit: Unit | None = None
    lot_code: str | None = Field(default=None, min_length=1, max_length=64)
    expires_at: ClientTime | None = None
    suitability: Literal["suitable", "quarantined", "damaged", "expired"] = "suitable"
    reason: str | None = Field(default=None, min_length=3, max_length=500)

    @field_validator("quantity")
    @classmethod
    def check_qty(cls, value):
        return validate_exact_input(value, allow_negative=False)


class Lookup(V1):
    assignment_ids: tuple[UUID, ...] = Field(min_length=1, max_length=50)


class ObservationItem(Model):
    resource_id: UUID
    quantity: StrictInt = Field(gt=0, le=1000000000)
    unit: Literal["piece", "mL", "g"]


class Observation(V1):
    event_id: UUID
    assignment_id: UUID
    expected_version: Version
    captured_at: ClientTime
    location: Location | None = None
    items: tuple[ObservationItem, ...] = Field(min_length=1, max_length=50)
    evidence_kind: Literal[
        "none", "recipient_ack", "camp_manager", "field_inspection", "reconciliation"
    ] = "none"
    evidence_ref: StrictStr | None = Field(default=None, min_length=1, max_length=120)


class Recovery(V1):
    observation: Observation
    reason: Literal["lost_access", "assignment_changed", "damaged_device"]


class Decision(V1):
    decision: Literal["verified_evidence", "rejected"]
    reason: Reason

    @model_validator(mode="after")
    def consistent(self):
        verified = self.decision == "verified_evidence"
        if verified != (self.reason in ("field_records", "coordinator_witness")):
            raise ValueError("Decision and reason disagree")
        return self


class EvidenceStatus(V1):
    event_id: UUID
    status: Literal["submitted", "needs_review", "verified_evidence", "rejected"]


class Changed(V1):
    entity_id: UUID
    version: Version


class Summary(V1):
    open_incidents: Literal["suppressed", "10-49", "50-99", "100+"]


class Operations(V1):
    disaster_id: UUID
    role: Role
    inventory_write: bool
