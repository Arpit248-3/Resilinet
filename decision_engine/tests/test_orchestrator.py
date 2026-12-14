"""Tests for pure Python live disaster orchestration and deterministic briefing."""

from dataclasses import asdict
from datetime import datetime
from uuid import UUID

import pytest

from decision_engine.orchestrator import (
    CustomPriorityProfile,
    LiveScenarioSpec,
    SosInjection,
    run_live_simulation,
)
from decision_engine.simulation import FloodSimulation


def _ids():
    sim = FloodSimulation(seed=1729)
    data, _ = sim.snapshot()
    villages = {v["name"]: UUID(v["id"]) for v in data["villages"]}
    roads = tuple(UUID(r["id"]) for r in data["roads"])
    return villages, roads


def test_arbitrary_combination_runs_isolated_with_timing_and_briefing():
    villages, roads = _ids()
    willow = villages["Willow Bend"]
    reed = villages["Reed Crossing"]
    high = villages["High Meadow"]

    spec = LiveScenarioSpec(
        seed=2026,
        capacity=12,
        inventory_available=(("water_pack", 8), ("food_box", 10)),
        connectivity_overrides=((high, 0.08),),
        hazard_overrides=((high, 0.92),),
        conflicting_villages=(willow,),
        road_states=((roads[0], False),),
        sos_injections=(
            SosInjection(
                village_id=reed,
                text="Nine people trapped near the river bend; two elders need drinking water.",
                sku="water_pack",
                quantity=5,
            ),
        ),
    )
    result = run_live_simulation(spec)
    assert result.elapsed_ms >= 0
    assert len(result.input_sha256) == 64
    assert result.allocation_fcfs["stock_conserved"]
    assert result.allocation_priority["stock_conserved"]
    assert result.route_reviews[str(willow)]["primary"]["route"]["distance_m"] == 600
    assert result.route_reviews[str(willow)]["alternative"]["route"]["distance_m"] == 2500
    # High Meadow had high hazard + degraded connectivity alongside its existing report
    assert result.zone_reviews[str(high)]["classification"] == "high_risk_limited_connectivity"
    # Deterministic briefing quotes only verified outputs and retains caveats
    assert "Priority allocation proposes" in result.briefing.allocation_summary
    assert any("human coordinator approval" in c for c in result.briefing.caveats)
    # Seed baseline snapshot remains unmutated
    baseline = FloodSimulation(seed=1729).snapshot()[0]
    assert baseline["inventory"][0]["on_hand"] == 18


def test_narrative_sos_preserves_unknown_quantities_without_manufacturing_demand():
    villages, _ = _ids()
    silt = villages["Silt Hollow"]

    baseline = run_live_simulation(LiveScenarioSpec())
    with_narrative = run_live_simulation(
        LiveScenarioSpec(
            sos_injections=(
                SosInjection(
                    village_id=silt,
                    text="Flood water entered the clinic; elderly residents need medicine and water, bridge damaged.",
                ),
            )
        )
    )
    assert len(with_narrative.snapshot["reports"]) == len(baseline.snapshot["reports"]) + 1
    assert with_narrative.demands == baseline.demands
    assert any("no explicit package demand" in w for w in with_narrative.warnings)
    # Reporting a narrative SOS removes Silt Hollow from zero-report silent zone list
    assert not with_narrative.zone_reviews[str(silt)]["outreach_candidate"]


def test_incomplete_priority_preserves_bounds_and_emergency_flag():
    villages, _ = _ids()
    willow = villages["Willow Bend"]

    result = run_live_simulation(
        LiveScenarioSpec(
            priority_overrides=(
                (
                    willow,
                    CustomPriorityProfile(
                        urgency_signal=0.92,
                        people_at_risk=None,
                        vulnerable_people=None,
                        waiting_minutes=15,
                    ),
                ),
            )
        )
    )
    willow_priority = result.priority_reviews[str(willow)]
    assert willow_priority["score"] is None
    assert willow_priority["emergency_review"] is True
    assert willow_priority["score_range"][0] < willow_priority["score_range"][1]
    assert {"people_at_risk", "vulnerable_people"} <= set(willow_priority["missing_inputs"])
    assert any("Willow Bend priority incomplete" in w for w in result.warnings)


def test_injected_ai_callbacks_populate_reviews_without_coupling():
    villages, _ = _ids()
    silt = villages["Silt Hollow"]

    def fake_sos(text: str, locale: str) -> dict:
        return {"text": text, "locale": locale, "needs": ["medical", "water"]}

    def fake_evidence(signals: tuple[dict, ...], as_of) -> dict:
        return {"contradictory": any(not s["supports_claim"] for s in signals), "assessment": {"confidence": 0.72}}

    result = run_live_simulation(
        LiveScenarioSpec(
            sos_injections=(SosInjection(silt, "Two elderly need drinking water."),),
            evidence_signals=((silt, {"id": "sig-1", "source": "field_team", "independent_source_key": "k1", "observed_at": "2026-12-14T09:00:00Z", "supports_claim": False}),),
        ),
        sos_analyzer=fake_sos,
        evidence_assessor=fake_evidence,
    )
    assert len(result.sos_reviews) == 4
    assert result.evidence_reviews[str(silt)]["contradictory"] is True
    assert result.provenance["ai_callbacks"] == {"sos_analyzer_attached": True, "evidence_assessor_attached": True}


def test_road_closure_disconnection_marks_unreachable_and_escalates():
    villages, roads = _ids()
    willow = villages["Willow Bend"]
    reed = villages["Reed Crossing"]

    # Close Road 203 -> isolates Willow Bend and Reed Crossing from North Depot
    result = run_live_simulation(LiveScenarioSpec(road_states=((roads[2], True),)))
    assert result.route_reviews[str(willow)]["primary"]["route"]["status"] == "unreachable"
    assert result.route_reviews[str(reed)]["primary"]["route"]["status"] == "unreachable"
    assert result.allocation_priority["unreachable_requests"] >= 1
    assert result.allocation_priority["by_sku"]["water_pack"]["remaining"] >= 0
    assert any("Unreachable" in alert for alert in result.briefing.routing_alerts)


def test_silent_zone_recalculates_on_changed_hazard_and_connectivity():
    villages, _ = _ids()
    reed = villages["Reed Crossing"]

    # When Reed hazard drops below threshold and connectivity recovers, urgent outreach disappears
    calm = run_live_simulation(
        LiveScenarioSpec(
            hazard_overrides=((reed, 0.2),),
            connectivity_overrides=((reed, 0.9),),
        )
    )
    assert calm.zone_reviews[str(reed)]["outreach_candidate"] is False
    assert all(z["village_id"] != str(reed) for z in calm.snapshot["potential_silent_zones"])


def test_invalid_inputs_are_rejected():
    villages, _ = _ids()
    willow = villages["Willow Bend"]

    with pytest.raises(ValueError):
        run_live_simulation(LiveScenarioSpec(capacity=0))
    with pytest.raises(ValueError):
        run_live_simulation(LiveScenarioSpec(inventory_available=(("water_pack", -1),)))
    with pytest.raises(ValueError):
        run_live_simulation(LiveScenarioSpec(hazard_overrides=((willow, 1.5),)))
    with pytest.raises(ValueError):
        run_live_simulation(LiveScenarioSpec(sos_injections=(SosInjection(willow, "  "),)))
    with pytest.raises(ValueError):
        run_live_simulation(LiveScenarioSpec(sos_injections=(SosInjection(willow, "Need help", sku="water_pack"),)))
