"""English SOS extraction. Snippets remain local to the detailed result."""

import re
from dataclasses import dataclass
from typing import Literal

from .interfaces import LocationStatus, Need, SosAnalysis, SosInput
from .quantities import Quantity, quantity_before_or_after, subset_people_quantity

RULE_VERSION = "sos-en-v2"
Status = Literal["reported", "denied", "uncertain", "context"]
Field = Literal[
    "people", "children", "elderly", "injury", "medical", "medicine", "food", "water",
    "shelter", "rescue", "flood", "fire", "earthquake", "landslide", "road_hazard",
    "connectivity_loss", "location", "distress",
]


@dataclass(frozen=True)
class Finding:
    field: Field
    status: Status
    snippet: str
    start: int
    end: int
    reason: str
    quantity: Quantity = Quantity()


@dataclass(frozen=True)
class SosDetails:
    analysis: SosAnalysis
    categories: tuple[str, ...]
    findings: tuple[Finding, ...]
    unknown_fields: tuple[str, ...]
    contradictions: tuple[str, ...]
    review_reasons: tuple[str, ...]
    method: str = RULE_VERSION
    limitations: str = "English rules only. A reported claim is unverified. Urgency is a heuristic."
    device_location_present: bool = False
    reported_incident_location_present: bool = False
    verified_location: bool = False
    location_status: LocationStatus = "unknown"

    @property
    def requires_review(self) -> bool:
        return bool(self.review_reasons)


