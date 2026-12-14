import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

Priority = Annotated[float, Field(strict=True, ge=0, le=100)]
Confidence = Annotated[float, Field(strict=True, ge=0, le=1)]
Component = Literal["ready", "degraded"]


def client_timestamp(value):
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("Expected timestamp with offset")
    return value


ClientTime = Annotated[AwareDatetime, BeforeValidator(client_timestamp)]


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, revalidate_instances="always"
    )


class V1(Model):
    schema_version: Literal[1]

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, v):
        if type(v) is not int:
            raise ValueError("Invalid version")
        return v


class Location(Model):
    latitude: float | None = Field(None, strict=True, ge=-90, le=90)
    longitude: float | None = Field(None, strict=True, ge=-180, le=180)
    accuracy_m: float | None = Field(None, strict=True, ge=0, le=1000000)
    source: Literal["gps", "manual", "network", "unknown"] = "unknown"
    captured_at: ClientTime | None = None
    landmark: str | None = Field(None, min_length=1, max_length=256)

    @model_validator(mode="after")
    def paired(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Coordinates must be paired")
        return self


class SOS(V1):
    event_id: UUID
    text: str = Field(min_length=1, max_length=4096, pattern=r"\S")
    captured_at: ClientTime
    occurred_at: ClientTime | None = None
    affected_people: StrictInt | None = Field(None, ge=0, le=10000000)
    location: Location | None = None
    zone_id: UUID | None = None
    corrects_event_id: UUID | None = None
    expected_version: StrictInt | None = Field(None, ge=1, le=31)

    @model_validator(mode="after")
    def correction(self):
        if (self.corrects_event_id is None) != (self.expected_version is None):
            raise ValueError("Supply both correction fields")
        if self.corrects_event_id == self.event_id:
            raise ValueError("Self-reference")
        return self


class Ack(V1):
    disaster_id: UUID
    event_id: UUID
    job_id: UUID
    received_at: AwareDatetime
    clock_suspect: bool
    status: Literal["accepted", "duplicate", "pending_dependency"]
    capability_token: str | None = Field(
        None,
        repr=False,
        description="Only on first server-generated guest capability. Keep private.",
    )


class PrivateStatus(V1):
    event_id: UUID
    status: Literal["received", "processing", "assessed", "review"]
    processing_status: str | None = None
    dependency_state: str | None = None
    incident_state: str | None = None
    assignment_state: Literal["response_assigned", "response_in_progress"] | None = None
    late: bool | None = None


class GroupChange(V1):
    change_id: UUID
    expected_version: StrictInt = Field(ge=0, le=2147483647)
    incident_id: UUID | None
    create_incident: bool = Field(False, strict=True)

    @model_validator(mode="after")
    def target(self):
        if self.create_incident and self.incident_id is None:
            raise ValueError("Missing incident")
        return self


class GroupResult(V1):
    event_id: UUID
    incident_id: UUID | None
    version: int
    change_id: UUID


class Assessment(V1):
    category: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1, max_length=1024)
    confidence: Confidence | None
    priority: Priority | None


class Health(Model):
    status: Literal["ready", "degraded", "unavailable"]
    ready: bool
    database: Literal["ready", "unavailable", "schema_missing"]
    intelligence: Component
    routing: Component
    signing: Component


class DependencyHealth(Model):
    status: Literal["ready", "degraded", "unavailable"]
    ready: bool
    database: Literal["ready", "unavailable", "schema_missing"]
    database_writable: bool
    migration_head_match: bool
    intelligence: Component
    decision_engine: Component
    routing: Component
    simulation: Component
    signing: Component
    worker: Component
    receipt_worker: Component
    worker_queue: Literal["idle", "active", "backlogged", "unavailable"]


class ErrorDetail(Model):
    code: str
    message: str
    correlation_id: UUID


class ReportLocationView(Model):
    latitude: float | None = None
    longitude: float | None = None
    accuracy_m: float | None = None
    source: Literal["gps", "manual", "network", "unknown"] = "unknown"
    captured_at: datetime | None = None
    landmark: str | None = None
    zone_id: UUID | None = None


class ReportDetailView(V1):
    event_id: UUID
    disaster_id: UUID
    text: str
    occurred_at: datetime | None = None
    captured_at: datetime
    received_at: datetime
    affected_people: int | None = None
    clock_suspect: bool
    corrects_event_id: UUID | None = None
    location_status: Literal["reported", "unavailable"]
    location: ReportLocationView | None = None
    processing_status: str | None = None
    dependency_state: str | None = None
    incident_id: UUID | None = None
    assessment_status: Literal["pending", "failed", "available", "unavailable"] | None = None
    summary: str | None = None
    needs: list[str] | None = None
    categories: list[str] | None = None
    requires_review: bool | None = None
    emergency_review: bool | None = None
    review_reasons: list[str] | None = None
    zone_name: str | None = None
    assessed_location_status: str | None = None


class ErrorResponse(V1):
    error: ErrorDetail
