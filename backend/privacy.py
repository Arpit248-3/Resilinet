"""Privacy-preserving sanitization and allowlisted report preview projections."""

from __future__ import annotations

import json
import re
from typing import Any

from backend.engine_adapter import ALLOWED_NEEDS

ALLOWED_LOCATION_STATUSES = {
    "unknown",
    "text_reported",
    "device_gps_only",
    "structured_landmark",
    "reported_and_device_location",
}

_BEARER_OR_HEX_RE = re.compile(r"\b(?:Bearer\s+\S+|[0-9a-fA-F]{32,})\b", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_COORD_PAIR_RE = re.compile(
    r"-?(?:90(?:\.0+)?|[1-8]?\d\.\d{3,})\s*°?\s*[NSns]?\s*[,;/]\s*-?(?:180(?:\.0+)?|1[0-7]\d\.\d{3,}|[1-9]?\d\.\d{3,})\s*°?\s*[EWew]?"
)
_COORD_SINGLE_RE = re.compile(r"(?<![\w.])[-+]?(?:1[0-7]\d|[1-9]?\d)\.\d{3,}(?![\w.])")
_PHONE_RE = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,5}\)[\s.-]?|\d{3,5}[\s.-])\d{3,5}(?:[\s.-]?\d{2,5})+(?!\w)|(?<!\w)\d{8,15}(?!\w)"
)
_CLINICAL_PII_RE = re.compile(
    r"\b(?:patient\s+name|dob|date\s+of\s+birth|ssn|aadhaar|pan|passport|diagnosis)\s*[:=-]?\s*[^.;]*",
    re.I,
)
_RESIDENCE_LANDMARK_RE = re.compile(
    r"\b(?:house|home|flat|apt|apartment|bungalow|villa|residence|cottage|door|plot|room|floor|quarter|chawl|tenement|h\.?\s*no\.?|d\.?\s*no\.?)\b"
    r"|\b(?:c/o|care of)\b"
    r"|'s\s+(?:house|home|flat|residence|place|room|apartment)\b"
    r"|^\s*#?\d+(?!(?:st|nd|rd|th)\b)[a-zA-Z]?(?:[/-]\d+[a-zA-Z]?)?(?:,|\s+(?:[A-Z][a-z]+|main|cross|lane|street|road|ave|avenue))\b",
    re.I,
)
_SAFE_CATEGORY_RE = re.compile(r"^[a-z0-9_ -]{1,32}$")


def sanitize_preview_text(value: str | None, *, max_length: int = 512) -> str | None:
    """Scrub coordinates, phone numbers, emails, secrets, and clinical PII from preview text."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    cleaned = _BEARER_OR_HEX_RE.sub("[secret redacted]", cleaned)
    cleaned = _EMAIL_RE.sub("[email redacted]", cleaned)
    cleaned = _COORD_PAIR_RE.sub("[coordinates redacted]", cleaned)
    cleaned = _COORD_SINGLE_RE.sub("[coordinates redacted]", cleaned)
    cleaned = _PHONE_RE.sub("[phone redacted]", cleaned)
    cleaned = _CLINICAL_PII_RE.sub("[personal detail redacted]", cleaned)
    cleaned = " ".join(cleaned.split())
    return cleaned[:max_length] if cleaned else None


def sanitize_landmark(value: str | None) -> str | None:
    """Allow coarse civic landmarks while withholding private residence addresses or contacts."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    if (
        _BEARER_OR_HEX_RE.search(cleaned)
        or _EMAIL_RE.search(cleaned)
        or _COORD_PAIR_RE.search(cleaned)
        or _COORD_SINGLE_RE.search(cleaned)
        or _PHONE_RE.search(cleaned)
        or _RESIDENCE_LANDMARK_RE.search(cleaned)
    ):
        return None
    return cleaned[:120]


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
        "reported"
        if has_coords
        else ("structured_landmark" if safe_landmark else "unavailable")
    )

    if processing_status == "completed" and active_output_json:
        try:
            data = json.loads(active_output_json)
        except ValueError:
            data = None
        if isinstance(data, dict):
            needs = [
                str(n)
                for n in (data.get("needs") or ())
                if isinstance(n, str) and n in ALLOWED_NEEDS
            ]
            categories = [
                str(c)
                for c in (data.get("categories") or ())
                if isinstance(c, str) and _SAFE_CATEGORY_RE.fullmatch(c)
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
                    san = sanitize_preview_text(raw_reason, max_length=240)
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
                and raw_people >= 0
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
            summary = sanitize_preview_text("; ".join(parts), max_length=256)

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
