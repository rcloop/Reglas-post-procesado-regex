"""Post-filter regex positives by perioperative / de novo context (see rules/complication_onset_policy.json)."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from negex_engine import (
    _iter_raw_form_matches,
    _parse_curso_fecha_line,
    find_first_raw_match,
)

# Ablation toggles (scripts/ablate_arrhythmia_rules.py); default off in production.
_ARRHYTHMIA_TRY_ALL_MATCHES: bool = False
_ARRHYTHMIA_ACCENT_FOLD_ONSET: bool = False


def _fold_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")


def _onset_window_text(text_lower: str, start: int, end: int, window: int) -> str:
    before = text_lower[max(0, start - window) : start]
    after = text_lower[end : min(len(text_lower), end + window)]
    matched = text_lower[start:end]
    window_text = f"{before} {matched} {after}"
    if _ARRHYTHMIA_ACCENT_FOLD_ONSET:
        return _fold_accents(window_text)
    return window_text


def _arrhythmia_raw_matches(text: str, raw_forms: Sequence[str]) -> List[dict]:
    if _ARRHYTHMIA_TRY_ALL_MATCHES:
        text_lower = text.lower()
        return [
            {"start": start, "end": end, "raw_form": raw_form}
            for start, end, raw_form in _iter_raw_form_matches(text_lower, raw_forms)
        ]
    m = find_first_raw_match(text, raw_forms)
    return [m] if m else []

_DEFAULT_CONDITIONAL_SI_PREFIX_PATTERNS: tuple[str, ...] = (
    r"(?:^|[\s(,;:!])si\s+$",
    r"(?:^|[\s(,;:!])s['']\s+$",
)


def load_onset_policy(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("slugs") or {}


def onset_policy_applies(policy_by_slug: dict, slug: str) -> bool:
    """True when onset/history filtering should run for this complication slug."""
    if not policy_by_slug:
        return False
    if slug == "arrhythmia" and policy_by_slug.get("arrhythmia"):
        return True
    if policy_by_slug.get("default"):
        return True
    return slug in policy_by_slug


_HISTORY_SECTION_HEADER = (
    r"(?:AP|antecedentes?(?:\s+(?:m[eé]dico(?:\s*-\s*)?quir[uú]rgico|"
    r"patol[oó]gico)s?)?|comorbilidades?|historia\s+(?:m[eé]dica|cl[ií]nica)|"
    r"otras\s+enfermedades\s+cr[oó]nicas|lista\s+de\s+problemas|dx)"
)
_HISTORY_SECTION_HEADER_RE = re.compile(
    r"(?i)\b" + _HISTORY_SECTION_HEADER + r"\b\s*[:;]?"
)
_SAME_NOTE_ANTECEDENTES_BEFORE_MATCH = re.compile(
    r"(?is)\bantecedentes?(?:\s+m[eé]dico(?:\s*-\s*quir[uú]rgico)?)?\s*[:;]?"
)


def _compile_patterns(patterns: Sequence[str]) -> List[re.Pattern[str]]:
    return [re.compile(p, re.IGNORECASE) for p in patterns if str(p).strip()]


def _prior_fa_chart_text(text_lower: str, preoperative_text: str | None) -> str:
    """Scope for baseline FA: pre-IQ chart only when provided; else full document (tests)."""
    if preoperative_text is not None:
        return preoperative_text.casefold()
    return text_lower


def _document_has_prior_fa(
    text_lower: str,
    prior_patterns: Sequence[re.Pattern[str]],
    *,
    preoperative_text: str | None = None,
) -> bool:
    scope = _prior_fa_chart_text(text_lower, preoperative_text)
    if not scope.strip():
        return False
    return any(p.search(scope) for p in prior_patterns)


def _note_text_for_offset(text: str, offset: int) -> str:
    """Return the ``Feecha:`` block containing ``offset``, or full text if unscoped."""
    lines = text.splitlines(keepends=True)
    char_pos = 0
    blocks: List[tuple[int, int, str]] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if _parse_curso_fecha_line(line.rstrip("\r\n")) is not None:
            block_start = char_pos
            block_parts = [line]
            char_pos += len(line)
            i += 1
            while i < len(lines) and _parse_curso_fecha_line(lines[i].rstrip("\r\n")) is None:
                block_parts.append(lines[i])
                char_pos += len(lines[i])
                i += 1
            block_text = "".join(block_parts)
            blocks.append((block_start, block_start + len(block_text), block_text))
        else:
            char_pos += len(line)
            i += 1
    for start, end, block_text in blocks:
        if start <= offset < end:
            return block_text
    return text


def _note_co_occurrence_applies(
    text: str,
    term: str,
    match: dict,
    co_rules: Sequence[dict],
) -> bool:
    """True when a weak term co-occurs with configured patterns in the same chart note."""
    if not co_rules:
        return False
    term_fold = term.casefold()
    start = int(match.get("start", 0))
    note_text = _note_text_for_offset(text, start)
    note_lower = note_text.casefold()
    for rule in co_rules:
        rule_terms = {str(t).casefold() for t in (rule.get("terms") or []) if str(t).strip()}
        if rule_terms and term_fold not in rule_terms:
            continue
        co_res = _compile_patterns(rule.get("patterns") or [])
        if co_res and any(r.search(note_lower) for r in co_res):
            return True
    return False


_ACUTE_FA_NEAR = re.compile(
    r"(?i)\b(?:de\s+novo|de\s+debut|nuevo\s+episodio|"
    r"episodio\s+(?:de\s+)?(?:fa|fa/flutter|flutter(?:\s+auricular)?|fibrilo-?\s*flutter)|"
    r"fa\s+r[aá]pida|fa\s+rapida|fa\s+parox|fa\s+po\b|fa\s+postop|"
    r"ecg\s+en\s+fa|entra\s+en\s+fa|presenta\s+fa|ritmo\s+(?:de\s+)?fa|"
    r"postoperator|perioperator|pod\d|amiodarona|cardiovers)\b"
)

_BASELINE_FA_CHRONIC = re.compile(
    r"(?i)\b(?:cr[oó]nic[ao]?|de\s+base|habitual|anticoagulad|sintrom|apixaban|"
    r"pradaxa|eliquis|enoxaparina|acenocumarol|portador|en\s+tto|en\s+tratamiento|"
    r"desde\s+hace|ya\s+conocid[ao]|conegud[ao]|ablaci[oó]n\s+de\s+fa|"
    r"acx\s*fa|fa\s*cr[oó]nic|flutter\s+auricular\s+cr[oó]nic|"
    r"fibrilo-?\s*flutter|fa/flutter|parox[ií]stic[ao]?)\b"
)

_HISTORIC_FA_DEBUT = re.compile(
    r"(?i)\b(?:FA|fibrilaci[oó]n\s+auricular)\s+de\s+debut\s+en\s+"
    r"\d{1,2}/\d{1,2}/\d{2,4}\b"
)

_ATRIAL_HISTORY_SECTION_HEADER = (
    r"(?:AP|antecedentes?(?:\s+(?:m[eé]dico(?:\s*-\s*)?quir[uú]rgico|"
    r"patol[oó]gico)s?)?|comorbilidades?|otras\s+enfermedades\s+cr[oó]nicas|"
    r"lista\s+de\s+problemas|dx)"
)
_AP_ANTECEDENTES_FA_LISTING_PATTERN = (
    r"(?is)"
    r"(?:^|[\n#*])\s*"
    + _ATRIAL_HISTORY_SECTION_HEADER
    + r"\s*[:;]?\s*"
    r"(?:(?!Feecha:).){0,450}?"
    r"(?:\bFA\b|\bfibrilaci[oó]n\s+auricular\b|"
    r"\bflutter\s+auricular\b|\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter)"
)

_AP_ANTECEDENTES_FA_LISTING = re.compile(_AP_ANTECEDENTES_FA_LISTING_PATTERN)
_ATRIAL_HISTORY_SECTION_HEADER_RE = re.compile(
    r"(?i)\b" + _ATRIAL_HISTORY_SECTION_HEADER + r"\b\s*[:;]?"
)
_SAME_NOTE_ANTECEDENTES_ATRIAL = re.compile(
    r"(?is)\bantecedentes?(?:\s+m[eé]dico)?s?.{0,260}?"
    r"(?:\bFA\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
    r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter).{0,120}?"
    r"(?:parox|sintrom|anticoagul|acenocumarol|apixaban|eliquis|pradaxa|"
    r"cr[oó]nic|ablaci[oó]n|cve)"
)
_LOCAL_MIXED_ATRIAL_BASELINE = re.compile(
    r"(?i)(?:fa/flutter|fibrilo-?\s*flutter(?:\s+auricular)?|flutter\s+auricular)"
)
_FIRST_MENTION_TREATED_ATRIAL = re.compile(
    r"(?i)(?:\bFA\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
    r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter).{0,80}?"
    r"(?:en\s+tto|en\s+tratamiento|anticoagulad|sintrom|acenocumarol|"
    r"apixaban|eliquis|pradaxa|dabigatran|xarelto)\b"
)

# Pre-IQ chart stratification only (audit scripts); not used in filter_positives_by_onset.
DOCUMENT_PRIOR_FA_AUDIT_PATTERNS: tuple[str, ...] = (
    _AP_ANTECEDENTES_FA_LISTING_PATTERN,
    r"(?i)\bFA\s*cr[oó]nic",
    r"(?i)\bACx\s*FA\b",
    r"(?i)\bflutter\s+auricular\b.{0,120}(?:cr[oó]nic|parox|sintrom|anticoag|ablaci[oó]n)",
    r"(?i)\b(?:FA|fibrilaci[oó]n\s+auricular)\s+anticoagulad",
    r"(?i)\b(?:FA|fibrilaci[oó]n\s+auricular|flutter\s+auricular|fibrilo-?\s*flutter)\b.{0,150}(?:cr[oó]nic|sintrom|anticoag|de base|en tto|en tratamiento|ya conocid|conegud|parox)",
)

_PRIOR_FA_PATTERNS = _compile_patterns(DOCUMENT_PRIOR_FA_AUDIT_PATTERNS)
_STRONG_ONSET_RES = _compile_patterns(
    [
        r"de novo",
        r"de nueva aparición",
        r"de nueva aparicion",
        r"nueva aparición",
        r"nueva aparicion",
        r"nuevo episodio",
        r"postoperator",
        r"perioperator",
        r"pod\d",
        r"fa\s+r[aá]pida",
        r"fa\s+rapida",
        r"ecg\s+en\s+fa",
        r"entra\s+en\s+fa",
        r"presenta\s+fa",
        r"cardiovers",
        r"amiodarona",
    ]
)
_ATRIAL_ARRHYTHMIA_TERM = re.compile(
    r"(?i)(?:\bfa\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
    r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter)"
)
_ARRHYTHMIA_NOVELTY_PHRASE = (
    r"(?:de\s+novo|de\s+debut|debut\s+intraoperator|"
    r"de\s+nueva\s+aparici[oó]n|nueva\s+aparici[oó]n|debuta(?:\s+en)?)"
)
_ARRHYTHMIA_EXPLICIT_NOVELTY_NEAR = re.compile(
    r"(?i)(?:"
    r"(?:\bfa\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
    r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter)"
    r".{0,40}?"
    + _ARRHYTHMIA_NOVELTY_PHRASE
    + r"|"
    + _ARRHYTHMIA_NOVELTY_PHRASE
    + r".{0,40}?"
    r"(?:\bfa\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
    r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter)"
    r")"
)


def _match_in_baseline_fa_listing(text: str, match: dict, *, listing_window: int = 260) -> bool:
    """
    True when this atrial-arrhythmia mention is chronic/problem-list form
    (AP/antecedentes: FA, flutter auricular, fibrilo-flutter), not an acute
    postoperative episode.

    Does NOT use pre-IQ history elsewhere in the chart (e.g. AP in pre-IQ block
    while the match is POD2 FA rápida).
    """
    start = int(match.get("start", 0))
    end = int(match.get("end", start))
    local = text[max(0, start - 30) : min(len(text), end + 90)]
    note_text = _note_text_for_offset(text, start)
    if _HISTORIC_FA_DEBUT.search(local):
        return True
    if _FIRST_MENTION_TREATED_ATRIAL.search(local):
        return True
    if _ACUTE_FA_NEAR.search(local):
        return False

    before = text[max(0, start - listing_window) : start]
    probe = before[-listing_window:] + local[:70]
    if _AP_ANTECEDENTES_FA_LISTING.search(probe):
        return True
    if _ATRIAL_HISTORY_SECTION_HEADER_RE.search(before[-listing_window:]):
        return True

    if _LOCAL_MIXED_ATRIAL_BASELINE.search(local) and _SAME_NOTE_ANTECEDENTES_ATRIAL.search(note_text):
        return True

    if re.search(
        r"(?i)(?:\bFA\b|\bfibrilaci[oó]n\s+auricular\b|\bflutter\s+auricular\b|"
        r"\bfibrilo-?\s*flutter(?:\s+auricular)?\b|fa/flutter)",
        local,
    ):
        if _BASELINE_FA_CHRONIC.search(local):
            return True
    return False


def _is_arrhythmia_policy(slug_policy: Optional[dict]) -> bool:
    if not slug_policy:
        return False
    bare = {str(t).casefold() for t in (slug_policy.get("bare_literal_norms") or [])}
    return "fa" in bare


def _arrhythmia_match_local(text: str, match: dict, *, before_chars: int = 40, after_chars: int = 140) -> str:
    start = int(match.get("start", 0))
    end = int(match.get("end", start))
    return text[max(0, start - before_chars) : min(len(text), end + after_chars)]


def _arrhythmia_explicit_novelty(local_text: str) -> bool:
    if _HISTORIC_FA_DEBUT.search(local_text):
        return False
    return bool(_ARRHYTHMIA_EXPLICIT_NOVELTY_NEAR.search(local_text))


def _is_atrial_arrhythmia_term(term: str, raw_forms: Sequence[str]) -> bool:
    probe = " || ".join([term, *[str(r) for r in raw_forms]])
    return bool(_ATRIAL_ARRHYTHMIA_TERM.search(probe))


def _arrhythmia_has_known_history(
    text: str,
    text_lower: str,
    match: dict,
    *,
    preoperative_text: str | None = None,
) -> bool:
    if _match_in_baseline_fa_listing(text, match):
        return True
    return _document_has_prior_fa(
        text_lower,
        _PRIOR_FA_PATTERNS,
        preoperative_text=preoperative_text,
    )


def _filter_arrhythmia_positives(
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    slug_policy: dict,
    *,
    preoperative_text: str | None = None,
) -> List[str]:
    """
    Arrhythmia policy, in order:
    1. If the mention explicitly says de novo / debut (current episode), keep it.
    2. Otherwise, look for known prior atrial arrhythmia in AP / antecedentes / treatment.
    3. If history is present, reject it as not-new.
    4. If no history is found, assume the postop episode is de novo.
    5. Generic ``arritmia(s)`` stays strict and still requires acute/onset context.
    """
    window = int(slug_policy.get("window_chars", 80))
    always_fold = {s.casefold() for s in (slug_policy.get("always_count_literals") or []) if str(s).strip()}
    bare_onset_res = _compile_patterns(slug_policy.get("bare_onset_patterns") or [])
    onset_res = _compile_patterns(slug_policy.get("onset_patterns") or [])
    bare_norms = {str(t).casefold() for t in (slug_policy.get("bare_literal_norms") or [])}
    weak_norms = {str(t).casefold() for t in (slug_policy.get("weak_literal_norms") or [])}
    history_res = _compile_patterns(slug_policy.get("history_patterns") or [])
    chronic_res = _compile_patterns(slug_policy.get("chronic_marker_patterns") or [])
    co_rules = slug_policy.get("note_co_occurrence") or []

    text_lower = text.lower()
    kept: List[str] = []

    for term in positives:
        raw_forms = norm_to_raw_forms.get(term, [term])
        term_fold = term.casefold()
        is_atrial = _is_atrial_arrhythmia_term(term_fold, raw_forms)
        term_kept = False

        for m in _arrhythmia_raw_matches(text, raw_forms):
            matched_form_fold = str(m.get("raw_form") or m.get("matched_text") or "").casefold()
            local = _arrhythmia_match_local(text, m)
            if matched_form_fold in always_fold:
                if is_atrial and _arrhythmia_has_known_history(
                    text,
                    text_lower,
                    m,
                    preoperative_text=preoperative_text,
                ):
                    continue
                term_kept = True
                break

            if _arrhythmia_explicit_novelty(local):
                term_kept = True
                break

            if is_atrial:
                if _arrhythmia_has_known_history(
                    text,
                    text_lower,
                    m,
                    preoperative_text=preoperative_text,
                ):
                    continue
                if term_fold in bare_norms:
                    start = int(m.get("start", 0))
                    end = int(m.get("end", start))
                    window_text = _onset_window_text(text_lower, start, end, window)
                    if not any(r.search(window_text) for r in bare_onset_res):
                        continue
                term_kept = True
                break

            start = int(m.get("start", 0))
            end = int(m.get("end", start))
            before = text_lower[max(0, start - window) : start]
            after = text_lower[end : min(len(text_lower), end + window)]
            window_text = _onset_window_text(text_lower, start, end, window)
            onset_patterns = bare_onset_res if term_fold in weak_norms and bare_onset_res else onset_res
            has_onset = any(r.search(window_text) for r in onset_patterns)
            history_before = any(r.search(before) for r in history_res)
            chronic_near = any(r.search(before) or r.search(after) for r in chronic_res)
            strong_onset = any(r.search(window_text) for r in _STRONG_ONSET_RES)

            if chronic_near and not strong_onset:
                continue

            if has_onset and not history_before:
                term_kept = True
                break
            if has_onset and history_before:
                if strong_onset:
                    term_kept = True
                    break
                continue
            if _note_co_occurrence_applies(text, term, m, co_rules):
                term_kept = True
                break

        if term_kept:
            kept.append(term)

    return kept


def _local_match_window(
    text: str,
    match: dict,
    *,
    before_chars: int = 90,
    after_chars: int = 90,
) -> tuple[str, str, str]:
    """Return (before, after, local) windows around a raw-form match."""
    start = int(match.get("start", 0))
    end = int(match.get("end", start))
    text_lower = text.lower()
    before = text_lower[max(0, start - before_chars) : start]
    after = text_lower[end : min(len(text_lower), end + after_chars)]
    local = text[max(0, start - 30) : min(len(text), end + after_chars)]
    return before, after, local


def _has_acute_override(
    before: str,
    after: str,
    local: str,
    acute_res: Sequence[re.Pattern[str]],
    *,
    always_fold: set[str],
    matched_form_fold: str,
) -> bool:
    if matched_form_fold in always_fold:
        return True
    window_text = f"{before} {after}"
    if any(r.search(window_text) for r in acute_res):
        return True
    return any(r.search(local) for r in acute_res)


def _match_in_history_listing_section(
    text: str,
    match: dict,
    *,
    listing_window: int = 260,
) -> bool:
    """True when the match sits under an AP / antecedentes style header."""
    start = int(match.get("start", 0))
    before = text[max(0, start - listing_window) : start]
    if _HISTORY_SECTION_HEADER_RE.search(before):
        return True
    note_text = _note_text_for_offset(text, start)
    end = int(match.get("end", start))
    needle = text[start:end]
    idx = note_text.lower().find(needle.casefold()) if needle else -1
    before_in_note = note_text[:idx] if idx >= 0 else note_text
    return bool(_SAME_NOTE_ANTECEDENTES_BEFORE_MATCH.search(before_in_note))


def _preoperative_history_mentions_term(
    preoperative_text: str | None,
    raw_forms: Sequence[str],
    history_res: Sequence[re.Pattern[str]],
    acute_res: Sequence[re.Pattern[str]],
) -> bool:
    if not preoperative_text or not str(preoperative_text).strip():
        return False
    m = find_first_raw_match(preoperative_text, raw_forms)
    if m is None:
        return False
    before, after, local = _local_match_window(preoperative_text, m)
    if _has_acute_override(
        before, after, local, acute_res, always_fold=set(), matched_form_fold=""
    ):
        return False
    if any(r.search(before) for r in history_res):
        return True
    return _match_in_history_listing_section(preoperative_text, m)


def filter_positives_by_history_context(
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    policy: Optional[dict],
    *,
    preoperative_text: str | None = None,
) -> List[str]:
    """
    Reject-only filter: drop lexicon positives documented as baseline history
  (antecedentes, AP, prior admission narrative) unless acute/postoperative context
  is present at the match site.
    """
    if not policy or not positives:
        return list(positives)

    window = int(policy.get("window_chars", 90))
    listing_window = int(policy.get("listing_window_chars", 260))
    always_fold = {
        s.casefold() for s in (policy.get("always_count_literals") or []) if str(s).strip()
    }
    history_res = _compile_patterns(policy.get("history_patterns") or [])
    acute_res = _compile_patterns(policy.get("acute_override_patterns") or [])
    narrative_res = _compile_patterns(policy.get("historical_narrative_patterns") or [])
    reject_preop = bool(policy.get("reject_preoperative_history_mentions", True))

    kept: List[str] = []
    for term in positives:
        raw_forms = norm_to_raw_forms.get(term, [term])
        m = find_first_raw_match(text, raw_forms)
        if m is None:
            kept.append(term)
            continue

        matched_form_fold = str(m.get("raw_form") or m.get("matched_text") or "").casefold()
        before, after, local = _local_match_window(text, m, before_chars=window, after_chars=window)
        if _has_acute_override(
            before,
            after,
            local,
            acute_res,
            always_fold=always_fold,
            matched_form_fold=matched_form_fold,
        ):
            kept.append(term)
            continue

        if _match_in_history_listing_section(text, m, listing_window=listing_window):
            continue
        if any(r.search(before) for r in history_res):
            continue
        if any(r.search(local) for r in narrative_res):
            continue
        if reject_preop and _preoperative_history_mentions_term(
            preoperative_text,
            raw_forms,
            history_res,
            acute_res,
        ):
            continue

        kept.append(term)

    return kept


def is_conditional_si_before_match(
    text: str,
    match_start: int,
    *,
    prefix_chars: int = 28,
    prefix_patterns: Sequence[str] | None = None,
) -> bool:
    """True when ``si`` / ``s'`` immediately precedes the hit (PRN / plan condicional)."""
    prefix = text[max(0, match_start - prefix_chars) : match_start]
    patterns = prefix_patterns or _DEFAULT_CONDITIONAL_SI_PREFIX_PATTERNS
    return any(re.search(p, prefix, re.IGNORECASE) for p in patterns)


