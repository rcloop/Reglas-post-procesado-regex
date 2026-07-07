"""Patient-level guards for paralytic ileus (accent-stripped clinical text)."""

from __future__ import annotations

import re

from concept_composition import strip_accents

# Paralytic ileus diagnosis only (obstructive/suboclusive syndromes are separate).
_ILEUS_DIAGNOSIS = re.compile(
    r"(?i)(?:ileo|ilio)\s+paralitico|ileus\s+paralytic"
)

# Differential-only framing (still excluded; not the same as radiology «sugestivo de»).
_DIFFERENTIAL_FRAME = re.compile(
    r"(?i)(?:sospecha\s+de|compatible\s+con|versus|"
    r"vs\.?\s+(?:ileo|ilio|suboclus|oclus|obstruc)|"
    r"(?:ileo|ilio)\s+paralitico\s+vs|"
    r"(?:suboclus|oclus|obstruc)(?:ion|iva|ivo)?\s+.*\bvs\b)"
)

_SUGESTIVO_FRAME = re.compile(r"(?i)sugestivos?\s+de\s+")

# Negation in the same mention window (before/after the diagnosis phrase).
_LOCAL_NEGATION = re.compile(
    r"(?i)(?:resuelto|resuelta|resolt|actualmente\s+resuel|"
    r"descartad[oa]|descartad[oa]s|sin\s+(?:ileo|ilio)\s+paralit|"
    r"sin\s+(?:suboclus|oclus|obstruc)|no\s+(?:suboclus|oclus|obstruc)|"
    r"no\s+(?:compatible|evidencia)\s+con\s+(?:ileo|ilio|suboclus|oclus|obstruc)|"
    r"ileo\s+paralitico\s+po\s*\([^)]*(?:resuelto|resuelta|resolt))"
)

# Denial after the last suggestive-only mention (rest of chart).
_LATER_DENIAL = re.compile(
    r"(?i)(?:resuelto|resuelta|resolt|descartad[oa]|descartad[oa]s|"
    r"(?:se\s+)?descarta(?:mos|n)?\s+(?:el\s+)?(?:ileo|ilio|suboclus|oclus|obstruc)|"
    r"sin\s+evidencia\s+de\s+(?:ileo|ilio|suboclus|oclus|obstruc)|"
    r"no\s+(?:hay|presenta|compatible)\s+(?:ileo|ilio|suboclus|oclus|obstruc)|"
    r"negativ[oa]\s+para\s+(?:ileo|ilio|suboclus|oclus|obstruc))"
)


def _normalized(text: str) -> str:
    return strip_accents(text).lower()


def _context_before(text: str, start: int, width: int = 40) -> str:
    return text[max(0, start - width) : start]


def _is_sugestivo_framed(text: str, start: int) -> bool:
    return bool(_SUGESTIVO_FRAME.search(_context_before(text, start)))


def _is_differential_only(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 48) : start]
    after = text[end : min(len(text), end + 48)]
    return bool(_DIFFERENTIAL_FRAME.search(before + after))


def _is_locally_negated(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 32) : start]
    after = text[end : min(len(text), end + 24)]
    return bool(_LOCAL_NEGATION.search(before + after))


def _is_descartado_framing(text: str, start: int) -> bool:
    """Mention is the object of «se descarta …», not an affirmed diagnosis."""
    before = text[max(0, start - 40) : start]
    return bool(
        re.search(r"(?i)(?:se\s+)?descarta(?:mos|n)?\s+(?:el\s+)?$", before)
    )


def _denial_after(text: str, offset: int) -> bool:
    return bool(_LATER_DENIAL.search(text[offset:]))


def _active_mentions(
    text: str,
    pattern: re.Pattern[str],
) -> list[re.Match[str]]:
    t = _normalized(text)
    mentions = list(pattern.finditer(t))
    active: list[re.Match[str]] = []
    for m in mentions:
        if _is_locally_negated(t, m.start(), m.end()):
            continue
        if _is_descartado_framing(t, m.start()):
            continue
        if _is_differential_only(t, m.start(), m.end()):
            continue
        active.append(m)
    return active


def chart_has_active_ileus_diagnosis(text: str) -> bool:
    """True when the chart still has active paralytic ileus evidence.

    «sugestivo/sugestivos de …» counts as positive unless the same mention is
    locally negated (e.g. resuelto) or a later passage denies it.
    Obstructive/suboclusive syndromes do not count as an affirmative
    paralytic-ileus diagnosis.
    """
    if not text.strip():
        return False
    t = _normalized(text)
    active = _active_mentions(text, _ILEUS_DIAGNOSIS)
    if not active:
        return False

    if any(not _is_sugestivo_framed(t, m.start()) for m in active):
        return True

    last = active[-1]
    return not _denial_after(t, last.end())


def should_veto_paralytic_ileus_positive(text: str) -> bool:
    """True when a regex positive should be cleared (no active ileus left)."""
    if not text.strip():
        return False
    t = _normalized(text)
    if not _ILEUS_DIAGNOSIS.search(t):
        return False
    return not chart_has_active_ileus_diagnosis(text)