# A small explicit correction map avoids unconstrained fuzzy matches on place names.
_TYPOS = {
    "watr": "water", "watter": "water", "waetr": "water", "wter": "water",
    "fod": "food", "foood": "food", "resque": "rescue", "resuce": "rescue",
    "rescure": "rescue", "rescu": "rescue", "traped": "trapped", "trappped": "trapped",
    "injurd": "injured", "injred": "injured", "injuerd": "injured", "injuried": "injured",
    "medcine": "medicine", "meds": "medicine", "medicin": "medicine", "medcal": "medical",
    "sheltr": "shelter", "shleter": "shelter", "flod": "flood", "floodd": "flood",
    "bloked": "blocked", "blokd": "blocked", "ppl": "people", "peple": "people",
    "childern": "children", "chilren": "children", "eldery": "elderly", "ned": "need",
    "nead": "need", "needd": "need", "pls": "please", "plz": "please",
}
_WORD = re.compile(r"[a-z]+")
_BREAK = re.compile(
    r"(?<!\d)\.|\.(?!\d)|[;!\n]+|\?+\s+|"
    r"\b(?:but|however|although|instead|except|yet|though)\b|"
    r"(?:(?<!\d),|,(?!\d)|\band\b)\s*(?=(?:(?:we|they|i|he|she|there|it|the|now|still|our|their)\s+)?"
    r"(?:no\b|not\b|nobody|need|require|send|please|have|has|are|is|don't|cannot|"
    r"road|bridge|signal|network|(?:water|food|medicine|medical|shelter|supplies?)\s+(?:is|are|has|have)\b|"
    r"(?:\d+|[a-z]+)\s+(?:adults?|children|kids?|elderly|people|residents?|"
    r"injured|trapped|stranded|villagers?)\b))",
    re.I,
)
_LOCATION = re.compile(
    r"\b(?:near(?:by)?|at|beside|behind|outside|opposite|by|in front of|in|on)\s+"
    r"(?!(?:need|danger|trouble|time|a hurry|the way|least|all|case|stock)\b)"
    r"(?:the\s+|a\s+)?(?:[\w'-]+\s+){0,3}?"
    r"(?:school|hospital|clinic|temple|mosque|church|station|mall|market|mill|"
    r"bridge|junction|road|lane|street|square|river(?: road)?|shelter|roof|rooftop|village(?: school)?|"
    r"stadium|camp|depot|hall|gate|tower|bank|crossing|park|office|airport)\b"
    r"|(?i:\b(?:near|at|beside|behind|outside|in|from|location:|village:|area:)\s+)"
    r"(?-i:[A-Z][a-z]+(?:[ -][A-Z][a-z]+){0,3})\b",
    re.I,
)
_PATTERNS: dict[Field, str] = {
    "people": r"people|persons?|residents?|villagers?|survivors?|individuals?|evacuees?|patients?|victims?|of us|affected people",
    "children": r"child(?:ren)?|kids?|bab(?:y|ies)|infants?|toddlers?",
    "elderly": r"elderly|elders?|senior(?:s| citizens?)?|older adults?|old (?:man|woman|men|women)",
    "injury": r"injur(?:y|ies|ed)|hurt|wounds?|wounded|bleeding|broken (?:leg|arm|bone)s?|burns?",
    "medical": r"medical(?: help| care| aid| attention| assistance| support| treatment)?|ambulances?|doctors?|nurses?|first aid|unconscious|cannot breathe|can't breathe|oxygen(?:\s+cylinders?)?|dialysis",
    "medicine": r"medicines?|medications?|insulin|antibiotics?|tablets?|painkillers?",
    "food": r"food|meals?|rations?|rice|hungry|starving|hunger|groceries|bread",
    "water": r"(?:clean |drinking |potable |safe |bottled |fresh )?water|thirsty",
    "shelter": r"shelters?|tents?|housing|homeless|displaced|place to (?:stay|sleep)|blankets?",
    "rescue": r"rescue(?:s|d)?|rescuing|trapped|stranded|marooned|stuck|evacuat(?:e|ion|ing)|drowning|cut off|boats?",
    "flood": r"flood(?:s|ed|ing|waters?)?|water (?:is |level is |levels are )?rising|rising water|submerged|inundated",
    "fire": r"fires?|burning|ablaze",
    "earthquake": r"earthquakes?|quakes?|tremors?",
    "landslide": r"landslides?|mudslides?",
    "road_hazard": r"roads?|bridges?|highways?|routes?|streets?|paths?",
    "connectivity_loss": r"(?:phone |cell |mobile |internet )?(?:signal|network|service|coverage|connection|connectivity|reception|internet|wifi|data)|offline|can't call|cannot call",
    "distress": r"sos|help|emergency",
}
_MATCHERS = [(field, re.compile(rf"\b(?:{pattern})\b")) for field, pattern in _PATTERNS.items()]
_GROUPS = {"people", "children", "elderly", "injury"}
_SUPPLIES = {"medicine", "water", "food", "shelter"}
_NEEDS: dict[str, Need] = {
    "rescue": "rescue", "injury": "medical", "medical": "medical", "medicine": "medical",
    "water": "water", "food": "food", "shelter": "shelter",
}
# Severity uses observed cues only. Repetition, source count and classifier scores play no role.
_URGENCY = {
    "rescue": .9, "injury": .85, "medical": .8, "medicine": .65, "food": .5, "water": .6,
    "shelter": .55, "flood": .7, "fire": .85, "earthquake": .8, "landslide": .8,
    "road_hazard": .45, "connectivity_loss": .3, "distress": .6,
}
_CONTEXT = re.compile(
    r"\b(?:drills?|training|rehearsal|simulation|exercise|fictional|fiction|novel|"
    r"game|film|movie|documentary|song|story|books?|articles?|news|headlines?|"
    r"presentation|lecture|lessons?|awareness|prevention|insurance|tutorial|"
    r"example|sample|test message|test alert|false alarm|fundraiser|metaphor|"
    r"preparedness|workshop|competition|tournament|match report|spelling|word|"
    r"definition|quiz|team name|yesterday's match)\b|"
    r"\bflood of (?:emails?|messages?|orders?|calls?|requests?|likes?|comments?|"
    r"social media|posts?|memories|notifications?)\b|\binbox (?:is |was )?flooded\b"
)
_UNCERTAIN = re.compile(
    r"\b(?:perhaps|maybe|might|may be|possibly|possible|unconfirmed|rumou?rs?|"
    r"apparently|not sure|unsure|unclear|if|whether|could be|suspected|reportedly)\b"
)
_REQUEST = re.compile(
    r"\b(?:need(?:s|ed|ing)?|require[sd]?|request(?:ing|ed)?|send|bring|deliver|"
    r"please|urgent(?:ly)?|short(?:age| of| on)?|lack(?:ing)?|out of|without|ran out|"
    r"run out|running out|running low|run low|critically low|depleted|exhausted|"
    r"finished|used up|empty|emptied|scarce|scarcity|gone|unavailable|missing|"
    r"insufficient|inadequate|none left|not enough|starving|hungry|thirsty|homeless|displaced)\b"
)
_SUPPLY_MODS = (
    r"(?:(?:any|more|clean|drinking|potable|fresh|bottled|dry|canned|cooked|safe|"
    r"medical|emergency|stored|extra|remaining|temporary|food|water|medicine|shelter|and|or)\s+|,\s*)*"
)
_SHORTAGE_LEFT = re.compile(
    rf"\b(?:no|without|not enough|don't have|do not have|have no|has no|out of|lack of|"
    rf"short of|short on|running low on|low on|insufficient|inadequate|scarce|scarcity of|"
    rf"almost no|hardly any|barely any|very little)\s+{_SUPPLY_MODS}$"
)
_SHORTAGE_TAIL = re.compile(
    r"\s+(?:(?:supply|supplies|stock|stocks)\s+)?"
    r"(?:(?:is|are|has|have|has been|have been|was|were)\s+)?"
    r"(?:not available|unavailable|gone|exhausted|depleted|finished|used up|empty|emptied|"
    r"scarce|insufficient|inadequate|critically low|running low|run out|ran out|running out|"
    r"not (?:enough|sufficient|adequate))\b"
)
_LOW_QUAL = re.compile(r"\b(?:only|just|little|hardly|barely|low|short|almost|scarcely|insufficient|inadequate)\b")
_SUFFICIENT_LEFT = re.compile(
    rf"\b(?:enough|sufficient|adequate|ample|plenty\s+of|surplus(?:\s+of)?|"
    rf"(?:well[- ]?)?stocked\s+with|don't\s+need|do\s+not\s+need|"
    rf"no\s+(?:immediate\s+)?need\s+for)\s+{_SUPPLY_MODS}$"
    rf"|\b(?:have|has|got|received)\s+(?:(?:sufficient|adequate|enough|ample|plenty\s+of|surplus\s+of)\s+)?{_SUPPLY_MODS}$"
)
_SUFFICIENT_TAIL = re.compile(
    r"\s+(?:(?:supply|supplies|stock|stocks)\s+)?"
    r"(?:(?:is|are|has\s+been|have\s+been|was|were|remains?)\s+)?"
    r"(?:(?:still|temporarily|currently|presently)\s+)?"
    r"(?:available|delivered|received|sufficient|adequate|enough|plentiful|"
    r"restocked|in\s+stock|stocked|okay|ok|fine|covered)"
    r"(?:\s+(?:for\s+now|currently|right\s+now|at\s+the\s+moment|at\s+present|for\s+today|so\s+far|temporarily))?\b"
)
_PARTITIVE = re.compile(
    r"(?:\bincluding|\bamong\s+(?:them|whom|these|those)|\bof\s+(?:whom|them|these|which)|"
    r"\bout\s+of\s+(?:them|whom|these|those)|,\s*with\s+(?:\d+|[a-z]+(?:-[a-z]+)?)\s+"
    r"(?:person|persons|people|residents|villagers|patients))\b"
)
_SUBSET_MEDICAL_RIGHT = re.compile(
    r"^\s+(?:also\s+)?(?:"
    r"(?:require[sd]?|need(?:s|ed|ing)?)\s+(?:urgent\s+|immediate\s+)?(?:medical(?:\s+(?:care|help|aid|assistance|attention|support|treatment))?|first\s+aid|medicine|medications?|insulin|oxygen|antibiotics?|tablets?|dialysis|ambulance|hospitalization|treatment)"
    r"|(?:is|are|was|were)\s+(?:pregnant|disabled|chronically\s+ill|bedridden|critical|diabetic|unconscious|sick)"
    r")\b"
)
_NEG = re.compile(
    r"\b(?:no(?: one|body)?|zero|none|never|neither|nor|not|without|"
    r"isn't|aren't|wasn't|weren't|didn't|don't|doesn't|dont|isnt|arent|"
    r"den(?:y|ies|ied)|free of|negative for|ruled out)\b"
)
_POST_NEG = re.compile(
    r"^\s*(?:(?:is|are|was|were|has been|have been)\s+)?(?:not (?:needed|required|"
    r"reported|confirmed|necessary)|no longer (?:needed|required)|unnecessary|"
    r"denied|ruled out|none|absent|false|cancelled|unneeded|isn't needed|aren't needed)\b"
)
_BAD_ROAD = re.compile(r"\b(?:block(?:ed|age)?|closed|collapsed?|washed (?:away|out)|"
                       r"impassable|underwater|submerged|flooded|damaged|unsafe|"
                       r"cut off|inaccessible|destroyed|debris|landslide|down)\b")
