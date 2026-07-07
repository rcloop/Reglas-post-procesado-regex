"""Span filters for arrhythmia lexicon (false friends and administrative mentions)."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional

from concept_composition import strip_accents

_RULES_PATH = Path(__file__).resolve().parent / "rules" / "arrhythmia_false_friends.json"

# Cardiac FA context that overrides Catalan / duration suppress patterns.
_STRONG_FA_CARDIAC = re.compile(
    r"(?i)(?:\becg\s+en\s+fa\b|\britmo\s+(?:de\s+)?fa\b|\bepisodio[s]?\s+de\s+fa\b|"
    r"\bentra\s+en\s+fa\b|\bpresenta\s+fa\b|\bfa\s+(?:r[aá]pida|rapida|parox|po|postop)\b|"
    r"\bfa\s+de\s+(?:novo|debut)\b|\bperf(?:u|us).{0,20}amiodarona\b|\bbolus.{0,20}amiodarona\b|"
    r"\bamiodarona\b|\bcardiovers|\bfibrilaci[oó]n\s+auricular\b|\bfl[uú]ter\b)"
)

# Hepatic/lab «FA» (bilirubin) near transaminases or INR — not atrial fibrillation.
_HEPATIC_LAB_FA = re.compile(
    r"(?i)(?:\b(?:asat|alat|ggt|got|gpt|inr|tp|bilirubin|transamin)\b.{0,40}\bfa\s+\d+|\bfa\s+\d+.{0,40}\b(?:asat|alat|ggt|got|gpt|inr|tp|bilirubin|transamin)\b)"
)

# Administrative / negated generic «arritmia(s)» — not a postoperative complication mention.
_ADMIN_ARRHYTHMIA = re.compile(
    r"(?i)(?:\bavisar\s+a\s+arritmias\b|\bno\s+refiere\s+(?:angina\s+ni\s+)?arritmias\b|"
    r"\bsin\s+arritmias\b|\bconsultamos\s+con\s+arritmias\b|"
    r"\brevisi[oó]n\s+por\s+parte\s+de\s+arritmias\b|\bunidad\s+de\s+arritmias\b|"
    r"\bcol[·.]?locaci[oó]\s+de\s+bra[cç]alet\b.{0,80}\barritmia\b|"
    r"\bnota\s+arritmias\s*:\s*tras\s+cirug[ií]a\s+se\s+valora\s+dispositivo\b)"
)


def _flatten_cardiac_keep_patterns(block: dict) -> list[str]:
    """Merge flat list + categorized + phrase patterns (deduped)."""
    seen: set[str] = set()
    out: list[str] = []

    def _add(patterns: list) -> None:
        for p in patterns:
            s = str(p).strip()
            if s and s not in seen:
                seen.add(s)
                out.append(s)

    _add(block.get("cardiac_keep_patterns") or [])
    keep = block.get("cardiac_keep") or {}
    _add(keep.get("phrase_patterns") or [])
    for patterns in (keep.get("categories") or {}).values():
        _add(list(patterns))
    return out


@lru_cache(maxsize=1)
def _load_catalan_fa_rules() -> dict:
    data = json.loads(_RULES_PATH.read_text(encoding="utf-8"))
    block = data.get("catalan_verbal_fa") or {}
    keep = _compile_list(_flatten_cardiac_keep_patterns(block))
    suppress = _compile_list(block.get("suppress_patterns") or [])
    return {
        "window": int(block.get("local_window_chars", 56)),
        "keep": keep,
        "suppress": suppress,
    }


def _compile_list(patterns: list) -> list[re.Pattern[str]]:
    out: list[re.Pattern[str]] = []
    for p in patterns:
        s = str(p).strip()
        if s:
            out.append(re.compile(s, re.IGNORECASE))
    return out


def _normalized_slice(text: str, start: int, end: int, window: int) -> str:
    t = strip_accents(text).lower()
    a = max(0, start - window)
    b = min(len(t), end + window)
    return t[a:b]


def span_is_catalan_verbal_fa_false_friend(
    text: str,
    span_start: int,
    span_end: int,
) -> bool:
    """
    True when a bare «FA» lexicon hit is Catalan «fer» (e.g. «intervinguda fa 1m»),
    not atrial fibrillation.
    """
    if span_end - span_start != 2:
        return False
    if strip_accents(text[span_start:span_end]).lower() != "fa":
        return False

    cfg = _load_catalan_fa_rules()
    window = cfg["window"]
    ctx = _normalized_slice(text, span_start, span_end, window)

    if any(rx.search(ctx) for rx in cfg["suppress"]):
        if _STRONG_FA_CARDIAC.search(ctx):
            return False
        return True
    if any(rx.search(ctx) for rx in cfg["keep"]):
        return False
    return False


def span_is_hepatic_lab_fa_false_friend(
    text: str,
    span_start: int,
    span_end: int,
) -> bool:
    """True when «FA» is a lab value (e.g. bilirubin) in a hepatic panel."""
    if span_end - span_start != 2:
        return False
    if strip_accents(text[span_start:span_end]).lower() != "fa":
        return False
    ctx = _normalized_slice(text, span_start, span_end, 72)
    if _HEPATIC_LAB_FA.search(ctx):
        return True
    if re.search(r"(?i)\bfa\s+\d{2,4}\b", ctx) and not _STRONG_FA_CARDIAC.search(ctx):
        if re.search(
            r"(?i)\bfa\s+\d+\s*(?:x|/|lpm)\b|\b(?:x\s*['\u2019]|\d+\s*lpm|fc\s*\d|ecg|ritmo|amiodarona)\b",
            ctx,
        ):
            return False
        return True
    return False


def span_is_admin_arritmia_false_positive(
    text: str,
    span_start: int,
    span_end: int,
) -> bool:
    """True when «arritmia(s)» is administrative, negated, or device-check boilerplate."""
    matched = strip_accents(text[span_start:span_end]).lower()
    if not re.fullmatch(r"arritmias?", matched):
        return False
    if matched == "arritmias":
        return True
    ctx = _normalized_slice(text, span_start, span_end, 100)
    return bool(_ADMIN_ARRHYTHMIA.search(ctx))


def make_catalan_fa_false_friend_span_filter(
    text: str,
) -> Callable[[int, int], bool]:
    """Return a span filter that drops Catalan verbal «fa» mentions."""

    def _filter(span_start: int, span_end: int) -> bool:
        return not span_is_catalan_verbal_fa_false_friend(text, span_start, span_end)

    return _filter


def make_arrhythmia_mention_span_filter(
    text: str,
) -> Callable[[int, int], bool]:
    """Catalan verbal FA, hepatic lab FA, and administrative arritmia mentions."""

    def _filter(span_start: int, span_end: int) -> bool:
        if span_is_catalan_verbal_fa_false_friend(text, span_start, span_end):
            return False
        if span_is_hepatic_lab_fa_false_friend(text, span_start, span_end):
            return False
        if span_is_admin_arritmia_false_positive(text, span_start, span_end):
            return False
        return True

    return _filter


def combine_arrhythmia_mention_filters(
    text: str,
    *filters: Optional[Callable[[int, int], bool]],
) -> Optional[Callable[[int, int], bool]]:
    """Course/window filters plus Catalan FA guard for arrhythmia runs."""
    from negex_engine import combine_span_filters, make_course_header_span_filter

    arrhythmia_f = make_arrhythmia_mention_span_filter(text)
    header_f = make_course_header_span_filter(text)
    return combine_span_filters(*filters, header_f, arrhythmia_f)
