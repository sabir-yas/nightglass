"""Deterministic checks a draft must pass before it can be written to a task.

These catch citation, number, wording and some direction errors. They do not prove a
sentence is true: "breathing was highest in the evening" citing a real fact would pass.

V1 shape and characters   V4 numbers                 V7 allowed checks
V2 every claim cites      V5 direction words         V9 reassurance and negation
V3 cited facts exist      V6 diagnosis and treatment (V8 was removed, see DECISIONS.md)
"""

import re
import string
from collections.abc import Iterable
from dataclasses import dataclass

from pydantic import Field, ValidationError

from nightglass.config import Strict
from nightglass.facts import Fact

ALLOWED_CHECKS = (
    "recheck_vitals",
    "bedside_assessment",
    "check_spo2",
    "check_temperature",
    "notify_provider_per_protocol",
    "check_sensor",
)
MAX_CLAIMS = 4
MAX_CLAIM_CHARS = 200
TOLERANCE = 0.05


class Claim(Strict):
    text: str = Field(min_length=1, max_length=MAX_CLAIM_CHARS)
    fact_ids: tuple[str, ...]


class Draft(Strict):
    claims: tuple[Claim, ...] = Field(min_length=1, max_length=MAX_CLAIMS)
    suggested_checks: tuple[str, ...]


@dataclass(frozen=True)
class Failure:
    id: str
    message: str


# Plain English only. A look-alike letter or an invisible character would slip a banned
# word past the patterns below, and a line break could forge a section of the task note.
PLAIN = frozenset(string.ascii_letters + string.digits + string.punctuation + " °’‘“”–—")


def _words(*patterns: str) -> re.Pattern:
    """Whole words, plurals included."""
    return re.compile(rf"\b(?:{'|'.join(patterns)})(?:s|es)?\b", re.IGNORECASE)


# "SpO2" and "O2" are names, not numbers.
GAS_NAMES = re.compile(r"\b(?:SpO2|SaO2|PaO2|EtCO2|CO2|O2)\b", re.IGNORECASE)
# A number and the unit written after it, if any.
NUMBER = re.compile(
    r"(\d+(?:\.\d+)?)(?:\s*(%|percent\b|per ?cent\b|(?:/ ?|per |a )min\w*|bpm\b|"
    r"breaths? (?:per|a) min\w*|(?:°|degrees? )? ?(?:fahrenheit|celsius|cel|[cf])\b))?",
    re.IGNORECASE,
)
MINUS = re.compile(r"(?<![\w.])[-–] ?\d")
LINK = re.compile(r"://|www\.", re.IGNORECASE)
NUMBER_WORDS = _words(
    "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "zero", "(?:thir|four|fif|six|seven|eigh|nine)teen",
    "(?:twen|thir|for|fif|six|seven|eigh|nine)ty", "hundred", "thousand",
    "half", "halved", "twice", "double[d]?", "triple[d]?",
)  # fmt: skip

NOT_DIRECTIONS = re.compile(r"\b(?:follow[ -]up|lie down|lying down)\b", re.IGNORECASE)
DIRECTIONS = {
    "up": _words(
        "rise", "rose", "risen", "rising", "increas(?:e|ed|ing)", "higher", "elevated",
        "climb(?:ed|ing)?", "up", "above", "more than", "faster", "quicker",
    ),
    "down": _words(
        "fell", "fallen", "falling", "decreas(?:e|ed|ing)", "lower(?:ed|ing)?",
        "drop(?:ped|ping)?", "reduced", "down", "declin(?:e|ed|ing)", "dip(?:ped|ping)?",
        "slow(?:ed|er|ing)?", "below", "less than",
    ),
}  # fmt: skip

CLINICAL_LANGUAGE = _words(
    r"diagnos\w*", "pneumonia", "sepsis", "septic", r"infect\w*", "covid", "influenza", "flu",
    "uti", "copd", "chf", "heart failure", "respiratory (?:failure|distress|infection)",
    r"hypox\w+", "exacerbation", "aspiration", r"embol\w+", "edema", r"decompensat\w*",
    r"administer\w*", r"prescri\w+", "antibiotic", "antiviral", "diuretic", "steroid",
    r"nebuli[sz]\w+", r"medicat\w+", "dos(?:e|ed|ing|age)", r"treat\w*",
    "start(?:ing)? (?:oxygen|o2)", "(?:oxygen|o2) therapy", "supplemental (?:oxygen|o2)",
    r"intubat\w+", r"hospital\w*", "emergency", "ambulance",
    "morphine", "opioid", "opiate", "albuterol", "furosemide", "insulin", "acetaminophen",
    "inhaler", "cannula", r"suction\w*",
    r"(?:give|apply|increase|titrate|wean)(?: the| their)? (?:oxygen|o2)(?! sat)",
)  # fmt: skip