_BAD_LINK = re.compile(r"\b(?:no|low|weak|bad|poor|lost|down|gone|dead|out|unavailable|"
                       r"offline|intermittent|patchy|unreliable|disconnected|failed|"
                       r"unstable|spotty|failing|without|outage|cannot call|can't call|not working|"
                       r"not available|isn't working|isn't available)\b")


def _status(field: Field, term: str, left: str, right: str, clause: str,
            quantity: Quantity, question: bool) -> tuple[Status, str]:
    """Interpret a scoped mention before deciding whether it can raise a category."""
    tail = re.split(r",|\b(?:and|or)\b", right, maxsplit=1)[0]
    local = left + term + tail
    if _CONTEXT.search(clause) or re.match(r"\s+(?:street|lane|avenue|road|club)\b", right):
        return "context", "Training, figurative or named context"
    if field == "flood" and re.match(r"\s+(?:warning|alert|watch)\b", tail):
        return "context", "Warning alone does not confirm flooding"
    if field in {"flood", "fire", "earthquake", "landslide"} and re.match(
        r"\s+(?:is |has |was )?(?:over|ended|subsided|receded|extinguished)\b", tail
    ):
        return "denied", "Hazard reported ended"
    if field == "people" and re.match(r"\s+(?:(?:are|were|all)\s+)?(?:safe|unaffected)\b", tail):
        return "context", "Count describes people reported safe"
    if field == "distress" and term == "help" and left.endswith("medical "):
        return "context", "Part of a medical request"
    if field == "water" and (re.search(r"\b(?:rising|flood|deep|high)\s+$", left)
                             or re.match(r"\s+(?:is |levels? (?:is |are )?)?rising\b", right)):
        return "context", "Water level does not establish drinking water demand"
    if field == "shelter" and re.search(r"\b(?:at|near|inside|in|by) (?:the |a )?$", left):
        return "context", "Shelter used as a landmark"
    if field == "distress" and term == "help" and re.search(r"\b(?:can|will|to|offer)\s+$", left):
        return "context", "Offer of assistance"
    # Separate shortage from denial. "No water" reports a lack, while
    # "no water needed" denies the request.
    shortage = field in _SUPPLIES and (
        bool(_SHORTAGE_LEFT.search(left))
        or bool(_SHORTAGE_TAIL.match(tail))
        or (bool(re.search(r"\b(?:no|none|nothing|not any|zero|little)\b", left)) and bool(re.match(r"\s+(?:(?:is|are|has|have)\s+)?left\b", tail)))
        or bool(re.match(r"\s+(?:(?:is|are|has|have)\s+)?(?:none|nothing)\s+left\b", tail))
    )
    negated = bool(_NEG.search(left) or _POST_NEG.search(tail))
    if re.search(r"\b(?:no|not|without|zero)\s+(?:shortage|scarcity|lack)\s+of\s+(?:(?:any|clean|drinking|potable|fresh|bottled|dry|safe|medical|more)\s+)*$", left):
        negated = True
        shortage = False
    if re.search(r"\b(?:are|is)\s+not (?:needed|required|necessary)\b", right):
        negated = True
        shortage = False
    if re.match(r"\s+(?:(?:is|are)\s+)?(?:needed|required|necessary|requested|shortages?|scarcity)\b", tail) and _NEG.search(left):
        shortage = False
    if re.search(r"\b(?:no need|do not need|don't need|don't send|no longer need|not requesting)\b", left):
        shortage = False
    if field == "road_hazard":
        if re.search(r"\b(?:open|clear|passable|reopened|unblocked)\b", local) and not _NEG.search(local):
            return "denied", "Reported open road"
        if not _BAD_ROAD.search(local) and not re.search(r"\b(?:(?:not|isn't) (?:passable|open)|no access)\b", local):
            return "context", "Road reference without closure evidence"
        negated = bool(re.search(r"\b(?:not|never|no longer|isn't|no)\s+(?:blocked|closed|flooded|damaged|unsafe|blockage)\b", local)
                       or re.search(r"\bno\s+$", left))
    elif field == "connectivity_loss":
        if (re.search(r"\b(?:restored|back|strong|good|working|stable)\b", local)
                and not _NEG.search(local)):
            return "denied", "Reported working connection"
        if not _BAD_LINK.search(local):
            return "context", "Connectivity mentioned without an outage"
        negated = bool(re.search(r"\b(?:not|never|no longer)\s+(?:weak|down|lost|offline)\b", local))
    elif field == "rescue" and (term == "rescued" or re.search(r"\b(?:already|successfully)\s+$", left)):
        return "context", "Completed rescue or status update"
    elif field == "rescue" and re.match(r"\s+(?:team|workers?|dogs?)\b", right) and not _REQUEST.search(clause):
        return "context", "Rescue personnel or animals mentioned without a request"
    elif field in _SUPPLIES | {"medical"} and (
        bool(_SUFFICIENT_LEFT.search(left))
        or bool(_SUFFICIENT_TAIL.match(tail))
    ) and not shortage and not _LOW_QUAL.search(local) and not _UNCERTAIN.search(clause) and not question:
        return "denied", "Supply reported sufficient or present"
    elif shortage and not _POST_NEG.search(tail):
        negated = False
    if quantity.count == 0 or (negated and not _UNCERTAIN.search(clause)):
        return "denied", "Explicit negation or zero count"
    if _UNCERTAIN.search(clause) or question:
        return "uncertain", "Conditional, question or unconfirmed wording"
    if field in _SUPPLIES | {"medical"} and not (
        shortage or _REQUEST.search(clause) or term in {"unconscious", "cannot breathe", "can't breathe"}
    ):
        return "uncertain", "Resource mentioned without an explicit request or shortage"
    if term in {"rescue", "rescues", "boat", "boats", "evacuation", "help", "emergency"} and not (
        _REQUEST.search(clause) or re.search(r"\b(?:me|us|them|now|sos|stuck|trapped)\b", clause)
        or clause == term
    ):
        return "uncertain", "No clear request or current distress"
    return "reported", "Explicit shortage" if shortage else "Direct report or request"


