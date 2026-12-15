from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from backend.advisory import (
    IntelligenceAdapter,
    Recommendation,
    RouteResult,
    StockSnapshot,
    ZoneObservation,
)
from backend.maintenance import DEMO_DISASTER
from backend.persistence.v1 import analyses
from backend.worker import process_one
from tests.support import rows


def test_intelligence_boundary(engine, settings, accepted):
    def analyze_sos(item):
        assert item.disaster_id == UUID(DEMO_DISASTER)
        assert str(item.event.event_id) == accepted["event_id"] and item.input_version == 1
        return dict(schema_version=1, category="fixture", summary="test")

    def assess_evidence(item, finding):
        assert finding.category == "fixture"
        return dict(schema_version=1, confidence=None, evidence_codes=[])

    def calculate_priority(item, finding, evidence):
        assert evidence.confidence is None
        return dict(schema_version=1, priority=99.5, reason_codes=["fixture"])

    adapter = IntelligenceAdapter(analyze_sos, assess_evidence, calculate_priority)
    assert process_one(engine, settings, "w", adapter)
    (result,) = rows(engine, analyses)
    assert result.priority == 99.5 and result.confidence is None


def test_zone_fixture():
    observation = ZoneObservation(
        schema_version=1,
        disaster_id=DEMO_DISASTER,
        zone_id=uuid4(),
        observed_at="2026-10-01T01:00:00Z",
        report_count=0,
        state="unknown",
        confidence=None,
    )
    assert observation.state == "unknown" and observation.confidence is None


def test_allocation_fixture_cannot_approve():
    stock = StockSnapshot(
        schema_version=1,
        disaster_id=DEMO_DISASTER,
        warehouse_id=uuid4(),
        resource_id=uuid4(),
        unit="g",
        on_hand=100,
        reserved=10,
        available=90,
        version=2,
        updated_at="2026-10-01T01:00:00Z",
    )
    plan = dict(
        schema_version=1,
        disaster_id=DEMO_DISASTER,
        plan_id=uuid4(),
        version=1,
        state="proposed",
        expires_at="2026-10-02T01:00:00Z",
        items=[
            dict(
                incident_id=uuid4(),
                incident_version=2,
                warehouse_id=stock.warehouse_id,
                resource_id=stock.resource_id,
                stock_version=stock.version,
                quantity=80,
                unit="g",
            )
        ],
    )
    assert Recommendation(**plan).state == "proposed"
    with pytest.raises(ValidationError):
        Recommendation.model_validate({**plan, "state": "approved"})
    with pytest.raises(ValidationError):
        StockSnapshot.model_validate({**stock.model_dump(), "available": 100})


def test_blocked_route_fixture():
    blocked = dict(
        schema_version=1,
        disaster_id=DEMO_DISASTER,
        route_id=uuid4(),
        assignment_id=uuid4(),
        version=1,
        graph_version=2,
        hazard_version=4,
        status="blocked",
        path=[],
        distance_m=None,
        duration_s=None,
    )
    assert not RouteResult(**blocked).path
    with pytest.raises(ValidationError):
        RouteResult.model_validate({**blocked, "status": "feasible"})
    with pytest.raises(ValidationError):
        RouteResult.model_validate({**blocked, "path": [{"latitude": 0, "longitude": 0}]})
