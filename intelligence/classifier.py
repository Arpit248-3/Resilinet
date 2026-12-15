"""Offline TF-IDF and one linear decision function per category. No network or pickle."""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .interfaces import SosInput
from .sos import SosDetails, extract_sos

LABELS = ("rescue", "medical", "water", "food", "shelter", "flood", "road_hazard", "connectivity_loss")
VERSION = "synthetic-en-tfidf-v1"
ARTIFACT = Path(__file__).with_name("models") / f"{VERSION}.json"
MIN_MARGIN = 0.4
MIN_COVERAGE = 0.4


def terms(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def features(words: list[str]) -> list[str]:
    return words + [a + " " + b for a, b in zip(words, words[1:], strict=False)]


def vector(words: list[str], idf: dict[str, float]) -> dict[str, float]:
    values = {k: (1 + math.log(n)) * idf[k] * (.45 if " " in k else 1)
              for k, n in Counter(features(words)).items() if k in idf}
    norm = math.sqrt(sum(x * x for x in values.values()))
    return {k: v / norm for k, v in values.items()} if norm else {}


@dataclass(frozen=True)
class Prediction:
    labels: tuple[str, ...]
    margins: tuple[tuple[str, float], ...]
    coverage: float | None
    abstention: str | None
    method: str = VERSION
    limitations: str = "Raw linear margins trained on synthetic English messages. Uncalibrated."


@dataclass(frozen=True)
class Classifier:
    idf: dict[str, float]
    weights: dict[str, dict[str, float]]
    intercepts: dict[str, float]

    def predict(self, report: SosInput) -> Prediction:
        words = terms(report.text)
        coverage = sum(w in self.idf for w in words) / max(1, len(words))
        if report.locale.lower().split("-")[0] != "en":
            return Prediction((), (), coverage, "Unsupported locale")
        if coverage < MIN_COVERAGE or len(words) < 2:
            return Prediction((), (), coverage, "Too little vocabulary support")
        x = vector(words, self.idf)
        margins = tuple((label, self.intercepts[label] +
                         sum(self.weights[label][k] * v for k, v in x.items())) for label in LABELS)
        labels = tuple(label for label, score in margins if score >= MIN_MARGIN)
        return Prediction(labels, margins, coverage, None if labels else "No strong positive margin")


@lru_cache(maxsize=1)
def load_classifier() -> Classifier:
    artifact = json.loads(ARTIFACT.read_text(encoding="utf-8"))
    if artifact["version"] != VERSION or artifact["labels"] != list(LABELS):
        raise ValueError("Unexpected classifier version or labels")
    return Classifier(artifact["idf"], artifact["weights"], artifact["intercepts"])


@dataclass(frozen=True)
class Review:
    extraction: SosDetails
    prediction: Prediction
    review_reasons: tuple[str, ...]

    @property
    def requires_review(self) -> bool:
        return bool(self.review_reasons)


def review_sos(report: SosInput) -> Review:
    """Run a second opinion. Never turn model-only predictions into operational facts."""
    result = extract_sos(report)
    reasons = list(result.review_reasons)
    if (result.contradictions or any(f.status in {"denied", "uncertain"} for f in result.findings)
            or not result.categories and result.findings):
        prediction = Prediction((), (), None, "Context, denial or ambiguity requires rule review")
    else:
        prediction = load_classifier().predict(report)
    if prediction.abstention:
        reasons.append(prediction.abstention)
    elif set(prediction.labels) != set(result.categories):
        reasons.append("Model and extraction categories differ")
    return Review(result, prediction, tuple(reasons))