def _extract(text: str) -> tuple[list[Finding], set[str], set[int]]:
    findings: list[Finding] = []
    flags: set[str] = set()
    subset_people_indices: set[int] = set()
    start = 0
    for boundary in [*_BREAK.finditer(text), None]:
        end = boundary.start() if boundary else len(text)
        raw = text[start:end].strip()
        pos = start + len(text[start:end]) - len(text[start:end].lstrip())
        start = boundary.end() if boundary else len(text)
        if not raw:
            continue
        question = text[end:end + 1] == "?" or raw.endswith("?")
        clause = " ".join(raw.lower().replace("’", "'").strip("?").split())
        fixed = _WORD.sub(lambda m: _TYPOS.get(m[0], m[0]), clause)
        if fixed != clause:
            flags.add("Spelling correction used")
        for place in _LOCATION.finditer(raw):
            findings.append(Finding("location", "reported", place[0], pos + place.start(),
                                    pos + place.end(), "Verbatim reference only"))
        for field, pattern in _MATCHERS:
            for match in pattern.finditer(fixed):
                left, right = fixed[:match.start()], fixed[match.end():]
                if field == "people" and re.search(r"\b(?:elderly|senior|older|per|each)\s+$", left):
                    continue  # A subgroup is not a second overall headcount.
                quantity = Quantity()
                if field in _GROUPS | _SUPPLIES | {"medical", "rescue"}:
                    before = left
                    if field == "injury":
                        before = re.sub(r"\b(?:people|villagers|residents|children|kids|persons)"
                                        r"\s+(?:(?:are|were)\s+)?$", "", left)
                    quantity = quantity_before_or_after(
                        before, right, people=field in _GROUPS or match[0] in {"trapped", "stranded"}
                    )
                    if field in {"medical", "medicine"} and quantity.count is None and not quantity.ambiguous:
                        quantity = subset_people_quantity(left)
                    if re.search(r"\bno one (?:is |was |has been )?$", left):
                        quantity = Quantity()
                    if quantity.count and not quantity.unit and match[0] in {
                        "tents", "tent", "meals", "meal", "boats", "boat", "tablets", "tablet",
                        "blankets", "blanket", "ambulance", "ambulances",
                    }:
                        quantity = Quantity(quantity.count, match[0].removesuffix("s"))
                status, reason = _status(field, match[0], left, right, fixed, quantity, question)
                if status == "uncertain":
                    flags.add(f"Check uncertain {field}")
                if quantity.ambiguous and status != "context":
                    flags.add(f"Check ambiguous {field} count")
                if field == "people" and status == "reported" and (
                    _PARTITIVE.search(left) or _SUBSET_MEDICAL_RIGHT.match(right)
                ):
                    subset_people_indices.add(len(findings))
                findings.append(Finding(field, status, raw, pos, pos + len(raw), reason, quantity))
    return findings, flags, subset_people_indices


