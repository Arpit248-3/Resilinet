"""Independent synthetic cases, distinct from classifier training and evaluation."""

import json
from pathlib import Path

import pytest

from intelligence.interfaces import SosAnalysis, SosInput
from intelligence.sos import analyze_sos, extract_sos


def details(text):
    result = extract_sos(SosInput(text, "en-IN"))
    assert all(text[f.start:f.end] == f.snippet for f in result.findings)
    assert 0 <= result.analysis.urgency_signal <= 1
    assert result.analysis.reasons
    return result


def finding(result, field):
    return next(f for f in result.findings if f.field == field)


def test_report_with_multiple_groups_and_needs():
    result = details("Eleven villagers stranded near the clinic. 2 children, 3 elderly. "
                     "One injured. Please send 7 bottles of water, 6 food packets and medicine. "
                     "We need shelter too. Bridge washed away. Weak phone signal.")
    assert set(result.analysis.needs) == {"food", "water", "shelter", "rescue", "medical"}
    assert result.analysis.people_estimate == 11
    assert {"medical", "road_hazard", "connectivity_loss"} <= set(result.categories)
    assert finding(result, "location").snippet == "near the clinic"
    for field, count, unit in (("children", 2, "people"), ("elderly", 3, "people"),
                               ("injury", 1, "people"), ("water", 7, "bottle"), ("food", 6, "packet")):
        q = finding(result, field).quantity
        assert (q.count, q.unit) == (count, unit)
    assert "medicine_quantity" in result.unknown_fields
    assert result.requires_review
    assert all("clinic" not in reason for reason in result.analysis.reasons)


@pytest.mark.parametrize("text", [
    "No one is injured", "Nobody was injured.", "There is no injury here.",
    "There is no flood and no rescue needed.", "No injuries or rescue needed.",
    "Flood insurance paperwork and injury prevention training.",
    "A flood of emails about the rescue movie", "Rescue drill at school",
    "The word injury is misspelled", "This is a flood simulation.",
    "I don't need an ambulance.", "Rescue is not needed.", "Not trapped.",
    "A regular day at the station", "At Rescue Road", "We have plenty of water.",
    "Road is not blocked. Network is working.", "Food and water are not required.",
    "Flood of social media posts", "Inbox flooded with mail", "Flood warning lifted",
    "The flood is over and the road is open.", "No food shortage. No water shortages.",
    "There was no medical emergency.", "No water is required.",
    "0 injured.", "Please do not send medicine", "They were already rescued.",
])
def test_no_alert_for_denials_and_unrelated_mentions(text):
    result = details(text)
    assert result.analysis.needs == ("unknown",)
    assert result.analysis.urgency_signal == 0
    assert result.categories == ()
    assert result.requires_review


def test_no_one_is_not_a_quantity():
    injury = finding(details("No one is injured"), "injury")
    assert injury.status == "denied" and injury.quantity.count is None


@pytest.mark.parametrize("text,needs", [
    ("No one is injured and two children need water", {"water"}),
    ("Not injured, but trapped. Need rescue.", {"rescue"}),
    ("No food or water.", {"food", "water"}),
    ("We have no medicine, but enough food.", {"medical"}),
    ("Please send 3 bottles of water and 5 packets of food.", {"food", "water"}),
    ("Water has run out, no rescue needed.", {"water"}),
    ("No shortage of food. But no drinking water.", {"water"}),
    ("Need medical aid but no injuries reported.", {"medical"}),
    ("Family traped. Pls send watr, medcine and fod.", {"rescue", "water", "medical", "food"}),
])
def test_local_scope_and_typos(text, needs):
    assert set(details(text).analysis.needs) == needs


