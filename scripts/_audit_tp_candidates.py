"""One-off audit helper for TP-omitted benchmark candidates."""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import spacy
from nltk.stem import SnowballStemmer

from benchmark_mapping import load_surgery_dates_by_patient, lookup_surgery_date
from scripts.eval_preprocess_cache import load_preprocess_cache
from negex_engine import (
    FuzzyConfig,
    build_context_patterns,
    build_negex_patterns,
    combine_span_filters,
    extract_block_dates,
    load_context_config,
    load_negex_config,
    load_terms_file,
    make_course_header_span_filter,
    make_window_span_filter,
    normalize_terms_with_map,
    predict_documents,
)
from arrhythmia_guards import make_arrhythmia_mention_span_filter
from onset_filter import (
    apply_slug_onset_policy,
    load_onset_policy,
    _arrhythmia_has_known_history,
    _match_in_baseline_fa_listing,
    _arrhythmia_match_local,
)
from concept_composition import load_compose_config

CLUES = [
    (r"de\s+novo|de\s+debut|debut\s+intraop", "explicit_novelty"),
    (r"FA\s+DE\s+DEBUT|FA\s+de\s+debut", "fa_debut"),
    (r"ECG\s+en\s+FA|ritmo\s+de\s+fibrilaci[oó]n", "ecg_fa"),
    (r"ACx\s*FA|ACXFA", "acxfa"),
    (r"flutter\s+auricular|FA/Flutter|FA\s*/\s*Flutter", "flutter"),
    (r"cardiovers|ATP\s*\d|\bCVE\b", "cardioversion"),
    (r"amiodarona|bisoprolol", "treatment"),
    (r"postoperator|perioperator|POD\d|tras\s+cirug", "postop"),
    (r"FA\s+preop|FA\s+cr[oó]nic", "prior_fa"),
    (r"NOTA\s+ARRITMIAS", "service_header"),
]


def audit_pid(pid: str) -> None:
    records, docs_spacy, norm_docs, _ = load_preprocess_cache(
        ROOT / "artifacts" / "preprocess_cache" / "d135bc267a4a6090e9671145.pkl"
    )
    surgery_dates = load_surgery_dates_by_patient()
    onset_policy = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")

    rec = next(r for r in records if r.patient_id == pid)
    doc_sp = next(d for r, d, _ in zip(records, docs_spacy, norm_docs) if r.patient_id == pid)
    norm_doc = next(n for r, _, n in zip(records, docs_spacy, norm_docs) if r.patient_id == pid)

    nlp = spacy.load("es_core_news_sm", disable=["parser", "ner"])
    terms = load_terms_file(ROOT / "lexicons" / "arrhythmia.txt")
    dictionary, norm_map = normalize_terms_with_map(
        raw_terms=terms,
        nlp_model=nlp,
        norm_mode="lemma",
        stemmer=SnowballStemmer("spanish"),
    )
    norm_to_raw = dict(norm_map)

    negex_patterns = build_negex_patterns(load_negex_config(ROOT / "rules" / "negex_mes_es.json"))
    context_patterns = build_context_patterns(
        load_context_config(ROOT / "rules" / "context_triggers_es.json")
    )
    compose_cfg = load_compose_config(ROOT / "lexicons" / "arrhythmia.compose.json")

    sd = lookup_surgery_date(surgery_dates, pid)
    header_f = make_course_header_span_filter(rec.text)
    block_dates = extract_block_dates(rec.text)
    window_f = make_window_span_filter(block_dates, sd, start_offset_days=0, end_offset_days=30)
    arrhythmia_f = make_arrhythmia_mention_span_filter(rec.text)
    mf = combine_span_filters(window_f, header_f, arrhythmia_f)

    dp = predict_documents(
        records=[rec],
        docs_spacy=[doc_sp],
        normalized_docs=[norm_doc],
        dictionary_terms=sorted(dictionary),
        norm_to_raw_forms=norm_to_raw,
        negex_patterns=negex_patterns,
        fuzzy_config=FuzzyConfig(enabled=False),
        context_patterns=context_patterns,
        doc_contexts=None,
        mention_filters=[mf],
        compose_config=compose_cfg,
    )[0]
    filtered = apply_slug_onset_policy(
        "arrhythmia",
        rec.text,
        dp.positives,
        norm_to_raw,
        onset_policy,
        preoperative_text=rec.preoperative_text,
    )

    print("\n" + "=" * 100)
    print(f"PID {pid} | surgery_date={sd}")
    print("positives_before_onset:", dp.positives)
    print("positives_after_onset:", filtered)

    for term in filtered:
        m = dp.term_raw_match.get(term)
        if not m:
            continue
        raw = m.get("raw_form")
        print(f"\n--- SURVIVING: {term} raw={raw!r} ---")
        print(
            "known_history",
            _arrhythmia_has_known_history(
                rec.text, rec.text.lower(), m, preoperative_text=rec.preoperative_text
            ),
        )
        print("baseline_listing", _match_in_baseline_fa_listing(rec.text, m))
        local = _arrhythmia_match_local(rec.text, m, before_chars=200, after_chars=300)
        print("LOCAL:", local.replace("\n", " ")[:520])

    print("\n--- EVIDENCE IN WINDOW ---")
    for pat, label in CLUES:
        hits = list(re.finditer(pat, rec.text, re.I))
        if not hits:
            continue
        print(f"\n[{label}] count={len(hits)}")
        for h in hits[:5]:
            snip = rec.text[max(0, h.start() - 90) : min(len(rec.text), h.end() + 120)].replace("\n", " ")
            print(" ", snip[:300])

    pre = rec.preoperative_text or ""
    prior = list(re.finditer(r"FA\s+preop|FA\s+cr[oó]nic|fibrilaci|flutter|ACx\s*FA", pre, re.I))
    print("\n--- PREOP cardiac arrhythmia mentions ---", len(prior))
    for h in prior[:5]:
        print(" ", pre[max(0, h.start() - 70) : min(len(pre), h.end() + 100)].replace("\n", " ")[:220])


if __name__ == "__main__":
    for p in sys.argv[1:] or ["34006618", "88148878", "95612769"]:
        audit_pid(p)