def _resolve_people(
    findings: list[Finding],
    subset_people_indices: set[int],
    asserted: set[str],
    conflicts: set[str],
    flags: set[str],
) -> int | None:
    """Resolve total affected headcount separately from vulnerable and medical subsets without summing."""
    general_people = [
        f for idx, f in enumerate(findings)
        if f.status == "reported" and f.field == "people" and idx not in subset_people_indices
    ]
    subset_people = [
        f for idx, f in enumerate(findings)
        if f.status == "reported" and f.field == "people" and idx in subset_people_indices
    ]
    general_counts = {f.quantity.count for f in general_people if f.quantity.count is not None}
    rescue_counts = [
        f.quantity.count for f in findings
        if f.status == "reported" and f.field == "rescue" and f.quantity.unit == "people"
        and f.quantity.count is not None
    ]
    if not general_people and "rescue" in asserted and "rescue" not in conflicts and len(set(rescue_counts)) == 1:
        general_counts = {rescue_counts[0]}
    subset_counts = {f.quantity.count for f in subset_people if f.quantity.count is not None}
    subgroup_counts = {
        f.quantity.count for f in findings
        if f.status == "reported" and f.field in {"children", "elderly", "injury", "medical", "medicine"}
        and f.quantity.count is not None and f.quantity.unit == "people"
    }

    if len(general_counts) > 1:
        conflicts.add("people")
    if len(general_counts) == 1 and any(f.quantity.ambiguous for f in general_people):
        conflicts.add("people")
    if len(general_counts) == 1:
        total = next(iter(general_counts))
        if any(sub > total for sub in subset_counts | subgroup_counts):
            conflicts.add("people")

    if "people" in conflicts or any(f.quantity.ambiguous for f in general_people):
        return None
    if len(general_counts) == 1:
        return next(iter(general_counts))
    if not general_people and len(subset_counts) == 1 and not any(f.quantity.ambiguous for f in subset_people):
        candidate = next(iter(subset_counts))
        if any(sub > candidate for sub in subgroup_counts):
            return None
        return candidate
    if not general_people and len(subset_counts) > 1:
        flags.add("Multiple subgroup counts without total population estimate")
        return None
    return None


