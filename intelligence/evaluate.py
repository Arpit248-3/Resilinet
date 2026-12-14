"""Evaluate raw offline predictions on distinct synthetic incidents, including abstentions."""

from .classifier import LABELS, VERSION, Classifier, load_classifier
from .interfaces import SosInput
from .train import HELDOUT, TRAIN, Example, check_split, read_examples


def evaluate(model: Classifier, rows: list[Example]) -> tuple[dict[str, tuple[int, int, int]], int]:
    predictions = [model.predict(SosInput(row.text, "en")) for row in rows]
    counts = {}
    for label in LABELS:
        truth = {i for i, r in enumerate(rows) if label in r.labels}
        predicted = {i for i, p in enumerate(predictions) if label in p.labels}
        counts[label] = (len(truth & predicted), len(predicted - truth), len(truth - predicted))
    return counts, sum(p.abstention is not None for p in predictions)


def main() -> None:
    rows = read_examples(HELDOUT)
    check_split(read_examples(TRAIN), rows)
    counts, abstentions = evaluate(load_classifier(), rows)
    print(VERSION, "raw classifier on", len(rows), "synthetic held-out messages")
    print(abstentions, "abstentions (empty predictions, included in scores)")
    print("category           TP FP FN precision recall F1")
    for label, (tp, fp, fn) in counts.items():
        precision, recall = tp / max(1, tp + fp), tp / max(1, tp + fn)
        f1 = 2 * tp / max(1, 2 * tp + fp + fn)
        print(f"{label:18s} {tp:2} {fp:2} {fn:2} {precision:.3f} {recall:.3f} {f1:.3f}")


if __name__ == "__main__":
    main()
