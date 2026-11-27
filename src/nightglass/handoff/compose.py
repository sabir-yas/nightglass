"""Get a handoff that passed the verifier: model draft, one retry, then the template."""

from dataclasses import dataclass

from nightglass.facts import Fact
from nightglass.handoff.llm import Bundle, Generation, LLMClient, LLMError
from nightglass.handoff.template import template_draft
from nightglass.handoff.verify import Draft, Failure, verify
from nightglass.scoring import DISCLAIMER

MAX_DRAFTS = 2


@dataclass(frozen=True)
class Attempt:
    generation: Generation | None
    failures: tuple[Failure, ...] = ()
    error: str | None = None  # set when no draft came back


@dataclass(frozen=True)
class Handoff:
    source: str  # "llm" or "template"
    draft: Draft  # has passed the verifier, whichever the source
    limitations: tuple[str, ...]
    attempts: tuple[Attempt, ...]
    fallback_reason: str | None = None


def limitations(facts: tuple[Fact, ...], source: str) -> tuple[str, ...]:
    """Written by code, so a model can neither omit nor soften them."""
    ids = {fact.id for fact in facts}
    lines = [DISCLAIMER, "Breathing and movement are overnight sensor estimates."]
    missing = {
        "F_RR_BASELINE": "No usual overnight value is available for comparison.",
        "F_SPO2": "No usable oxygen saturation from the last 24 hours.",
        "F_TEMP": "No usable temperature from the last 24 hours.",
    }
    lines += [line for fact_id, line in missing.items() if fact_id not in ids]
    if source == "llm":
        lines.append("Wording was checked for citations, numbers and phrasing, not meaning.")
    return tuple(lines)


def compose(bundle: Bundle, llm: LLMClient | None = None) -> Handoff:
    attempts: list[Attempt] = []
    reason = None
    failures: tuple[Failure, ...] = ()
    while llm and len(attempts) < MAX_DRAFTS:
        try:
            generation = llm.generate(bundle, failures)
        except LLMError as error:
            attempts.append(Attempt(None, error=str(error)))
            reason = f"language model error: {error}"
            break
        draft, failures = verify(generation.text, bundle.facts)
        attempts.append(Attempt(generation, failures))
        if not failures:
            facts = bundle.facts
            return Handoff("llm", draft, limitations(facts, "llm"), tuple(attempts))
    else:
        if llm:
            failed = ", ".join(sorted({f.id for a in attempts for f in a.failures}))
            reason = f"{MAX_DRAFTS} drafts failed the verifier ({failed})"

    draft, failures = verify(template_draft(bundle.facts), bundle.facts)
    if failures:  # a bug in the template; never write it
        raise RuntimeError(f"template handoff failed the verifier: {failures}")
    return Handoff(
        "template", draft, limitations(bundle.facts, "template"), tuple(attempts), reason
    )
