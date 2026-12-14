"""Rebuild the versioned synthetic classifier with Python 3.11 alone."""

import hashlib
import json
import math
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .classifier import ARTIFACT, LABELS, VERSION, features, terms, vector

SEED = 1729
DATA = Path(__file__).with_name("data")
TRAIN = DATA / "synthetic-train-v1.txt"
HELDOUT = DATA / "synthetic-heldout-v1.txt"


@dataclass(frozen=True)
class Example:
    incident: str
    labels: frozenset[str]
    text: str


def read_examples(path: Path) -> list[Example]:
    rows = []
    seen = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        incident, labels, *texts = line.split("|")
        assigned = frozenset(labels.split())
        if incident in seen or not incident or not assigned.issubset(LABELS) or not texts:
            raise ValueError(f"Bad synthetic incident {incident}")
        seen.add(incident)
        rows.extend(Example(incident, assigned, text) for text in texts)
    return rows


def check_split(train: list[Example], heldout: list[Example]) -> None:
    if {r.incident for r in train} & {r.incident for r in heldout}:
        raise ValueError("Incident leakage")
    if {tuple(terms(r.text)) for r in train} & {tuple(terms(r.text)) for r in heldout}:
        raise ValueError("Text leakage")


def fit(rows: list[Example]) -> dict:
    """Class-balanced one-vs-rest logistic regression with seeded stochastic updates."""
    rng = random.Random(SEED)
    docs = [terms(r.text) for r in rows]
    df = Counter(key for words in docs for key in sorted(set(features(words))))
    idf = {k: round(1 + math.log((len(rows) + 1) / (n + 1)), 7) for k, n in df.items()}
    examples = [(vector(words, idf), row.labels) for row, words in zip(rows, docs, strict=True)]
    weights, intercepts = {}, {}
    for label in LABELS:
        positives = sum(label in r.labels for r in rows)
        if not 0 < positives < len(rows):
            raise ValueError(f"Missing training class for {label}")
        w = dict.fromkeys(idf, 0.0)
        bias = 0.0
        for epoch in range(65):
            rng.shuffle(examples)
            rate = 0.32 / (1 + epoch / 20)
            for x, labels in examples:
                y = int(label in labels)
                score = bias + sum(w[k] * v for k, v in x.items())
                balance = len(rows) / (2 * (positives if y else len(rows) - positives))
                step = rate * balance * (y - 1 / (1 + math.exp(-score)))
                bias += step
                for key, value in x.items():
                    w[key] += step * value
            # Small L2 shrinkage once per epoch.
            for key in w:
                w[key] *= 1 - rate * .04
        weights[label] = {k: round(v, 6) for k, v in w.items()}
        intercepts[label] = round(bias, 6)
    return {"version": VERSION, "seed": SEED, "labels": list(LABELS), "synthetic": True,
            "examples": len(rows), "incidents": len({r.incident for r in rows}),
            "idf": idf, "weights": weights, "intercepts": intercepts}


def training_artifact() -> dict:
    artifact = fit(read_examples(TRAIN))
    content = TRAIN.read_text(encoding="utf-8").encode("utf-8")
    artifact["training_sha256"] = hashlib.sha256(content).hexdigest()
    return artifact


def main() -> None:
    artifact = training_artifact()
    ARTIFACT.parent.mkdir(exist_ok=True)
    ARTIFACT.write_text(json.dumps(artifact, sort_keys=True, separators=(",", ":")) + "\n",
                        encoding="utf-8", newline="\n")
    print(VERSION, artifact["examples"], "synthetic messages from", artifact["incidents"], "incidents")


if __name__ == "__main__":
    main()
