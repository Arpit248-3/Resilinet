from __future__ import annotations

from datetime import UTC, datetime, timedelta

from intelligence.clustering import CLUSTER_VERSION, ClusterReport, cluster_sos_reports

T0 = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)


def test_nearby_corroborating_reports_cluster_conservatively_without_summing_population():
    r1 = ClusterReport(
        event_id="11111111-1111-4000-8000-000000000001",
        text="Severe flood near Pattanagere Government School, 12 trapped, need drinking water.",
        captured_at=T0,
        latitude=12.9120,
        longitude=77.5080,
        accuracy_m=15.0,
        landmark="Pattanagere School",
        source_key="citizen-device-A",
    )
    r2 = ClusterReport(
        event_id="11111111-1111-4000-8000-000000000002",
        text="Floodwater rising outside Pattanagere school compound, 14 people trapped need water and rescue.",
        captured_at=T0 + timedelta(minutes=18),
        latitude=12.9129,
        longitude=77.5088,
        accuracy_m=22.0,
        landmark="Pattanagere School",
        source_key="citizen-device-B",
    )
    res = cluster_sos_reports([r1, r2])
    assert res.algorithm_version == CLUSTER_VERSION
    assert res.advisory_only is True
    assert len(res.clusters) == 1
    assert res.singleton_event_ids == ()

    c = res.clusters[0]
    assert set(c.event_ids) == {r1.event_id, r2.event_id}
    assert c.independent_source_count == 2
    assert c.cohesion_score >= 0.56
    # Never sum overlapping witnesses (12 + 14 != 26): keep conservative max=14, min=12
    assert c.conservative_people_estimate == 14
    assert c.reported_people_min == 12
    assert c.reported_people_max == 14
    assert "never summed" in c.population_note.lower()


def test_gps_accuracy_slack_vs_spatial_and_temporal_separation():
    # Two nearby reports with coarse cellular GPS (±120 m) ~600m apart
    coarse_a = ClusterReport(
        event_id="22222222-1111-4000-8000-000000000001",
        text="Bridge flooded near Kenchenahalli junction, need rescue boats and water.",
        captured_at=T0,
        latitude=12.9050,
        longitude=77.5050,
        accuracy_m=180.0,
        source_key="unit-1",
    )
    coarse_b = ClusterReport(
        event_id="22222222-1111-4000-8000-000000000002",
        text="Flooded bridge at Kenchenahalli road junction, stranded families need rescue and water.",
        captured_at=T0 + timedelta(minutes=25),
        latitude=12.9095,
        longitude=77.5060,
        accuracy_m=200.0,
        source_key="unit-2",
    )
    # Distant village (4 km east) must NOT cluster even with identical wording
    distant = ClusterReport(
        event_id="22222222-1111-4000-8000-000000000003",
        text="Bridge flooded near junction, stranded families need rescue and water.",
        captured_at=T0 + timedelta(minutes=10),
        latitude=12.9050,
        longitude=77.5420,
        accuracy_m=12.0,
        source_key="unit-3",
    )
    # Same place 15 hours later must NOT merge (exceeds 12h incident window)
    stale_time = ClusterReport(
        event_id="22222222-1111-4000-8000-000000000004",
        text="Bridge flooded near Kenchenahalli junction, need rescue boats and water.",
        captured_at=T0 + timedelta(hours=15),
        latitude=12.9051,
        longitude=77.5051,
        accuracy_m=12.0,
        source_key="unit-4",
    )

    res = cluster_sos_reports([coarse_a, coarse_b, distant, stale_time])
    assert len(res.clusters) == 1
    assert set(res.clusters[0].event_ids) == {coarse_a.event_id, coarse_b.event_id}
    assert set(res.singleton_event_ids) == {distant.event_id, stale_time.event_id}
    assert any("GPS uncertainty" in w or "coordinates" in str(res.clusters[0].explanation) for w in res.clusters[0].explanation) or res.clusters[0].cohesion_score >= 0.56


def test_prevents_spatial_chaining_across_overlapping_steps():
    # Chain of 5 identical flood SOS points stepped by 750 m (~3 km end-to-end diameter)
    # Anti-chaining guard (max_cluster_diameter_m = 1600 m) prevents A..E merging into 1 giant cluster
    chain = [
        ClusterReport(
            event_id=f"33333333-1111-4000-8000-00000000000{i}",
            text="Severe road flooding blocked intersection, residents need drinking water.",
            captured_at=T0 + timedelta(minutes=i * 5),
            latitude=12.9000 + i * 0.00675,  # ~750 m step north per report
            longitude=77.5100,
            accuracy_m=12.0,
            source_key=f"src-{i}",
        )
        for i in range(5)
    ]
    res = cluster_sos_reports(chain, max_cluster_diameter_m=1600.0)
    assert res.chaining_vetoes >= 1
    for c in res.clusters:
        assert c.max_diameter_m is None or c.max_diameter_m <= 1600.0


def test_shared_source_key_disclosure_and_missing_coordinates_penalty():
    # Two near-duplicate messages from the exact same source_key keep independent_source_count == 1
    dup1 = ClusterReport(
        event_id="44444444-1111-4000-8000-000000000001",
        text="Power outage and knee-deep flood at Subramanyapura ward office shelter.",
        captured_at=T0,
        zone_id="zone-subramanyapura",
        landmark="Subramanyapura ward office",
        source_key="same-phone-account",
    )
    dup2 = ClusterReport(
        event_id="44444444-1111-4000-8000-000000000002",
        text="Still flooded at Subramanyapura ward office shelter with power outage.",
        captured_at=T0 + timedelta(minutes=8),
        zone_id="zone-subramanyapura",
        landmark="Subramanyapura ward office",
        source_key="same-phone-account",
    )
    res = cluster_sos_reports([dup1, dup2])
    assert len(res.clusters) == 1
    c = res.clusters[0]
    assert c.independent_source_count == 1
    assert "coordinates" in c.missing_feature_warnings
    assert any("share a source key" in line.lower() for line in c.explanation)


def test_mass_sos_benchmark_160_reports_under_one_second():
    # Generate 160 diverse realistic reports spread across 8 hotspots (20 redundant reports per hotspot)
    reports: list[ClusterReport] = []
    for hotspot in range(8):
        base_lat = 12.900 + hotspot * 0.032  # >3.5 km between adjacent hotspots
        base_lon = 77.505 + (hotspot % 3) * 0.028
        for k in range(20):
            reports.append(
                ClusterReport(
                    event_id=f"5555{hotspot:04d}-1111-4000-8000-{k:012d}",
                    text=f"Hotspot {hotspot} community flood stranded near shelter #{hotspot}, need water and medical aid.",
                    captured_at=T0 + timedelta(minutes=k * 3),
                    latitude=base_lat + (k % 4) * 0.0005,
                    longitude=base_lon + (k % 5) * 0.0005,
                    accuracy_m=14.0,
                    people_estimate=10 + (k % 5),
                    source_key=f"witness-{hotspot}-{k}",
                )
            )
    res = cluster_sos_reports(reports)
    assert res.input_report_count == 160
    assert len(res.clusters) == 8
    assert res.elapsed_ms < 1000.0
