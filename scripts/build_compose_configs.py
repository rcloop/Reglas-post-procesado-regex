#!/usr/bin/env python3
"""Generate per-slug ``<slug>.compose.json`` files from their lexicons.

For each ``lexicons/<slug>.txt`` we:

1. Read the lexicon entries (one term per line, ignoring comments).
2. Extract the concept vocabulary (lowercased, accent-stripped, non-stopword
   tokens of length ≥ ``min_token_len`` that appear in ≥ ``min_token_freq`` lexicon
   entries), plus shared postoperative onset tokens for every slug.
3. Write ``lexicons/<slug>.compose.json`` with:
   - concept_words
   - default ``min_distinct_concepts`` (2)
   - default ``max_token_window`` (5)
   - default fuzzy typo rescue (Levenshtein-1, prefix-guarded, tokens ≥4 chars)
   - a shared set of safe excluders (ostomy / anatomical / sample-collection
     contexts) plus any per-slug overrides defined here.

The generated files are intended to be auto-managed but easy to hand-tune
afterwards (just edit the JSON; the engine will pick up the changes).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from concept_composition import (  # noqa: E402
    DEFAULT_STOPWORDS,
    _tokenize_words,
    build_concept_vocab,
    compute_disease_heads,
    compute_singleton_heads,
    compute_standalone_lexicon_heads,
    load_anatomy_tokens,
    save_compose_config,
    strip_accents,
)
from complication_guards import merge_policy_into_compose_overrides  # noqa: E402
from negex_engine import load_terms_file  # noqa: E402


# Excluders applied to every slug (keep minimal and slug-agnostic).
GLOBAL_EXCLUDERS: list[str] = [
    # Lab acronym: PCR as C-reactive protein / polymerase chain reaction, not arrest.
    r"\bpcr\s*[:=]\s*\d",
    r"\bpcr\s+\d+\s*(?:mg|/l|mg/l)",
]

# paralytic_ileus only — ileo/ileus anatomy and nursing shorthand, not other slugs.
PARALYTIC_ILEUS_EXCLUDERS: list[str] = [
    r"\bbossa\s+ileo\b",
    r"\bbolsa\s+(de\s+)?ileo(stom[ií]a)?\b",
    r"\bmarco\s+ileo\b",
    r"\banastomosis\s+ileo(?:[- ]\w+)?\b",
    r"\bileo[- ](?:cólico|colica|colica|yeyunal|transverso|terminal|distal|proximal|medio|cecal)\b",
    r"\bilio[- ]obturatriz\b",
    r"\bileo[- ]obturatriz\b",
    r"\bileo\s+productiv",
    r"\bileo\s+permeable",
    r"\bmeso[- ]ileo\b",
    r"\byeyuno\s+ileo\b",
    r"\bileo\s+(?:obstructiv|reactiv)",
    r"\b(?:reseccion|resecci[oó]n)\s+ileal\b",
    r"\bileostom[ií]a\b",
    r"\bileon\s+(terminal|distal|proximal)\b",
    r"\bileo\s+(terminal|distal|proximal)\b",
    r"\b(?:vs|versus|v\.?s\.?)\s+(?:el\s+|la\s+|un\s+|una\s+)?ileo\b",
    r"\bileo\s+(?:paralitico\s+|paralitica\s+)?(?:vs|versus|v\.?s\.?)\b",
    r"\b(?:vs|versus|v\.?s\.?)\s+ileus\b",
    r"\bileus\s+(?:vs|versus|v\.?s\.?)\b",
    r"\b(?:ileo|ilio)\s+paralitico[^.\n]{0,80}\b(?:resuelto|resuelta|resolt)\b",
    r"\bileo\s+paralitico\s+po\b[^.\n]{0,40}\b(?:resuelto|resuelta|resolt)\b",
    r"\b(?:sospecha|compatible)\s+(?:de\s+)?(?:ilio|ileo)\s+paralitico\b",
    r"\bil(?:eo|io)\s+paralitico\s+po\s*\([^)]*(?:resuelto|resuelta|resolt)",
]

# delirium only — negated / ruled-out delirium framing (accent-stripped context).
# Arrhythmia: hepatic «FA» lab and Catalan verbal «fa» in compose context windows.
ARRHYTHMIA_EXCLUDERS: list[str] = [
    r"\b(?:asat|alat|ggt|got|gpt|inr|tp|bilirubin|transamin)\b.{0,40}\bfa\s+\d+",
    r"\bfa\s+\d+.{0,40}\b(?:asat|alat|ggt|got|gpt|inr|tp|bilirubin|transamin)\b",
    r"\bfa\s+\d+\s*(?:x|/|lpm)\b",
    r"\b(?:hora|intervinguda|setmana|avui)\s+fa\b",
    r"\bfa\s+(?:\d+|un|una|dos|tres)\s*(?:m\b|mes(?:os|s)?|setman(?:a|es)?|dies?|dia)\b",
]

# Postoperative / de novo context tokens — merged into every slug's concept_words.
GLOBAL_ONSET_CONCEPT_TOKENS: tuple[str, ...] = (
    "debut",
    "novo",
    "postoperatoria",
    "postoperatorio",
    "perioperatoria",
    "perioperatorio",
    "nueva",
    "debuto",
    "postop",
)

# Arrhythmia-only abbrevs (pair with debut/novo; not singleton_heads).
ARRHYTHMIA_SHORT_ABBREV_TOKENS: tuple[str, ...] = ("fa", "af")

DELIRIUM_EXCLUDERS: list[str] = [
    r"\bsin\s+delirio\b",
    r"\bsin\s+delirium\b",
    r"\bno\s+presenta\s+delirio\b",
    r"\bno\s+presenta\s+delirium\b",
    r"\bdescartad[oa]\s+delirio\b",
    r"\bdescartad[oa]\s+delirium\b",
    r"\bdescartamos?\s+delirio\b",
    r"\bdescartan?\s+el\s+delirio\b",
    r"\bnegativ[oa]\s+para\s+delirio\b",
    r"\bnegativ[oa]\s+para\s+delirium\b",
    r"\bsin\s+signos\s+de\s+delirio\b",
    r"\bcam[- ]?icu\s+negativ",
    r"\bcam\s+icu\s+negativ",
    r"\bicdsc\s+negativ",
    r"delirio\s*-\s*nudesc.{0,80}",
    r"puntuaci[oó]n\s+escala\s+delirio[- ]?nudesc.{0,80}",
]


# Default composition knobs (all slugs unless overridden in SLUG_OVERRIDES).
DEFAULT_MIN_DISTINCT = 2
DEFAULT_MAX_WINDOW = 5
DEFAULT_MIN_TOKEN_LEN = 2
DEFAULT_MIN_TOKEN_FREQ = 1
DEFAULT_FUZZY_MAX_EDITS = 1
DEFAULT_FUZZY_MIN_TOKEN_LEN = 3
DEFAULT_FUZZY_PREFIX_LEN = 2

# Per-slug overrides: extra excluders, or knobs different from the defaults.
SLUG_OVERRIDES: dict[str, dict] = {
    "paralytic_ileus": {
        "max_token_window": 5,
        "extra_excluders": list(PARALYTIC_ILEUS_EXCLUDERS),
        "anchor_words": [
            "adinamico",
            "adynamic",
            "ileo",
            "ileus",
            "paralitico",
            "paralisis",
            "paralytic",
            "paralysis",
        ],
    },
    "cardiac_arrest": {
        "max_token_window": 4,
    },
    "gi_bleeding": {
        "max_token_window": 5,
    },
    "arrhythmia": {
        "max_token_window": 4,
        "extra_excluders": list(ARRHYTHMIA_EXCLUDERS),
        "extra_concept_tokens": list(ARRHYTHMIA_SHORT_ABBREV_TOKENS),
        "suppress_singleton_heads": list(ARRHYTHMIA_SHORT_ABBREV_TOKENS),
    },
    "delirium": {
        "max_token_window": 4,
        "min_distinct_concepts": 2,
        "extra_excluders": list(DELIRIUM_EXCLUDERS),
        "anchor_words": [
            "delirio",
            "delirium",
        ],
        "weak_literals": [],
    },
}

# Merge compose excluders / anchors from rules/complication_guard_policy.json.
SLUG_OVERRIDES = merge_policy_into_compose_overrides(SLUG_OVERRIDES)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lexicons_dir", type=Path, default=ROOT / "lexicons")
    ap.add_argument(
        "--out_dir", type=Path, default=None,
        help="Defaults to lexicons_dir (one <slug>.compose.json per slug).",
    )
    ap.add_argument(
        "--min_freq",
        type=int,
        default=DEFAULT_MIN_TOKEN_FREQ,
        help="Drop concept tokens that appear in fewer than this many lexicon entries.",
    )
    ap.add_argument(
        "--min_token_len",
        type=int,
        default=DEFAULT_MIN_TOKEN_LEN,
        help="Drop tokens shorter than this many characters.",
    )
    ap.add_argument(
        "--slugs", default="",
        help="Comma-separated subset of slugs (optional). Default: all .txt files.",
    )
    args = ap.parse_args()

    lex_dir: Path = args.lexicons_dir
    out_dir: Path = args.out_dir or lex_dir

    slugs_wanted: set[str] | None = None
    if args.slugs.strip():
        slugs_wanted = {s.strip() for s in args.slugs.split(",") if s.strip()}

    n_written = 0
    for txt in sorted(lex_dir.glob("*.txt")):
        slug = txt.stem
        if slugs_wanted is not None and slug not in slugs_wanted:
            continue
        try:
            terms = load_terms_file(txt)
        except Exception as exc:
            print(f"  {slug}: error reading lexicon ({exc})", file=sys.stderr)
            continue
        if not terms:
            print(f"  {slug}: empty lexicon, skipping", file=sys.stderr)
            continue

        ovr = SLUG_OVERRIDES.get(slug, {})
        slug_min_len = int(ovr.get("min_token_len", args.min_token_len))
        slug_min_freq = int(ovr.get("min_token_freq", args.min_freq))

        vocab = build_concept_vocab(
            terms,
            stopwords=DEFAULT_STOPWORDS,
            min_token_len=slug_min_len,
            min_token_freq=slug_min_freq,
        )
        # Fall back to freq=1 if a slug overrides min_freq>1 and vocab is too small.
        if len(vocab) < 2 and slug_min_freq > 1:
            vocab = build_concept_vocab(
                terms,
                stopwords=DEFAULT_STOPWORDS,
                min_token_len=slug_min_len,
                min_token_freq=1,
            )

        extra_concepts = list(GLOBAL_ONSET_CONCEPT_TOKENS) + list(
            ovr.get("extra_concept_tokens") or []
        )
        vocab |= {
            strip_accents(str(t))
            for t in extra_concepts
            if str(t).strip() and len(strip_accents(str(t))) >= slug_min_len
        }

        vocab_for_singleton = build_concept_vocab(
            terms,
            stopwords=DEFAULT_STOPWORDS,
            min_token_len=slug_min_len,
            min_token_freq=1,
        )
        vocab_for_singleton |= vocab

        if len(vocab) < 2:
            print(
                f"  {slug}: vocab too small ({len(vocab)} tokens) "
                "-> composition disabled for this slug",
                file=sys.stderr,
            )
            continue

        min_distinct = ovr.get("min_distinct_concepts", DEFAULT_MIN_DISTINCT)
        max_window = ovr.get("max_token_window", DEFAULT_MAX_WINDOW)
        excluders = list(GLOBAL_EXCLUDERS) + list(ovr.get("extra_excluders") or [])

        # Compute the slug-specific anatomy_tokens explicitly so that disease
        # head words are never reclassified as anatomy. Without this,
        # SNOMED descriptions like "Bleeding (body structure)" would pull
        # ``hemorrhage`` / ``thrombosis`` / ``embolism`` into the anatomy
        # set and cause every match in the slug to fail the anatomy guard.
        anatomy_global = load_anatomy_tokens()
        disease_heads = compute_disease_heads(terms, vocab, anatomy_global)
        singleton_heads = compute_singleton_heads(
            terms, vocab, anatomy_global
        ) | compute_standalone_lexicon_heads(terms, vocab, anatomy_global)
        manual_singleton = ovr.get("extra_singleton_heads") or []
        singleton_heads |= {strip_accents(str(t)) for t in manual_singleton if str(t).strip()}
        suppress_singleton = ovr.get("suppress_singleton_heads") or []
        singleton_heads -= {strip_accents(str(t)) for t in suppress_singleton if str(t).strip()}
        anatomy_slug = (anatomy_global & vocab) - disease_heads
        manual_extra_anatomy = ovr.get("extra_anatomy_tokens") or []
        anatomy_slug |= {t for t in manual_extra_anatomy if t in vocab}
        manual_exclude_anatomy = ovr.get("exclude_anatomy_tokens") or []
        anatomy_slug -= set(manual_exclude_anatomy)
        anchor_words = ovr.get("anchor_words", ovr.get("required_concepts"))
        anchor_set = {
            strip_accents(str(t)) for t in (anchor_words or []) if str(t).strip()
        }
        non_anchor_words = sorted(vocab - anchor_set) if anchor_set else None

        # Safety net: if our heuristic left no non-anatomy token, fall back to
        # the built-in narrow set so the slug stays operative.
        if (vocab - anatomy_slug) == set():
            from concept_composition import BUILTIN_ANATOMY_TOKENS

            anatomy_slug = BUILTIN_ANATOMY_TOKENS & vocab

        out_path = out_dir / f"{slug}.compose.json"
        save_compose_config(
            out_path,
            slug=slug,
            concept_words=vocab,
            min_distinct_concepts=min_distinct,
            max_token_window=max_window,
            excluders=excluders,
            fuzzy_max_edits=ovr.get("fuzzy_max_edits", DEFAULT_FUZZY_MAX_EDITS),
            fuzzy_min_token_len=ovr.get("fuzzy_min_token_len", DEFAULT_FUZZY_MIN_TOKEN_LEN),
            fuzzy_prefix_len=ovr.get("fuzzy_prefix_len", DEFAULT_FUZZY_PREFIX_LEN),
            anatomy_tokens=anatomy_slug,
            singleton_heads=singleton_heads,
            source_lexicon=str(txt),
            anchor_words=anchor_words,
            non_anchor_words=non_anchor_words,
            required_concepts=anchor_words,
            weak_literals=ovr.get("weak_literals"),
        )
        print(
            f"  {slug}: vocab={len(vocab)} disease_heads={sorted(disease_heads)} "
            f"singleton_heads={sorted(singleton_heads)} "
            f"anatomy_in_vocab={sorted(anatomy_slug)} "
            f"min_distinct={min_distinct} window={max_window} "
            f"fuzzy={ovr.get('fuzzy_max_edits', DEFAULT_FUZZY_MAX_EDITS)} -> {out_path.name}"
        )
        n_written += 1

    print(f"\nWrote {n_written} compose config file(s) under {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
