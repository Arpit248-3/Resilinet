import inspect
import json
from dataclasses import asdict, replace

import pytest

from intelligence import LocalIntelligence, review_sos
from intelligence.classifier import ARTIFACT, LABELS, MIN_MARGIN, VERSION, load_classifier
from intelligence.evaluate import evaluate
from intelligence.interfaces import Intelligence, SosInput
from intelligence.train import HELDOUT, TRAIN, check_split, read_examples, training_artifact


def test_reproducible_training_matches_checked_in_artifact():
    saved = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    assert saved["synthetic"] and saved["version"] == VERSION
    assert saved == training_artifact()


def test_disjoint_incidents_and_text():
    train, heldout = read_examples(TRAIN), read_examples(HELDOUT)
    check_split(train, heldout)
    assert len({r.incident for r in train}) < len(train)
    assert all(any(label in row.labels for row in heldout) for label in LABELS)
    with pytest.raises(ValueError, match="Incident"):
        check_split(train, [replace(heldout[0], incident=train[0].incident)])
    with pytest.raises(ValueError, match="Text"):
        check_split(train, [replace(heldout[0], text=train[0].text.upper() + "!")])


def test_only_training_vocabulary():
    from intelligence.classifier import features, terms
    train_terms = {k for r in read_examples(TRAIN) for k in features(terms(r.text))}
    assert set(load_classifier().idf) == train_terms


def test_raw_multilabel_prediction_and_unseen_input():
    classifier = load_classifier()
    report = SosInput("Need food and water", "en-IN")
    result = classifier.predict(report)
    assert set(result.labels) == {"food", "water"}
    assert all(dict(result.margins)[label] >= MIN_MARGIN for label in result.labels)
    for message in ("", "xxy qqzz", "rescue", "The museum exhibit closes"):
        assert classifier.predict(SosInput(message, "en")).abstention
    assert classifier.predict(SosInput(report.text, "es")).abstention


def test_evaluation_counts_all_positives_even_on_abstention():
    cases = read_examples(HELDOUT)
    counts, abstained = evaluate(load_classifier(), cases)
    assert 0 < abstained < len(cases)
    for label, (tp, fp, fn) in counts.items():
        assert tp + fn == sum(label in row.labels for row in cases)
        assert tp + fp <= len(cases) - abstained
    counts, abstained = evaluate(load_classifier(), [replace(cases[0], text="zqx")])
    assert abstained == 1 and counts["rescue"] == (0, 0, 1)


@pytest.mark.parametrize("text", [
    "No one is injured", "No flood here", "The rescue drill is over",
    "No food required", "Rescue needed? Maybe.", "Not trapped. They are trapped.",
])
def test_review_abstains_on_denied_ambiguity_or_context(text):
    result = review_sos(SosInput(text, "en"))
    assert not result.prediction.labels and result.prediction.abstention
    assert result.requires_review
    assert result.extraction.analysis.needs == ("unknown",)


def test_classifier_cannot_overwrite_an_extraction(monkeypatch):
    from intelligence import classifier

    class DisagreeingModel:
        def predict(self, report):
            return classifier.Prediction(("rescue",), (("rescue", 7.0),), 1.0, None)

    monkeypatch.setattr(classifier, "load_classifier", DisagreeingModel)
    result = review_sos(SosInput("Need water at the clinic", "en"))
    assert result.extraction.analysis.needs == ("water",)
    assert result.requires_review
    assert any("differ" in r for r in result.review_reasons)


def test_existing_port_signatures_and_model_independence(monkeypatch):
    from intelligence import classifier
    engine: Intelligence = LocalIntelligence()
    for name in ("analyze_sos", "assess_evidence"):
        assert inspect.signature(getattr(LocalIntelligence, name)) == inspect.signature(getattr(Intelligence, name))
    monkeypatch.setattr(classifier, "load_classifier", lambda: pytest.fail("unexpected model access"))
    result = engine.analyze_sos(SosInput("Two people need water near the railway depot", "en"))
    assert result.needs == ("water",)
    assert set(asdict(result)) == {"needs", "urgency_signal", "people_estimate", "reasons"}
