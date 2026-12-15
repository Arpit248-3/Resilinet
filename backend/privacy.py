"""Privacy-preserving sanitization and allowlisted report preview projections."""

from __future__ import annotations

import json
from typing import Any

from backend.engine_adapter import ALLOWED_NEEDS

ALLOWED_LOCATION_STATUSES = {
    "unknown",
    "text_reported",
    "device_gps_only",
    "structured_landmark",
    "reported_and_device_location",
}

# Never echo model explanations or untrusted free text in aggregate previews.
_PUBLIC_LANDMARKS = {
    name.casefold(): name
    for name in (
        "Willow Bend",
        "Mill Bank",
        "Reed Crossing",
        "North School",
        "Canal Bridge",
        "Willow Bend School",
        "Relief Camp South",
    )
}
_CATEGORIES = ALLOWED_NEEDS | {
    "earthquake",
    "fire",
    "flood",
    "landslide",
    "road_hazard",
    "connectivity_loss",
    "distress",
}
_REVIEW_SIGNALS = {
    "Device GPS": "Device location only. Confirm the emergency site.",
    "Device location and reported": "Device location and reported site unverified. Verify the site.",
    "Low GPS precision": "Location accuracy needs review",
    "High urgency": "High urgency cue requires human verification",
    "Insufficient fresh": "Insufficient fresh independent corroboration",
    "Conflicting": "Conflicting observations need review",
    "Contradictory": "Contradictory observations retained",
    "Structured landmark": "Landmark requires independent verification",
    "Attached GPS fix": "Stale device location",
    "Location timestamp": "Check the location timestamp",
    "Check uncertain": "Check uncertain details",
    "Confirm location": "Confirm location with the reporting channel",
}


def sanitize_landmark(value: str | None) -> str | None:
    """Release only known civic labels. Other names require local approval."""
    if not isinstance(value, str):
        return None
    return _PUBLIC_LANDMARKS.get(" ".join(value.split()).casefold())


def build_report_preview(
    *,
    processing_status: str | None,
    active_output_json: str | None,
    emergency_review_col: int | None,
    requires_review_col: int | None,
    landmark: str | None,
    has_coords: bool,
) -> dict[str, Any]:
    """Derive an allowlisted, fail-honest coordinator preview from the latest active assessment."""
    safe_landmark = sanitize_landmark(landmark)
    fallback_loc = (
        "reported" if has_coords else ("structured_landmark" if safe_landmark else "unavailable")
    )

    if processing_status == "completed" and active_output_json:
        try:
            data = json.loads(active_output_json)
        except ValueError:
            data = None
        if (
            isinstance(data, dict)
            and all(
                isinstance(data.get(key, []), list)
                for key in ("needs", "categories", "review_reasons")
            )
            and isinstance(data.get("location_status", ""), str)
        ):
            needs = [
                str(n)
                for n in (data.get("needs") or ())
                if isinstance(n, str) and n in ALLOWED_NEEDS
            ]
            categories = [
                str(c)
                for c in (data.get("categories") or ())
                if isinstance(c, str) and c in _CATEGORIES
            ]
            if "emergency_review" in data and isinstance(data["emergency_review"], bool):
                emerg = data["emergency_review"]
            elif emergency_review_col is not None:
                emerg = bool(emergency_review_col)
            else:
                emerg = None
            if "requires_review" in data and isinstance(data["requires_review"], bool):
                req_rev = data["requires_review"]
            elif requires_review_col is not None:
                req_rev = bool(requires_review_col)
            else:
                req_rev = None

            reasons: list[str] = []
            for raw_reason in data.get("review_reasons") or ():
                if isinstance(raw_reason, str):
                    san = next(
                        (
                            label
                            for prefix, label in _REVIEW_SIGNALS.items()
                            if raw_reason.startswith(prefix)
                        ),
                        "Additional assessment review needed",
                    )
                    if san and san not in reasons:
                        reasons.append(san)

            raw_loc_status = data.get("location_status")
            loc_status = (
                raw_loc_status if raw_loc_status in ALLOWED_LOCATION_STATUSES else fallback_loc
            )
            raw_people = data.get("people_estimate")
            people_est = (
                raw_people
                if isinstance(raw_people, int)
                and not isinstance(raw_people, bool)
                and 0 <= raw_people <= 10_000_000
                else None
            )

            non_unknown_needs = [n for n in needs if n != "unknown"]
            parts = [
                f"Needs: {', '.join(non_unknown_needs)}"
                if non_unknown_needs
                else "Needs: unconfirmed"
            ]
            extra_cats = [c for c in categories if c not in non_unknown_needs]
            if extra_cats:
                parts.append(f"Signals: {', '.join(extra_cats)}")
            if people_est is not None:
                parts.append(f"Estimated people: {people_est}")
            if emerg:
                parts.append("Emergency review flagged")
            elif req_rev:
                parts.append("Human review required")
            if loc_status == "device_gps_only":
                parts.append("Device GPS only (incident site unconfirmed)")
            elif loc_status == "unknown":
                parts.append("Location unconfirmed")
            summary = "; ".join(parts)[:256]

            return {
                "assessment_status": "available",
                "summary": summary,
                "needs": needs or None,
                "categories": categories or None,
                "requires_review": req_rev,
                "emergency_review": emerg,
                "review_reasons": reasons or None,
                "landmark": safe_landmark,
                "location_status": loc_status,
            }
        # Corrupted assessment payload is treated explicitly as failed rather than fabricated.
        return {
            "assessment_status": "failed",
            "summary": None,
            "needs": None,
            "categories": None,
            "requires_review": None,
            "emergency_review": None,
            "review_reasons": None,
            "landmark": safe_landmark,
            "location_status": fallback_loc,
        }

    assessment_state = (
        "failed"
        if processing_status in ("retryable_failure", "manual_review")
        else ("pending" if processing_status in ("pending", "processing") else "unavailable")
    )
    return {
        "assessment_status": assessment_state,
        "summary": None,
        "needs": None,
        "categories": None,
        "requires_review": None,
        "emergency_review": None,
        "review_reasons": None,
        "landmark": safe_landmark,
        "location_status": fallback_loc,
    }
