"""English SOS extraction. Snippets remain local to the detailed result."""

import re
from dataclasses import dataclass
from typing import Literal

from .interfaces import Need, SosAnalysis, SosInput
from .quantities import Quantity, quantity_before_or_after

RULE_VERSION = "sos-en-v1"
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
    r"\b(?:but|however|although|instead|except|yet)\b|"
    r"(?:(?<!\d),|,(?!\d)|\band\b)\s*(?=(?:(?:we|they|i|he|she|there|it|the|now|still)\s+)?"
    r"(?:no\b|not\b|nobody|need|require|send|please|have|has|are|is|don't|cannot|"
    r"road|bridge|signal|network|water is|food is|"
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
    "medical": r"medical(?: help| care| aid| attention)?|ambulances?|doctors?|nurses?|first aid|unconscious|cannot breathe|can't breathe",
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
    r"please|urgent(?:ly)?|short(?:age)?|lack(?:ing)?|out of|without|ran out|"
    r"run out|running out|depleted|gone|unavailable|missing|insufficient|"
    r"none left|not enough|starving|hungry|thirsty|homeless|displaced)\b"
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
        re.search(r"\b(?:no|without|not enough|don't have|do not have|have no|out of|lack of)"
                  r"(?: (?:any|more|clean|drinking|food|water|medicine|shelter|and|or)|,)*\s*$", left)
        or re.match(r"\s+(?:(?:is|are|has|have)\s+)?(?:not available|unavailable|gone|run out|depleted|left)\b", tail)
    )
    negated = bool(_NEG.search(left) or _POST_NEG.search(tail))
    if re.search(r"\b(?:are|is)\s+not (?:needed|required|necessary)\b", right):
        negated = True
        shortage = False
    if re.match(r"\s+(?:(?:is|are)\s+)?(?:needed|required|necessary|requested|shortages?)\b", tail) and _NEG.search(left):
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
        re.search(r"\b(?:enough|surplus|plenty of|have|received|got)\s+$", left)
        or re.match(r"\s+(?:(?:is|has been|was)\s+)?(?:available|delivered|received|sufficient|restocked)\b", tail)
    ) and not shortage:
        return "denied", "Supply reported present or delivered"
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


def _extract(text: str) -> tuple[list[Finding], set[str]]:
    findings: list[Finding] = []
    flags: set[str] = set()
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
                findings.append(Finding(field, status, raw, pos, pos + len(raw), reason, quantity))
    return findings, flags


def extract_sos(report: SosInput) -> SosDetails:
    """Return local details and an exact projection into the shared v1 port."""
    if len(report.text) > 4000:
        raise ValueError("Report exceeds the v1 size limit")
    if report.locale.lower().split("-")[0] != "en":
        findings, flags = [], {"Unsupported locale"}
    else:
        findings, flags = _extract(report.text)
    reported = [f for f in findings if f.status == "reported"]
    positive = {f.field for f in reported}
    denied = {f.field for f in findings if f.status == "denied"}
    disputed = positive & denied
    conflicts = disputed.copy()
    for field in positive:
        counts = {(f.quantity.count, f.quantity.unit) for f in reported
                  if f.field == field and f.quantity.count is not None}
        if len(counts) > 1:
            conflicts.add(field)
    if conflicts:
        flags.add("Conflicting observations or counts for " + ", ".join(sorted(conflicts)))
    # Quantity conflicts do not invalidate an otherwise undisputed need.
    asserted = positive - disputed
    people = [f.quantity.count for f in reported if f.field == "people"]
    if not people and "rescue" in asserted and "rescue" not in conflicts:
        people = [f.quantity.count for f in reported
                  if f.field == "rescue" and f.quantity.unit == "people"]
    estimate = people[0] if people and "people" not in conflicts and len(set(people)) == 1 else None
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
    if not categories:
        flags.add("No confirmed emergency category in text")
    elif "location" not in positive:
        flags.add("Confirm location with the reporting channel")
    if urgency >= .8:
        flags.add("High urgency cue requires human verification")
    reasons = [f"Reported {field} (urgency cue {_URGENCY[field]:.2f})"
               for field in sorted(asserted & _URGENCY.keys())]
    if denied:
        reasons.append("Denied or absent indicators: " + ", ".join(sorted(denied)))
    if estimate is not None:
        reasons.append("Explicit headcount attached to a population term")
    reasons.extend(sorted(flags))
    reasons.append("English rules v1. Maximum cue only. No calibrated severity estimate.")
    analysis = SosAnalysis(needs or ("unknown",), urgency, estimate, tuple(reasons))
    return SosDetails(analysis, categories, tuple(findings), tuple(sorted(missing)),
                      tuple(sorted(conflicts)), tuple(sorted(flags)))


def analyze_sos(report: SosInput) -> SosAnalysis:
    return extract_sos(report).analysis