def filter_positives_by_conditional_si(
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    policy: Optional[dict],
) -> List[str]:
    """Drop lexicon hits whose only matches follow conditional ``si`` (e.g. PRN si delirium)."""
    if not policy or not positives:
        return list(positives)
    if not policy.get("reject_conditional_si_prefix", True):
        return list(positives)

    prefix_chars = int(policy.get("conditional_prefix_chars", 28))
    patterns = policy.get("conditional_si_prefix_patterns")
    text_lower = text.lower()
    kept: List[str] = []

    for term in positives:
        raw_forms = norm_to_raw_forms.get(term, [term])
        has_non_conditional = False
        for start, _end, _rf in _iter_raw_form_matches(text_lower, raw_forms):
            if not is_conditional_si_before_match(
                text,
                start,
                prefix_chars=prefix_chars,
                prefix_patterns=patterns,
            ):
                has_non_conditional = True
                break
        if has_non_conditional:
            kept.append(term)

    return kept


def filter_positives_by_onset(
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    slug_policy: Optional[dict],
    *,
    preoperative_text: str | None = None,
) -> List[str]:
    """
  Keep a positive match if:
  - the matched raw form is listed in always_count_literals, or
  - an onset pattern appears within window_chars of the match and
    there is no exclusive history cue in the preceding window without onset.
    """
    if not slug_policy or not positives:
        return list(positives)

    if _is_arrhythmia_policy(slug_policy):
        return _filter_arrhythmia_positives(
            text,
            positives,
            norm_to_raw_forms,
            slug_policy,
            preoperative_text=preoperative_text,
        )

    window = int(slug_policy.get("window_chars", 80))
    always_fold = {s.casefold() for s in (slug_policy.get("always_count_literals") or []) if str(s).strip()}
    onset_res = _compile_patterns(slug_policy.get("onset_patterns") or [])
    bare_onset_res = _compile_patterns(slug_policy.get("bare_onset_patterns") or [])
    bare_norms = {str(t).casefold() for t in (slug_policy.get("bare_literal_norms") or [])}
    weak_norms = {str(t).casefold() for t in (slug_policy.get("weak_literal_norms") or [])}
    history_res = _compile_patterns(slug_policy.get("history_patterns") or [])
    chronic_res = _compile_patterns(slug_policy.get("chronic_marker_patterns") or [])
    co_rules = slug_policy.get("note_co_occurrence") or []

    text_lower = text.lower()
    kept: List[str] = []
    prior_fa_in_chart = _document_has_prior_fa(
        text_lower,
        _PRIOR_FA_PATTERNS,
        preoperative_text=preoperative_text,
    )

    for term in positives:
        raw_forms = norm_to_raw_forms.get(term, [term])
        m = find_first_raw_match(text, raw_forms)
        if m is None:
            continue

        matched_form_fold = str(m.get("raw_form") or m.get("matched_text") or "").casefold()
        if matched_form_fold in always_fold:
            kept.append(term)
            continue

        if _match_in_baseline_fa_listing(text, m):
            continue

        term_fold = term.casefold()
        start = int(m.get("start", 0))
        end = int(m.get("end", start))
        before = text_lower[max(0, start - window) : start]
        after = text_lower[end : min(len(text_lower), end + window)]
        window_text = f"{before} {after}"

        if term_fold in bare_norms and bare_onset_res:
            onset_patterns = bare_onset_res
        elif term_fold in weak_norms and bare_onset_res:
            onset_patterns = bare_onset_res
        else:
            onset_patterns = onset_res
        has_onset = any(r.search(window_text) for r in onset_patterns)
        history_before = any(r.search(before) for r in history_res)
        chronic_near = any(r.search(before) or r.search(after) for r in chronic_res)
        strong_onset = any(r.search(window_text) for r in _STRONG_ONSET_RES)

        if term_fold in weak_norms and prior_fa_in_chart and not strong_onset:
            continue

        if chronic_near and not strong_onset:
            continue

        if has_onset and not history_before:
            kept.append(term)
        elif has_onset and history_before:
            # onset + history: accept only if onset is clearly postoperative / de novo
            if strong_onset:
                kept.append(term)
            continue

        if _note_co_occurrence_applies(text, term, m, co_rules):
            kept.append(term)

    return kept