def _assess_location_context(
    report: SosInput,
    positive: set[str],
    categories: tuple[str, ...],
    missing: set[str],
    flags: set[str],
    reasons: list[str],
) -> tuple[bool, bool, bool, LocationStatus]:
    """Distinguish handset telemetry from reported incident location and verified truth."""
    loc = report.structured_location
    has_coords = bool(loc and loc.coordinates_present)
    has_landmark = bool(loc and loc.landmark)
    has_text_loc = "location" in positive
    verified = bool(loc and loc.verified)

    device_present = bool(loc and has_coords and loc.source in {"gps", "network"})
    manual_pin = bool(loc and has_coords and loc.source == "manual")
    incident_reported = has_text_loc or has_landmark or manual_pin

    if not incident_reported and not device_present:
        if categories:
            flags.add("Confirm location with the reporting channel")
        return False, False, verified, "unknown"

    missing.discard("location")
    if device_present and not incident_reported:
        missing.add("reported_incident_location")
        acc = f" (±{round(loc.accuracy_m)} m)" if loc and loc.accuracy_m is not None else ""
        flags.add(f"Device GPS{acc} attached without incident description; confirm emergency site")
        reasons.append(f"Device {loc.source} coordinates attached{acc}; handset location does not prove incident location")
        status: LocationStatus = "device_gps_only"
    elif device_present and incident_reported:
        acc = f" (±{round(loc.accuracy_m)} m)" if loc and loc.accuracy_m is not None else ""
        if categories:
            flags.add("Device location and reported site unverified; confirm incident location independently")
        if loc and loc.accuracy_m is not None and loc.accuracy_m > 100:
            flags.add(f"Low GPS precision (±{round(loc.accuracy_m)} m); verify incident site")
        reasons.append(f"Reported landmark/text location with device {loc.source} metadata{acc} (unverified)")
        status = "reported_and_device_location"
    elif has_landmark or manual_pin:
        if categories:
            flags.add("Structured landmark unverified; verify incident site independently")
        reasons.append("Structured incident location metadata attached (unverified)")
        status = "structured_landmark"
    else:
        status = "text_reported"

    return device_present, incident_reported, verified, status