def test_unknowns_and_fragments():
    result = details("We need water")
    assert result.analysis.needs == ("water",)
    assert {"water_quantity", "people_estimate", "location", "injury"} <= set(result.unknown_fields)
    assert finding(result, "water").quantity.count is None
    assert result.analysis.people_estimate is None
    near = details("Near the school")
    assert finding(near, "location").snippet == "Near the school"
    assert near.analysis.needs == ("unknown",)
    assert details("SOS!").requires_review
    assert details("").analysis.people_estimate is None
    assert extract_sos(SosInput("need water", "fr")).analysis.needs == ("unknown",)


@pytest.mark.parametrize("phrase", [
    "About 45", "2-5", "two or three", "10 to 14", "several", "roughly twelve",
    "20+", "one hundred", "1.5", "2,500", "at least five", "3 or 5",
])
def test_ambiguous_population(phrase):
    result = details(f"{phrase} people stranded")
    assert result.analysis.people_estimate is None
    assert finding(result, "people").quantity.ambiguous
    assert result.requires_review


def test_units_and_subgroups_do_not_manufacture_totals():
    result = details("3 kids, 2 elders. Need 15L water. Please bring 4 kg rice.")
    assert result.analysis.people_estimate is None
    assert finding(result, "water").quantity.unit == "litre"
    assert finding(result, "food").quantity.unit == "kg"
    assert finding(details("Send 5-9 bottles of water"), "water").quantity.ambiguous
    assert finding(details("Need water: 20 litres"), "water").quantity.count == 20
    assert details("Twenty-three residents need shelter").analysis.people_estimate == 23
    assert details("Food for 9 people needed").analysis.people_estimate == 9


def test_conflicts_retain_original_observations():
    result = details("No injuries. Two injured. 6 people here. 8 people here. We need water.")
    assert result.contradictions == ("injury", "people")
    assert result.analysis.people_estimate is None
    assert result.analysis.needs == ("water",)
    assert [f.status for f in result.findings if f.field == "injury"] == ["denied", "reported"]
    assert result.requires_review


def test_conflicting_amounts_do_not_cancel_an_undisputed_need():
    result = details("Need 5 litres of water. Actually need 7 litres of water.")
    assert result.contradictions == ("water",)
    assert result.analysis.needs == ("water",)
    assert "water_quantity" in result.unknown_fields
    assert [f.quantity.count for f in result.findings] == [5, 7]


def test_nested_groups_and_total():
    result = details("21 people in Willow Bend, including 3 children and 2 elderly people. "
                     "Need food. 7 residents are injured.")
    assert result.analysis.people_estimate is None  # Two distinct population claims.
    assert "people" in result.contradictions
    assert finding(result, "injury").quantity.count == 7
    result = details("21 people in Willow Bend including 2 elderly people. Water per person needed.")
    assert result.analysis.people_estimate == 21
    assert finding(result, "location").snippet == "in Willow Bend"
    assert details("2 residents safe. No injuries.").analysis.people_estimate is None
    assert details("4 trapped near village school").analysis.people_estimate == 4


def test_connectivity_and_road_polarity():
    result = details("Mobile signal isn't working. The bridge is not passable.")
    assert set(result.categories) == {"connectivity_loss", "road_hazard"}
    result = details("Bridge closed. Bridge reopened. Signal weak. Signal restored.")
    assert set(result.contradictions) == {"connectivity_loss", "road_hazard"}
    assert result.requires_review


def test_uncertain_statement_kept_for_review():
    result = details("Unconfirmed flood. Maybe three people injured. Rescue needed?")
    assert all(f.status == "uncertain" for f in result.findings)
    assert result.requires_review and not result.categories


def test_repository_scenario_projects_to_unchanged_contract():
    data = json.loads((Path(__file__).parents[2] / "datasets/flood-v1.json").read_text())
    expected = [(("rescue",), 4), (("water",), None), (("food",), 20)]
    for row, (needs, people) in zip(data["reports"], expected, strict=True):
        report = SosInput(row["text"], row["locale"])
        result = analyze_sos(report)
        assert type(result) is SosAnalysis
        assert result == extract_sos(report).analysis
        assert (result.needs, result.people_estimate) == (needs, people)
