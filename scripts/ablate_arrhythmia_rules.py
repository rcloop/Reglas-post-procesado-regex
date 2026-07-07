#!/usr/bin/env python3
"""Ablate arrhythmia rule candidates one-by-one; report F1 delta vs baseline."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import pandas as pd
import spacy
from nltk.stem import SnowballStemmer

ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from arrhythmia_guards import make_arrhythmia_mention_span_filter  # noqa: E402
from benchmark_mapping import (  # noqa: E402
    load_benchmark_mapping,
    load_surgery_dates_by_patient,
    positive_benchmark_series,
)
from concept_composition import load_compose_config  # noqa: E402
from condition_detector import SPACY_MODEL  # noqa: E402
from doc_splits import patient_ids_for_split, resolve_docs_dir  # noqa: E402
from eval_preprocess_cache import (  # noqa: E402
    cache_path_for_key,
    default_preprocess_cache_dir,
    load_eval_pipeline_policy,
    load_preprocess_cache,
    make_preprocess_cache_key,
)
from negex_engine import (  # noqa: E402
    FuzzyConfig,
    aggregate_patient_predictions,
    build_context_patterns,
    build_negex_patterns,
    combine_span_filters,
    configure_nlp_max_length,
    extract_block_dates,
    load_context_config,
    load_negex_config,
    load_terms_file,
    make_course_header_span_filter,
    make_window_span_filter,
    normalize_terms_with_map,
    predict_documents,
)
from onset_filter import apply_slug_onset_policy, load_onset_policy  # noqa: E402

SLUG = "arrhythmia"
SPLIT = "train"
LEX_PATH = ROOT / "lexicons" / f"{SLUG}.txt"
COMPOSE_PATH = ROOT / "lexicons" / f"{SLUG}.compose.json"
ONSET_PATH = ROOT / "rules" / "complication_onset_policy.json"
BENCH_PATH = ROOT / "data" / "benchmark_corregido" / "benchmark.csv"


@dataclass
class EvalResult:
    tp: int
    tn: int
    fp: int
    fn: int
    precision: float
    recall: float
    f1: float
    predictions: dict[str, int]


def _metrics(y_true: pd.Series, y_pred: pd.Series) -> EvalResult:
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    preds = {str(k): int(v) for k, v in zip(y_true.index, y_pred)}
    return EvalResult(tp, tn, fp, fn, precision, recall, f1, preds)


def _is_positive_benchmark(val) -> bool:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return False
    s = str(val).strip()
    if not s or s.lower() in ("no", "0", "nan"):
        return False
    try:
        return float(s.replace(",", ".")) > 0
    except ValueError:
        return True


def _load_gold() -> pd.Series:
    mapping = load_benchmark_mapping(ROOT / "configs" / "benchmark_to_slug.json")
    bench = pd.read_csv(
        BENCH_PATH,
        sep=mapping.get("benchmark_separator", ";"),
        encoding=mapping.get("benchmark_csv_encoding", "cp1252"),
    )
    pid_col = mapping.get("patient_id_column", "pseudo id")
    bench = bench.drop_duplicates(subset=[pid_col], keep="first")
    bcols = [m["benchmark_column"] for m in mapping["mappings"] if m["slug"] == SLUG]
    y = positive_benchmark_series(bench, bcols, _is_positive_benchmark)
    out = pd.DataFrame({"pseudo_id": bench[pid_col].astype(str), "y_true": y.astype(int)})
    return out.set_index("pseudo_id")["y_true"]


def _run_eval(
    *,
    extra_lexicon_lines: list[str] | None = None,
    compose_patch: Callable[[dict], dict] | None = None,
    onset_patch: Callable[[dict], dict] | None = None,
    use_all_matches_onset: bool = False,
    accent_fold_onset: bool = False,
) -> EvalResult:
    eval_policy = load_eval_pipeline_policy(ROOT / "configs" / "eval_pipeline_policy.json")
    regex_policy = eval_policy.get("regex") or {}
    spacy_model = str(regex_policy.get("spacy_model") or SPACY_MODEL)
    norm_mode = str(regex_policy.get("norm_mode") or "lemma")
    window_start, window_end = 0, 30

    docs_dir = resolve_docs_dir(SPLIT)
    split_manifest = ROOT / "artifacts" / "splits" / "train_val_seed42.csv"
    patient_ids = patient_ids_for_split(SPLIT, docs_dir, manifest=split_manifest.resolve())

    bench_mapping = load_benchmark_mapping(ROOT / "configs" / "benchmark_to_slug.json")
    surgery_dates = load_surgery_dates_by_patient(
        benchmark_path=BENCH_PATH,
        mapping=bench_mapping,
    )
    surgery_corrections = bench_mapping.get("surgery_date_corrections")
    surgery_corrections_path = (
        (ROOT / surgery_corrections).resolve() if surgery_corrections else None
    )
    cache_dir = default_preprocess_cache_dir(ROOT, eval_policy)
    cache_key = make_preprocess_cache_key(
        split=SPLIT,
        docs_dir=docs_dir,
        patient_ids=sorted(patient_ids),
        filter_from_surgery_date=True,
        window_start_offset_days=window_start,
        window_end_offset_days=window_end,
        medical_courses_only=False,
        split_manifest=split_manifest.resolve(),
        benchmark_path=BENCH_PATH,
        surgery_corrections_path=surgery_corrections_path,
        spacy_model=spacy_model,
        norm_mode=norm_mode,
    )
    cache_file = cache_path_for_key(cache_dir, cache_key)
    cached = load_preprocess_cache(cache_file)
    if cached is None:
        raise RuntimeError(f"Missing preprocess cache: {cache_file}")
    records, docs_spacy, norm_docs, _meta = cached

    import onset_filter as onset_mod

    prev_all = getattr(onset_mod, "_ARRHYTHMIA_TRY_ALL_MATCHES", False)
    prev_fold = getattr(onset_mod, "_ARRHYTHMIA_ACCENT_FOLD_ONSET", False)
    onset_mod._ARRHYTHMIA_TRY_ALL_MATCHES = use_all_matches_onset
    onset_mod._ARRHYTHMIA_ACCENT_FOLD_ONSET = accent_fold_onset

    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            lex_tmp = tmp_path / f"{SLUG}.txt"
            lex_text = LEX_PATH.read_text(encoding="utf-8")
            if extra_lexicon_lines:
                lex_text = lex_text.rstrip() + "\n" + "\n".join(extra_lexicon_lines) + "\n"
            lex_tmp.write_text(lex_text, encoding="utf-8")

            compose_data = json.loads(COMPOSE_PATH.read_text(encoding="utf-8"))
            if compose_patch:
                compose_data = compose_patch(copy.deepcopy(compose_data))
            compose_tmp = tmp_path / f"{SLUG}.compose.json"
            compose_tmp.write_text(json.dumps(compose_data, ensure_ascii=False, indent=2), encoding="utf-8")

            onset_data = json.loads(ONSET_PATH.read_text(encoding="utf-8"))
            if onset_patch:
                onset_data = onset_patch(copy.deepcopy(onset_data))
            onset_tmp = tmp_path / "onset.json"
            onset_tmp.write_text(json.dumps(onset_data, ensure_ascii=False, indent=2), encoding="utf-8")

            raw_terms = load_terms_file(lex_tmp)
            nlp = spacy.load(spacy_model, disable=["parser", "ner"])
            configure_nlp_max_length(nlp)
            stemmer = SnowballStemmer("spanish")
            dictionary, norm_map = normalize_terms_with_map(
                raw_terms=raw_terms, nlp_model=nlp, norm_mode=norm_mode, stemmer=stemmer
            )
            dictionary = sorted(dictionary)
            compose_cfg = load_compose_config(compose_tmp)

            negex_patterns = build_negex_patterns(
                load_negex_config(ROOT / "rules" / "negex_mes_es.json")
            )
            context_patterns = build_context_patterns(
                load_context_config(ROOT / "rules" / "context_triggers_es.json")
            )
            fuzzy_cfg = FuzzyConfig(enabled=False)

            mention_filters = []
            for rec in records:
                block_dates = extract_block_dates(rec.text)
                sd = surgery_dates.get(rec.patient_id) or surgery_dates.get(rec.patient_id.zfill(8))
                wf = make_window_span_filter(
                    block_dates,
                    sd,
                    start_offset_days=window_start,
                    end_offset_days=window_end,
                )
                arr_f = make_arrhythmia_mention_span_filter(rec.text)
                mention_filters.append(
                    combine_span_filters(wf, make_course_header_span_filter(rec.text), arr_f)
                )

            doc_preds = predict_documents(
                records=records,
                docs_spacy=docs_spacy,
                normalized_docs=norm_docs,
                dictionary_terms=dictionary,
                norm_to_raw_forms=norm_map,
                negex_patterns=negex_patterns,
                fuzzy_config=fuzzy_cfg,
                context_patterns=context_patterns,
                mention_filters=mention_filters,
                compose_config=compose_cfg,
            )

            onset_policy_by_slug = load_onset_policy(onset_tmp)
            for rec, dp in zip(records, doc_preds):
                if not dp.positives:
                    continue
                filtered = apply_slug_onset_policy(
                    SLUG,
                    rec.text,
                    dp.positives,
                    norm_map,
                    onset_policy_by_slug,
                    preoperative_text=rec.preoperative_text,
                )
                dp.positives = filtered
                dp.prediction = 1 if filtered else 0

            pat_preds = aggregate_patient_predictions(doc_preds)
            pred_map = {p.patient_id: int(p.prediction) for p in pat_preds}
    finally:
        onset_mod._ARRHYTHMIA_TRY_ALL_MATCHES = prev_all
        onset_mod._ARRHYTHMIA_ACCENT_FOLD_ONSET = prev_fold

    gold = _load_gold()
    split_ids = [str(pid) for pid in patient_ids if str(pid) in gold.index]
    y_true = gold.loc[split_ids]
    y_pred = pd.Series([pred_map.get(pid, 0) for pid in split_ids], index=split_ids)
    return _metrics(y_true, y_pred)


def _patients_changed(before: EvalResult, after: EvalResult) -> list[str]:
    return sorted(
        pid
        for pid in before.predictions
        if before.predictions.get(pid) != after.predictions.get(pid)
    )


def _classify_changes(
    before: EvalResult, after: EvalResult, gold: pd.Series, changed: list[str]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {
        "fn_fixed": [],
        "fp_gain": [],
        "tp_lost": [],
        "tn_lost": [],
    }
    for pid in changed:
        yt = int(gold.loc[pid])
        b = before.predictions[pid]
        a = after.predictions[pid]
        if yt == 1 and b == 0 and a == 1:
            out["fn_fixed"].append(pid)
        elif yt == 0 and b == 0 and a == 1:
            out["fp_gain"].append(pid)
        elif yt == 1 and b == 1 and a == 0:
            out["tp_lost"].append(pid)
        elif yt == 0 and b == 1 and a == 0:
            out["tn_lost"].append(pid)
    return out


def _patch_arrhythmia_onset(data: dict, *, add_bare: list[str] | None = None, add_prior: list[str] | None = None) -> dict:
    pol = data.setdefault("slugs", {})["arrhythmia"]
    if add_bare:
        pol["bare_onset_patterns"] = list(pol.get("bare_onset_patterns") or []) + add_bare
    if add_prior:
        pol["prior_fa_patterns"] = list(pol.get("prior_fa_patterns") or []) + add_prior
    return data


def _register_rules() -> list[tuple[str, str, Callable[[], EvalResult]]]:
    def onset_add_bare(*patterns: str):
        return lambda: _run_eval(
            onset_patch=lambda d: _patch_arrhythmia_onset(d, add_bare=list(patterns))
        )

    return [
        ("baseline", "Current pipeline (no change)", lambda: _run_eval()),
        (
            "onset_accent_fold",
            "Fold accents in onset window before bare/weak pattern match",
            lambda: _run_eval(accent_fold_onset=True),
        ),
        (
            "onset_all_matches",
            "Try all lexicon spans per term (not only first match) for arrhythmia onset",
            lambda: _run_eval(use_all_matches_onset=True),
        ),
        (
            "onset_accent_fold+all_matches",
            "Accent fold + all matches combined",
            lambda: _run_eval(accent_fold_onset=True, use_all_matches_onset=True),
        ),
        (
            "lex_fluter",
            "Lexicon typo alias: fluter",
            lambda: _run_eval(extra_lexicon_lines=["fluter"]),
        ),
        (
            "bare_fa_rvr",
            "bare_onset: fa rvr / fa con rvr",
            onset_add_bare(r"fa\s+(?:con\s+)?rvr", r"fa\s+rvr"),
        ),
        (
            "bare_surt_en_fa",
            "bare_onset: surt en fa / sale en fa",
            onset_add_bare(r"surt\s+en\s+fa", r"sale\s+en\s+fa", r"entra\s+en\s+fa"),
        ),
        (
            "bare_presenta_fa",
            "bare_onset: presenta episodio fa / presenta fa",
            onset_add_bare(r"presenta\s+episodio\s+fa", r"presenta\s+fa"),
        ),
        (
            "bare_segundo_episodio",
            "bare_onset: segundo episodio fa",
            onset_add_bare(r"segundo\s+episodio\s+fa", r"\bfa\s+po\b"),
        ),
        (
            "bare_acxfa",
            "bare_onset: acxfa / ac x fa",
            onset_add_bare(r"ac\s*x\s*fa", r"acxfa"),
        ),
        (
            "bare_fa_lpm",
            "bare_onset: fa + lpm/x'",
            onset_add_bare(r"fa\s+\d+\s*(?:lpm|x)"),
        ),
        (
            "bare_ritmo_fa",
            "bare_onset: ritmo fa / en ritmo de fa",
            onset_add_bare(r"ritmo\s+fa", r"en\s+ritmo\s+de\s+fa", r"paciente\s+en\s+fa"),
        ),
        (
            "prior_fa_preop_shorthand",
            "prior_fa: FA preop / preop FA (precision)",
            lambda: _run_eval(
                onset_patch=lambda d: _patch_arrhythmia_onset(
                    d,
                    add_prior=[r"\bfa\s+preop\b", r"preop.{0,40}\bfa\b", r"disf\s+ventricular\s+preop.{0,80}\bfa\b"],
                )
            ),
        ),
        (
            "lex_fa_parox",
            "Lexicon: FA parox / FA paroxistica",
            lambda: _run_eval(extra_lexicon_lines=["FA parox", "FA paroxistica", "FA paroxística"]),
        ),
        (
            "lex_fa_rapida",
            "Lexicon: FA rapida / FA rápida",
            lambda: _run_eval(extra_lexicon_lines=["FA rapida", "FA rápida"]),
        ),
    ]


def main() -> int:
    gold = _load_gold()
    rules = _register_rules()
    baseline = rules[0][2]()
    rows: list[dict[str, Any]] = []

    print(f"Baseline: P={baseline.precision:.4f} R={baseline.recall:.4f} F1={baseline.f1:.4f} "
          f"TP={baseline.tp} FP={baseline.fp} FN={baseline.fn}")

    for rule_id, desc, fn in rules[1:]:
        try:
            after = fn()
        except Exception as exc:
            print(f"FAIL {rule_id}: {exc}")
            continue
        changed = _patients_changed(baseline, after)
        ch = _classify_changes(baseline, after, gold, changed)
        delta_f1 = after.f1 - baseline.f1
        rows.append(
            {
                "rule_id": rule_id,
                "description": desc,
                "delta_f1": round(delta_f1, 6),
                "f1": round(after.f1, 6),
                "delta_tp": after.tp - baseline.tp,
                "delta_fp": after.fp - baseline.fp,
                "delta_fn": after.fn - baseline.fn,
                "n_changed": len(changed),
                "fn_fixed": ch["fn_fixed"],
                "fp_gain": ch["fp_gain"],
                "tp_lost": ch["tp_lost"],
                "keep_f1": delta_f1 > 0 and not ch["tp_lost"],
                "single_patient": len(changed) == 1,
            }
        )
        flag = "KEEP" if delta_f1 > 0 and not ch["tp_lost"] else ("REVIEW" if len(changed) == 1 else "skip")
        print(
            f"{rule_id:28} dF1={delta_f1:+.4f} TP{after.tp-baseline.tp:+d} FP{after.fp-baseline.fp:+d} "
            f"FN{after.fn-baseline.fn:+d} ch={len(changed)} {flag} "
            f"fn_fix={ch['fn_fixed'][:3]} fp+={ch['fp_gain'][:3]}"
        )

    out_dir = ROOT / "artifacts" / "analysis"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / "arrhythmia_rule_ablation.json"
    out_md = out_dir / "arrhythmia_rule_ablation_summary.md"

    winners = [r for r in rows if r["keep_f1"]]
    manual = [r for r in rows if r["single_patient"] and not r["keep_f1"] and r["n_changed"]]

    out_json.write_text(json.dumps({"baseline": baseline.__dict__, "rules": rows}, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# Arrhythmia rule ablation (train, benchmark_corregido)",
        "",
        f"Baseline: F1={baseline.f1:.4f} P={baseline.precision:.4f} R={baseline.recall:.4f} "
        f"(TP={baseline.tp} FP={baseline.fp} FN={baseline.fn})",
        "",
        "## Rules that improve F1 (candidate KEEP)",
        "",
    ]
    if winners:
        for r in sorted(winners, key=lambda x: -x["delta_f1"]):
            lines.append(
                f"- **{r['rule_id']}** (+{r['delta_f1']:.4f} F1): {r['description']} — "
                f"fn_fixed={r['fn_fixed']}, fp_gain={r['fp_gain']}"
            )
    else:
        lines.append("- _(none in isolation)_")

    lines.extend(["", "## Single-patient effect — manual review only", ""])
    for r in manual:
        lines.append(
            f"- `{r['rule_id']}`: dF1={r['delta_f1']:+.4f}, changed={r['fn_fixed'] or r['fp_gain'] or r['tp_lost']}"
        )

    lines.extend(["", "## All rules", "", "| rule | dF1 | dTP | dFP | dFN | n_chg |", "|------|-----|-----|-----|-----|-------|"])
    for r in sorted(rows, key=lambda x: -x["delta_f1"]):
        lines.append(
            f"| {r['rule_id']} | {r['delta_f1']:+.4f} | {r['delta_tp']:+d} | {r['delta_fp']:+d} | "
            f"{r['delta_fn']:+d} | {r['n_changed']} |"
        )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nWrote {out_json}\nWrote {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