def extract_sos(report: SosInput) -> SosDetails:
    """Return local details and an exact projection into the shared v1 port."""
    if len(report.text) > 4000:
        raise ValueError("Report exceeds the v1 size limit")
    if report.locale.lower().split("-")[0] != "en":
        findings, flags, subset_people_indices = [], {"Unsupported locale"}, set()
    else:
        findings, flags, subset_people_indices = _extract(report.text)
    reported = [f for f in findings if f.status == "reported"]
    positive = {f.field for f in reported}
    denied = {f.field for f in findings if f.status == "denied"}
    disputed = positive & denied
    conflicts = disputed.copy()
    for field in positive:
        if field == "people":
            continue
        counts = {(f.quantity.count, f.quantity.unit) for f in reported
                  if f.field == field and f.quantity.count is not None}
        if len(counts) > 1:
            conflicts.add(field)
    # Quantity conflicts do not invalidate an otherwise undisputed need.
    asserted = positive - disputed
    estimate = _resolve_people(findings, subset_people_indices, asserted, conflicts, flags)
    if conflicts:
        flags.add("Conflicting observations or counts for " + ", ".join(sorted(conflicts)))
    categories = tuple(sorted({_NEEDS.get(f, f) for f in asserted if f in _URGENCY}))
    needs = tuple(dict.fromkeys(need for field, need in _NEEDS.items() if field in asserted))
    urgency = max((_URGENCY.get(field, 0.0) for field in asserted), default=0.0)
    missing = (set(_PATTERNS) | {"location"}) - positive - denied
    if estimate is None:
        missing.add("people_estimate")
    for f in reported:
        if f.field in _SUPPLIES | {"injury", "children", "elderly"} and f.quantity.count is None:
            missing.add(f.field + "_quantity")
    missing.update(disputed)
    missing.update(field + "_quantity" for field in conflicts - disputed if field != "people")
    reasons = [f"Reported {field} (urgency cue {_URGENCY[field]:.2f})"
               for field in sorted(asserted & _URGENCY.keys())]
    if not categories:
        flags.add("No confirmed emergency category in text")
    device_loc, reported_loc, verified_loc, loc_status = _assess_location_context(
        report, positive, categories, missing, flags, reasons
    )
    if urgency >= .8:
        flags.add("High urgency cue requires human verification")
    if denied:
        reasons.append("Denied or absent indicators: " + ", ".join(sorted(denied)))
    if estimate is not None:
        reasons.append("Explicit headcount attached to a population term")
    reasons.extend(sorted(flags))
    reasons.append("English rules v2. Maximum cue only. No calibrated severity estimate.")
    analysis = SosAnalysis(needs or ("unknown",), urgency, estimate, tuple(reasons))
    return SosDetails(
        analysis,
        categories,
        tuple(findings),
        tuple(sorted(missing)),
        tuple(sorted(conflicts)),
        tuple(sorted(flags)),
        device_location_present=device_loc,
        reported_incident_location_present=reported_loc,
        verified_location=verified_loc,
        location_status=loc_status,
    )


def analyze_sos(report: SosInput) -> SosAnalysis:
    return extract_sos(report).analysis