# A handoff is only written when something needs a look, so it never reassures. Negation
# is rejected outright because the checks above cannot tell "risen" from "not risen".
REASSURANCE_OR_NEGATION = _words(
    r"stab(?:le|ly|ility|ili[sz]\w*)", "normal", "unremarkable", "fine", "resolv(?:ed|ing)",
    r"improv\w*", r"reassur\w+", "unlikely", "rule[sd]? out",
    "no", "not", "none", "never", "without", "nothing", "neither", "nor", "cannot",
    r"\w+n['’‘`]t", "den(?:y|ies|ied)",
    "(?:is|are|was|were|do|does|did|has|have|had|ca|wo|would|should|could|ai)nt",
    "unchanged", "steady", r"comfortabl\w+", "safe(?:ly)?", "ok(?:ay)?",
)  # fmt: skip


FROM_CHART = re.compile(r"\bchart\b", re.IGNORECASE)


def _without_quotes(text: str, cited: list[Fact]) -> str:
    """The claim minus any whole chart name it quotes. All the rest is checked.

    A name counts as a quotation only in a claim that says it comes from the chart.
    """
    if not FROM_CHART.search(text):
        return text
    for quote in sorted((f.quote for f in cited if f.quote), key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(quote)}(?!\w)", " ", text, flags=re.IGNORECASE)
    return text


def _unit(written: str) -> str:
    """The fact unit that a written unit stands for."""
    written = written.lower()
    if "min" in written or written == "bpm":
        return "/min"
    if written.startswith(("%", "per")):
        return "%"
    scale = re.sub(r"°|degrees?", "", written).strip()
    return "[degF]" if scale.startswith("f") else "Cel"


def _check_claim(number: int, claim: Claim, facts: dict[str, Fact]) -> Iterable[Failure]:
    def fail(check: str, message: str) -> Failure:
        return Failure(check, f"claim {number}: {message}")

    cited = [facts[i] for i in claim.fact_ids if i in facts]
    text = _without_quotes(claim.text, cited)

    if odd := sorted(set(text) - PLAIN):
        names = ", ".join(f"U+{ord(c):04X}" for c in odd)
        yield fail("V1", f"unsupported characters {names}")
    if LINK.search(text):
        yield fail("V1", "links are not allowed")
    if not claim.fact_ids:
        yield fail("V2", "cites no fact")
    if unknown := [i for i in claim.fact_ids if i not in facts]:
        yield fail("V3", f"cites facts that do not exist: {', '.join(unknown)}")

    known = [(f.value, f.unit) for f in cited if isinstance(f.value, int | float)]
    plain = GAS_NAMES.sub(" ", text)
    for match in NUMBER.finditer(plain):
        digits, written = match.groups()
        value, unit = float(digits), _unit(written) if written else None
        if not any(abs(value - v) <= TOLERANCE + 1e-9 and unit in (None, u) for v, u in known):
            yield fail("V4", f"the number {match.group()} is not in the cited facts")
    if MINUS.search(plain):
        yield fail("V4", "write a change with a direction word, not a minus sign")
    for match in NUMBER_WORDS.finditer(text):
        yield fail("V4", f"write numbers as digits copied from facts, not '{match.group()}'")

    directed = NOT_DIRECTIONS.sub(" ", text)
    for direction, pattern in DIRECTIONS.items():
        if any(f.direction == direction for f in cited):
            continue
        for match in pattern.finditer(directed):
            yield fail("V5", f"'{match.group()}' is not the direction of any cited fact")

    for match in CLINICAL_LANGUAGE.finditer(text):
        yield fail("V6", f"diagnostic or treatment language: '{match.group()}'")
    for match in REASSURANCE_OR_NEGATION.finditer(text):
        yield fail("V9", f"reassurance or negation: '{match.group()}'")


def verify(output: str, facts: Iterable[Fact]) -> tuple[Draft | None, tuple[Failure, ...]]:
    """Every failure in the draft. An empty tuple means it may be used."""
    by_id = {fact.id: fact for fact in facts}
    try:
        draft = Draft.model_validate_json(output)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"]) or "output"
        return None, (Failure("V1", f"{where}: {first['msg']}"),)

    failures = []
    for number, claim in enumerate(draft.claims, 1):
        failures += _check_claim(number, claim, by_id)
    for check in draft.suggested_checks:
        if check not in ALLOWED_CHECKS:
            failures.append(Failure("V7", f"'{check[:60]}' is not an allowed check"))
    return draft, tuple(failures)