def apply_slug_onset_policy(
    slug: str,
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    policy_by_slug: dict,
    *,
    preoperative_text: str | None = None,
) -> List[str]:
    if not positives:
        return []

    slug_policy = policy_by_slug.get(slug)
    default_policy = policy_by_slug.get("default")

    if slug == "arrhythmia" and slug_policy:
        out = _filter_arrhythmia_positives(
            text,
            positives,
            norm_to_raw_forms,
            slug_policy,
            preoperative_text=preoperative_text,
        )
    else:
        out = list(positives)
        history_policy = default_policy
        if slug == "infection_uncertain_origin" and slug_policy:
            history_policy = slug_policy
        if history_policy:
            out = filter_positives_by_history_context(
                text,
                out,
                norm_to_raw_forms,
                history_policy,
                preoperative_text=preoperative_text,
            )

        has_onset_rules = bool(
            slug_policy
            and (
                slug_policy.get("onset_patterns")
                or slug_policy.get("bare_literal_norms")
                or slug_policy.get("weak_literal_norms")
            )
        )
        if has_onset_rules and slug != "arrhythmia":
            out = filter_positives_by_onset(
                text,
                out,
                norm_to_raw_forms,
                slug_policy,
                preoperative_text=preoperative_text,
            )

    if default_policy:
        out = filter_positives_by_conditional_si(
            text,
            out,
            norm_to_raw_forms,
            default_policy,
        )

    return out
