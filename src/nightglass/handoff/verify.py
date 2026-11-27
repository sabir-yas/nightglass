"""Deterministic checks a draft must pass before it can be written to a task.

These catch citation, number, wording and some direction errors. They do not prove a
sentence is true: "breathing was highest in the evening" citing a real fact would pass.

V1 shape and characters   V4 numbers                 V7 allowed checks
V2 every claim cites      V5 direction words         V9 reassurance and negation
V3 cited facts exist      V6 diagnosis and treatment (V8 was removed, see DECISIONS.md)
"""

import re
import string
import unicodedata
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
NUMBER = re.compile(r"\d+(?:\.\d+)?")
NUMBER_WORDS = _words(
    "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
    "twelve", "(?:thir|four|fif|six|seven|eigh|nine)teen",
    "(?:twen|thir|for|fif|six|seven|eigh|nine)ty", "hundred", "thousand",
    "half", "halved", "twice", "double[d]?", "triple[d]?",
)  # fmt: skip

NOT_DIRECTIONS = re.compile(r"\b(?:follow[ -]up|lie down|lying down)\b", re.IGNORECASE)
DIRECTIONS = {
    "up": _words(
        "rise", "rose", "risen", "rising", "increas(?:e|ed|ing)", "higher", "elevated",
        "climb(?:ed|ing)?", "up",
    ),
    "down": _words(
        "fell", "fallen", "falling", "decreas(?:e|ed|ing)", "lower(?:ed|ing)?",
        "drop(?:ped|ping)?", "reduced", "down",
    ),
}  # fmt: skip

CLINICAL_LANGUAGE = _words(
    r"diagnos\w*", "pneumonia", "sepsis", "septic", r"infect\w*", "covid", "influenza", "flu",
    "uti", "copd", "chf", "heart failure", "respiratory (?:failure|distress|infection)",
    r"hypox\w+", "exacerbation", "aspiration", r"embol\w+", "edema", r"decompensat\w*",
    r"administer\w*", r"prescri\w+", "antibiotic", "antiviral", "diuretic", "steroid",
    r"nebuli[sz]\w+", r"medicat\w+", "dos(?:e|ed|ing|age)", r"treat\w*",
    "start(?:ing)? (?:oxygen|o2)", "(?:oxygen|o2) therapy", "supplemental (?:oxygen|o2)",
    r"intubat\w+", r"hospitali[sz]\w+", "emergency room",
)  # fmt: skip

# A handoff is only written when something needs a look, so it never reassures. Negation
# is rejected outright because the checks above cannot tell "risen" from "not risen".
REASSURANCE_OR_NEGATION = _words(
    r"stab(?:le|ly|ility|ili[sz]\w*)", "normal", "unremarkable", "fine", "resolv(?:ed|ing)",
    r"improv\w*", r"reassur\w+", "unlikely", "rule[sd]? out",
    "no", "not", "none", "never", "without", "nothing", "neither", "nor", "cannot",
    r"\w+n['’]t", "den(?:y|ies|ied)",
)  # fmt: skip


def _in_labels(word: str, labels: str) -> bool:
    """A term that a cited fact's label uses is a quotation, such as a condition name."""
    stem = word.lower().removesuffix("s")
    return re.search(rf"\b{re.escape(stem)}(?:s|es)?\b", labels) is not None


def _unquoted(pattern: re.Pattern, text: str, labels: str) -> list[str]:
    return [m.group() for m in pattern.finditer(text) if not _in_labels(m.group(), labels)]


def _numbers(text: str) -> list[float]:
    return [float(n) for n in NUMBER.findall(GAS_NAMES.sub(" ", text))]


def _check_claim(number: int, claim: Claim, facts: dict[str, Fact]) -> Iterable[Failure]:
    def fail(check: str, message: str) -> Failure:
        return Failure(check, f"claim {number}: {message}")

    cited = [facts[i] for i in claim.fact_ids if i in facts]
    labels = " ".join(fact.label for fact in cited).lower()
    text = claim.text

    if not claim.fact_ids:
        yield fail("V2", "cites no fact")
    if unknown := [i for i in claim.fact_ids if i not in facts]:
        yield fail("V3", f"cites facts that do not exist: {', '.join(unknown)}")

    supported = [f.value for f in cited if isinstance(f.value, int | float)]
    supported += [n for f in cited for n in _numbers(f.label)]
    for value in _numbers(text):
        if not any(abs(value - known) <= TOLERANCE + 1e-9 for known in supported):
            yield fail("V4", f"the number {value:g} is not in the cited facts")
    for word in _unquoted(NUMBER_WORDS, text, labels):
        yield fail("V4", f"write numbers as digits copied from facts, not '{word}'")

    plain = NOT_DIRECTIONS.sub(" ", text)
    for direction, pattern in DIRECTIONS.items():
        if any(f.direction == direction for f in cited):
            continue
        for word in _unquoted(pattern, plain, labels):
            yield fail("V5", f"'{word}' is not the direction of any cited fact")

    for word in _unquoted(CLINICAL_LANGUAGE, text, labels):
        yield fail("V6", f"diagnostic or treatment language: '{word}'")
    for word in _unquoted(REASSURANCE_OR_NEGATION, text, labels):
        yield fail("V9", f"reassurance or negation: '{word}'")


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
        quoted = set("".join(by_id[i].label for i in claim.fact_ids if i in by_id))
        odd = sorted(
            c
            for c in set(claim.text) - PLAIN
            if c not in quoted or unicodedata.category(c)[0] in "CZ"
        )
        if odd:
            names = ", ".join(f"U+{ord(c):04X}" for c in odd)
            failures.append(Failure("V1", f"claim {number}: unsupported characters {names}"))
        failures += _check_claim(number, claim, by_id)
    for check in draft.suggested_checks:
        if check not in ALLOWED_CHECKS:
            failures.append(Failure("V7", f"'{check[:60]}' is not an allowed check"))
    return draft, tuple(failures)
