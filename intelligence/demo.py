"""Run only on the bundled synthetic example. Do not log real report snippets."""

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from uuid import UUID

from . import fuse_evidence, review_sos
from .interfaces import EvidenceSignal, SosInput


def main() -> None:
    data = Path(__file__).resolve().parents[1] / "datasets"
    exercise = json.loads((data / "flood-v1.json").read_text(encoding="utf-8"))
    context = json.loads((data / "flood-v1-context.json").read_text(encoding="utf-8"))
    village = exercise["villages"][0]["id"]
    signals = tuple(
        EvidenceSignal(UUID(s["id"]), s["source"], datetime.fromisoformat(s["observed_at"]),
                       s["independent_source_key"], s["supports_claim"])
        for s in context["evidence_signals"] if s["village_id"] == village
    )
    fusion = fuse_evidence(signals, as_of=datetime.fromisoformat(exercise["as_of"]))
    sample = SosInput("Six people trapped near the school. Need 12 litres of water and food. "
                      "No one is injured. Bridge blocked. No signal.", "en-IN")
    review = review_sos(sample)
    print(json.dumps({
        "synthetic": True,
        "input": asdict(sample),
        "sos": asdict(review),
        "requires_review": review.requires_review,
        "separate_fixture_claim": {
            "village": exercise["villages"][0]["name"],
            "method": fusion.method,
            "as_of": exercise["as_of"],
            "assessment": asdict(fusion.assessment),
            "corroborated": fusion.corroborated,
            "contradictory": fusion.contradictory,
            "requires_review": fusion.requires_review,
        },
    }, indent=2))


if __name__ == "__main__":
    main()
