"""Unified span and patient-level guards for complication slugs.

Policy: ``rules/complication_guard_policy.json``. Dedicated modules (arrhythmia,
delirium, paralytic ileus) delegate here for registry; their logic stays in place.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence

from concept_composition import strip_accents
from negex_engine import _iter_raw_form_matches, find_first_raw_match

_POLICY_PATH = Path(__file__).resolve().parent / "rules" / "complication_guard_policy.json"

# Slugs with legacy dedicated guard modules (still listed in policy for compose).
_LEGACY_SPAN_SLUGS = frozenset({"arrhythmia"})
_LEGACY_VETO_SLUGS = frozenset({"paralytic_ileus"})


@lru_cache(maxsize=1)
def load_guard_policy(path: Path | None = None) -> dict:
    p = path or _POLICY_PATH
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("slugs") or {}


def slug_has_guard_policy(slug: str, policy: dict | None = None) -> bool:
    by_slug = policy if policy is not None else load_guard_policy()
    return slug in by_slug or slug in _LEGACY_SPAN_SLUGS or slug in _LEGACY_VETO_SLUGS


def slug_has_patient_resolution_guard(slug: str, policy: dict | None = None) -> bool:
    if slug in _LEGACY_VETO_SLUGS:
        return True
    return _resolution_cfg(slug, policy) is not None


def slug_has_weak_literal_rules(slug: str, policy: dict | None = None) -> bool:
    if slug == "delirium":
        return True
    return bool(_weak_literal_rules(slug, policy))


def get_compose_excluders_for_slug(slug: str, policy: dict | None = None) -> list[str]:
    by_slug = policy if policy is not None else load_guard_policy()
    block = by_slug.get(slug) or {}
    return [str(p).strip() for p in (block.get("compose_excluders") or []) if str(p).strip()]


def get_compose_anchor_words_for_slug(slug: str, policy: dict | None = None) -> list[str] | None:
    by_slug = policy if policy is not None else load_guard_policy()
    block = by_slug.get(slug) or {}
    anchors = block.get("anchor_words")
    if not anchors:
        return None
    return [str(a).strip() for a in anchors if str(a).strip()]


def _compile_list(patterns: Sequence[str]) -> list[re.Pattern[str]]:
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


def _span_matches_literal_norm(text: str, span_start: int, span_end: int, literal_norm: str) -> bool:
    matched = strip_accents(text[span_start:span_end]).lower()
    return matched == literal_norm.casefold()


def _abbrev_guard_blocks(slug: str, policy: dict | None = None) -> list[dict]:
    by_slug = policy if policy is not None else load_guard_policy()
    return list((by_slug.get(slug) or {}).get("abbrev_span_guards") or [])


def span_is_abbrev_false_friend(
    slug: str,
    text: str,
    span_start: int,
    span_end: int,
    *,
    policy: dict | None = None,
) -> bool:
    """True when a short lexicon hit is a known false friend for ``slug``."""
    for block in _abbrev_guard_blocks(slug, policy):
        literal_norm = str(block.get("literal_norm") or "").casefold()
        max_len = int(block.get("literal_max_len", 3))
        if span_end - span_start > max_len:
            continue
        if not _span_matches_literal_norm(text, span_start, span_end, literal_norm):
            continue
        window = int(block.get("local_window_chars", 72))
        ctx = _normalized_slice(text, span_start, span_end, window)
        keep = _compile_list(block.get("keep_if_context_matches") or [])
        if any(rx.search(ctx) for rx in keep):
            return False
        suppress = _compile_list(block.get("suppress_if_context_matches") or [])
        if any(rx.search(ctx) for rx in suppress):
            return True
    return False


def make_slug_mention_span_filter(
    slug: str,
    text: str,
    *,
    policy: dict | None = None,
) -> Optional[Callable[[int, int], bool]]:
    """Return span filter for ``slug``, or None when no span guards apply."""
    if slug == "arrhythmia":
        from arrhythmia_guards import make_arrhythmia_mention_span_filter

        return make_arrhythmia_mention_span_filter(text)

    by_slug = policy if policy is not None else load_guard_policy()
    has_abbrev = bool(_abbrev_guard_blocks(slug, by_slug))
    if not has_abbrev:
        return None

    def _filter(span_start: int, span_end: int) -> bool:
        return not span_is_abbrev_false_friend(
            slug, text, span_start, span_end, policy=by_slug
        )

    return _filter


def _resolution_cfg(slug: str, policy: dict | None = None) -> dict | None:
    by_slug = policy if policy is not None else load_guard_policy()
    cfg = (by_slug.get(slug) or {}).get("patient_resolution_guard")
    return cfg if isinstance(cfg, dict) else None


def _normalized(text: str) -> str:
    return strip_accents(text).lower()


def _context_before(text: str, start: int, width: int = 40) -> str:
    return text[max(0, start - width) : start]


def _is_sugestivo_framed(text: str, start: int, prefix: str) -> bool:
    if not prefix.strip():
        return False
    pat = re.compile(rf"(?i){re.escape(prefix)}\s+")
    return bool(pat.search(_context_before(text, start, 48)))


def _is_differential_only(
    text: str,
    start: int,
    end: int,
    patterns: Sequence[re.Pattern[str]],
) -> bool:
    before = text[max(0, start - 48) : start]
    after = text[end : min(len(text), end + 48)]
    return any(p.search(before + after) for p in patterns)


def _is_locally_negated(
    text: str,
    start: int,
    end: int,
    patterns: Sequence[re.Pattern[str]],
) -> bool:
    before = text[max(0, start - 32) : start]
    after = text[end : min(len(text), end + 24)]
    return any(p.search(before + after) for p in patterns)


def _is_descartado_framing(text: str, start: int) -> bool:
    before = text[max(0, start - 40) : start]
    return bool(
        re.search(r"(?i)(?:se\s+)?descarta(?:mos|n)?\s+(?:el\s+|la\s+)?$", before)
    )


def _denial_after(text: str, offset: int, patterns: Sequence[re.Pattern[str]]) -> bool:
    tail = text[offset:]
    return any(p.search(tail) for p in patterns)


def _active_mentions(
    text: str,
    diagnosis_patterns: Sequence[re.Pattern[str]],
    local_negation: Sequence[re.Pattern[str]],
    differential: Sequence[re.Pattern[str]],
    sugestivo_prefix: str,
) -> list[re.Match[str]]:
    t = _normalized(text)
    active: list[re.Match[str]] = []
    for pat in diagnosis_patterns:
        for m in pat.finditer(t):
            if _is_locally_negated(t, m.start(), m.end(), local_negation):
                continue
            if _is_descartado_framing(t, m.start()):
                continue
            if _is_differential_only(t, m.start(), m.end(), differential):
                continue
            active.append(m)
    return active


def chart_has_active_diagnosis(slug: str, text: str, *, policy: dict | None = None) -> bool:
    """True when resolution-guard config still sees active complication evidence."""
    cfg = _resolution_cfg(slug, policy)
    if not cfg or not text.strip():
        return True

    diag = _compile_list(cfg.get("diagnosis_patterns") or [])
    if not diag:
        return True
    local_neg = _compile_list(cfg.get("local_negation_patterns") or [])
    differential = _compile_list(cfg.get("differential_patterns") or [])
    later = _compile_list(cfg.get("later_denial_patterns") or [])
    sugestivo_prefix = str(cfg.get("sugestivo_prefix") or "sugestivos? de")

    t = _normalized(text)
    active = _active_mentions(t, diag, local_neg, differential, sugestivo_prefix)
    if not active:
        return False

    if any(not _is_sugestivo_framed(t, m.start(), sugestivo_prefix) for m in active):
        return True

    last = active[-1]
    return not _denial_after(t, last.end(), later)


def should_veto_slug_positive(slug: str, text: str, *, policy: dict | None = None) -> bool:
    """True when a patient-level positive should be cleared."""
    if slug == "paralytic_ileus":
        from paralytic_ileus_guards import should_veto_paralytic_ileus_positive

        return should_veto_paralytic_ileus_positive(text)

    cfg = _resolution_cfg(slug, policy)
    if not cfg or not text.strip():
        return False

    diag = _compile_list(cfg.get("diagnosis_patterns") or [])
    if not diag or not any(p.search(_normalized(text)) for p in diag):
        return False

    return not chart_has_active_diagnosis(slug, text, policy=policy)


def _weak_literal_rules(slug: str, policy: dict | None = None) -> dict[str, dict]:
    by_slug = policy if policy is not None else load_guard_policy()
    raw = (by_slug.get(slug) or {}).get("weak_literals") or {}
    return {str(k).casefold(): v for k, v in raw.items() if isinstance(v, dict)}


def _weak_rule_for_term(term_fold: str, rules: dict[str, dict]) -> dict | None:
    """Resolve weak-literal policy for lemma/stem variants (e.g. bacteriemiar -> bacteriemia)."""
    if term_fold in rules:
        return rules[term_fold]
    for key, rule in rules.items():
        if term_fold.startswith(key) or key.startswith(term_fold):
            return rule
    return None


def _note_text_for_offset(text: str, offset: int) -> str:
    from negex_engine import _parse_curso_fecha_line

    lines = text.splitlines(keepends=True)
    char_pos = 0
    i = 0
    while i < len(lines):
        line = lines[i]
        if _parse_curso_fecha_line(line.rstrip("\r\n")) is not None:
            block_start = char_pos
            char_pos += len(line)
            i += 1
            while i < len(lines) and _parse_curso_fecha_line(lines[i].rstrip("\r\n")) is None:
                char_pos += len(lines[i])
                i += 1
            block_end = char_pos
            if block_start <= offset < block_end:
                return text[block_start:block_end]
            continue
        char_pos += len(line)
        i += 1
    return text


def _note_has_any_pattern(note_text: str, patterns: Sequence[str]) -> bool:
    note = strip_accents(note_text).lower()
    for p in patterns:
        if re.search(p, note, re.IGNORECASE):
            return True
    return False


def apply_weak_literal_cooccurrence_filter(
    slug: str,
    text: str,
    positives: Sequence[str],
    norm_to_raw_forms: Dict[str, List[str]],
    *,
    policy: dict | None = None,
) -> List[str]:
    """Drop weak lexicon hits unless co-occurrence patterns appear in the same Feecha block."""
    if slug == "delirium":
        from delirium_scales import apply_functional_only_lexicon_filter

        return apply_functional_only_lexicon_filter(slug, text, positives, norm_to_raw_forms)

    rules = _weak_literal_rules(slug, policy)
    if not rules or not positives:
        return list(positives)

    kept: List[str] = []
    text_lower = text.lower()
    for term in positives:
        term_fold = strip_accents(str(term)).lower()
        rule = _weak_rule_for_term(term_fold, rules)
        if rule is None:
            kept.append(term)
            continue
        requires = [str(p) for p in (rule.get("requires_any_in_note") or []) if str(p).strip()]
        excludes = [str(p) for p in (rule.get("exclude_when_any_in_note") or []) if str(p).strip()]
        if not requires:
            kept.append(term)
            continue
        raw_forms = norm_to_raw_forms.get(str(term), [str(term)])
        keep_term = False
        for start, _end, _rf in _iter_raw_form_matches(text_lower, raw_forms):
            note_text = _note_text_for_offset(text, start)
            if excludes and _note_has_any_pattern(note_text, excludes):
                continue
            if _note_has_any_pattern(note_text, requires):
                keep_term = True
                break
        if keep_term:
            kept.append(term)
    return kept


def merge_policy_into_compose_overrides(
    overrides: dict[str, dict],
    policy: dict | None = None,
) -> dict[str, dict]:
    """Merge ``complication_guard_policy.json`` into ``SLUG_OVERRIDES`` for compose build."""
    by_slug = policy if policy is not None else load_guard_policy()
    merged = {slug: dict(cfg) for slug, cfg in overrides.items()}
    for slug, block in by_slug.items():
        if not isinstance(block, dict):
            continue
        ovr = merged.setdefault(slug, {})
        extra = get_compose_excluders_for_slug(slug, by_slug)
        if extra:
            existing = list(ovr.get("extra_excluders") or [])
            seen = set(existing)
            ovr["extra_excluders"] = existing + [p for p in extra if p not in seen]
        anchors = get_compose_anchor_words_for_slug(slug, by_slug)
        if anchors and "anchor_words" not in ovr:
            ovr["anchor_words"] = anchors
    return merged


def patient_window_charts_by_id(
    records,
    *,
    docs_dir: Path,
    surgery_dates: dict | None,
    filter_from_surgery_date: bool,
    window_start_offset_days: int,
    window_end_offset_days: int | None,
) -> dict[str, str]:
    """Eval-window chart text per ``patient_id`` (for resolution guards)."""
    from delirium_functional import resolve_functional_window_from_record

    out: dict[str, str] = {}
    for rec in records:
        out[rec.patient_id] = resolve_functional_window_from_record(
            rec,
            docs_dir=docs_dir,
            surgery_dates=surgery_dates,
            filter_from_surgery_date=filter_from_surgery_date,
            window_start_offset_days=window_start_offset_days,
            window_end_offset_days=window_end_offset_days,
        )
    return out
