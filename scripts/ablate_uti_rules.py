#!/usr/bin/env python3
"""Ablate UTI rule candidates one-by-one; report F1 delta and patients affected."""

from __future__ import annotations

import copy
import json
import shutil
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

from benchmark_mapping import (  # noqa: E402
    combined_benchmark_label,
    load_benchmark_mapping,
    load_surgery_dates_by_patient,
    positive_benchmark_series,
)
from concept_composition import load_compose_config  # noqa: E402
from condition_detector import SPACY_MODEL, normalize_doc_spacy_lemma  # noqa: E402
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

SLUG = "urinary_tract_infection"
SPLIT = "train"
LEX_PATH = ROOT / "lexicons" / f"{SLUG}.txt"
COMPOSE_PATH = ROOT / "lexicons" / f"{SLUG}.compose.json"
ONSET_PATH = ROOT / "rules" / "complication_onset_policy.json"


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


def _load_gold() -> pd.DataFrame:
    mapping = load_benchmark_mapping(ROOT / "configs" / "benchmark_to_slug.json")
    bench = pd.read_csv(
        ROOT / "data" / "benchmark" / "benchmark.csv",
        sep=mapping.get("benchmark_separator", ";"),
        encoding=mapping.get("benchmark_csv_encoding", "cp1252"),
    )
    pid_col = mapping.get("patient_id_column", "pseudo id")
    bench = bench.drop_duplicates(subset=[pid_col], keep="first")
    bcols = [m["benchmark_column"] for m in mapping["mappings"] if m["slug"] == SLUG]
    y = positive_benchmark_series(bench, bcols, _is_positive_benchmark)
    out = pd.DataFrame({"pseudo_id": bench[pid_col].astype(str), "y_true": y.astype(int)})
    return out.set_index("pseudo_id")


def _run_eval(
    *,
    extra_lexicon_lines: list[str] | None = None,
    compose_patch: Callable[[dict], dict] | None = None,
    onset_patch: Callable[[dict], dict] | None = None,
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
        benchmark_path=ROOT / "data" / "benchmark" / "benchmark.csv",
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
        benchmark_path=ROOT / "data" / "benchmark" / "benchmark.csv",
        surgery_corrections_path=surgery_corrections_path,
        spacy_model=spacy_model,
        norm_mode=norm_mode,
    )
    cache_file = cache_path_for_key(cache_dir, cache_key)
    cached = load_preprocess_cache(cache_file)
    if cached is None:
        raise RuntimeError(f"Missing preprocess cache: {cache_file}")
    records, docs_spacy, norm_docs, _meta = cached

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
                block_dates, sd,
                start_offset_days=window_start,
                end_offset_days=window_end,
            )
            mention_filters.append(combine_span_filters(wf, make_course_header_span_filter(rec.text), None))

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

    gold = _load_gold()
    split_ids = [str(pid) for pid in patient_ids if str(pid) in gold.index]
    y_true = gold.loc[split_ids, "y_true"]
    y_pred = pd.Series([pred_map.get(pid, 0) for pid in split_ids], index=split_ids)
    return _metrics(y_true, y_pred)


def _patients_changed(before: EvalResult, after: EvalResult) -> list[str]:
    changed = []
    for pid in before.predictions:
        if before.predictions.get(pid) != after.predictions.get(pid):
            changed.append(pid)
    return changed


def _classify_changes(
    before: EvalResult, after: EvalResult, gold: pd.Series, changed: list[str]
) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"tp_gain": [], "fp_gain": [], "fn_fixed": [], "tp_lost": [], "tn_lost": []}
    for pid in changed:
        yt = int(gold.loc[pid])
        b = before.predictions[pid]
        a = after.predictions[pid]
        if yt == 1 and b == 0 and a == 1:
            out["fn_fixed"].append(pid)
        elif yt == 1 and b == 1 and a == 0:
            out["tp_lost"].append(pid)
        elif yt == 0 and b == 0 and a == 1:
            out["fp_gain"].append(pid)
        elif yt == 0 and b == 1 and a == 0:
            out["tn_lost"].append(pid)  # precision gain
        elif yt == 1 and b == 1 and a == 1:
            pass
    return out


RULES: list[tuple[str, str, Callable[..., Any]]] = []


def _register_rules() -> None:
    global RULES

    def lex(*lines: str):
        return {"extra_lexicon_lines": list(lines)}

    RULES = [
        (
            "lex_disuria",
            "Add lexicon: disuria",
            lambda: _run_eval(extra_lexicon_lines=["disuria"]),
        ),
        (
            "lex_cistitis",
            "Add lexicon: cistitis",
            lambda: _run_eval(extra_lexicon_lines=["cistitis"]),
        ),
        (
            "lex_bacteriuria",
            "Add lexicon: bacteriuria",
            lambda: _run_eval(extra_lexicon_lines=["bacteriuria"]),
        ),
        (
            "lex_urocultivo_positivo",
            "Add lexicon: urocultivo positivo",
            lambda: _run_eval(extra_lexicon_lines=["urocultivo positivo"]),
        ),
        (
            "lex_orina_positiva",
            "Add lexicon: orina positiva",
            lambda: _run_eval(extra_lexicon_lines=["orina positiva"]),
        ),
        (
            "lex_micro_bundle",
            "Add lexicon: disuria + cistitis + urocultivo positivo + orina positiva",
            lambda: _run_eval(
                extra_lexicon_lines=[
                    "disuria",
                    "cistitis",
                    "urocultivo positivo",
                    "orina positiva",
                ]
            ),
        ),
        (
            "compose_no_acronym_singletons",
            "Remove itu/ivu/uti from singleton_heads",
            lambda: _run_eval(
                compose_patch=lambda d: {
                    **d,
                    "singleton_heads": [
                        x
                        for x in d.get("singleton_heads", [])
                        if x not in {"itu", "ivu", "uti", "utis"}
                    ],
                }
            ),
        ),
        (
            "compose_weak_acronyms",
            "weak_literals: itu, ivu, uti (no acronym singletons)",
            lambda: _run_eval(
                compose_patch=lambda d: {
                    **d,
                    "weak_literals": sorted(set(d.get("weak_literals", [])) | {"itu", "ivu", "uti"}),
                    "singleton_heads": [
                        x
                        for x in d.get("singleton_heads", [])
                        if x not in {"itu", "ivu", "uti", "utis"}
                    ],
                }
            ),
        ),
        (
            "compose_excl_urocultivo_pendiente",
            "Excluder: urocultivo en curso/pendiente/solicitado",
            lambda: _run_eval(
                compose_patch=lambda d: {
                    **d,
                    "excluders": list(d.get("excluders", []))
                    + [r"urocultivo.{0,30}(?:en curso|pendiente|solicitad)"],
                }
            ),
        ),
        (
            "compose_excl_antecedente_itu",
            "Excluder: antecedente ... ITU/urinaria",
            lambda: _run_eval(
                compose_patch=lambda d: {
                    **d,
                    "excluders": list(d.get("excluders", []))
                    + [r"antecedent.{0,80}(?:itu|ivu|infecci[oó]n urinaria|infecci[oó]n del tracto urinario)"],
                }
            ),
        ),
        (
            "compose_excl_cronica",
            "Excluder: cronica + cistitis/pielonefritis/itu",
            lambda: _run_eval(
                compose_patch=lambda d: {
                    **d,
                    "excluders": list(d.get("excluders", []))
                    + [r"cr[oó]nic[ao].{0,25}(?:cistitis|pielonefritis|itu|ivu)"],
                }
            ),
        ),
        (
            "onset_itu_slug",
            "UTI-specific onset: reject chronic/historical ITU mentions",
            lambda: _run_eval(
                onset_patch=lambda d: {
                    **d,
                    "slugs": {
                        **d.get("slugs", {}),
                        SLUG: {
                            "window_chars": 90,
                            "always_count_literals": [
                                "urocultivo positivo",
                                "orina positiva",
                                "infección urinaria",
                                "infeccion urinaria",
                                "ITU",
                                "IVU",
                            ],
                            "acute_override_patterns": [
                                "urocultivo.{0,40}(?:positiv|crecimiento)",
                                "orina.{0,40}positiv",
                                "sedimento.{0,40}(?:leucocit|patol[oó]gic)",
                                "inicio.{0,40}(?:ertapenem|ciprofloxacino|ceftriaxona|piperacilina)",
                                "s[ií]ndrome febril",
                                "pico febril",
                                "postoperator",
                                "de novo",
                                "nueva infecci[oó]n",
                            ],
                            "history_patterns": [
                                "antecedentes? de",
                                "antecedent.{0,10}(?:de|d')",
                                "historia de",
                                "portador de",
                                "cr[oó]nic[ao]",
                                "de base",
                                "habitual",
                                "al \\d{1,2}/\\d{4}",
                            ],
                            "historical_narrative_patterns": [
                                "antecedent.{0,40}(?:itu|ivu|infecci[oó]n urinaria)",
                                "hdom per itu",
                                "ingr[eé]s fins",
                            ],
                        },
                    },
                }
            ),
        ),
    ]


def main() -> int:
    _register_rules()
    print("Loading baseline...")
    baseline = _run_eval()
    gold = _load_gold()
    print(
        f"BASELINE  F1={baseline.f1:.4f} P={baseline.precision:.4f} R={baseline.recall:.4f} "
        f"TP={baseline.tp} FP={baseline.fp} FN={baseline.fn}"
    )
    print()

    results: list[dict[str, Any]] = []
    for rule_id, desc, runner in RULES:
        try:
            after = runner()
        except Exception as exc:
            print(f"[{rule_id}] ERROR: {exc}")
            continue
        changed = _patients_changed(baseline, after)
        delta_f1 = after.f1 - baseline.f1
        changes = _classify_changes(baseline, after, gold, changed)
        keep = delta_f1 > 0 and len(changed) > 1
        row = {
            "rule_id": rule_id,
            "description": desc,
            "f1": after.f1,
            "delta_f1": delta_f1,
            "precision": after.precision,
            "recall": after.recall,
            "tp": after.tp,
            "fp": after.fp,
            "fn": after.fn,
            "n_changed": len(changed),
            "changed_ids": changed,
            "changes": changes,
            "keep": keep,
        }
        results.append(row)
        flag = "KEEP" if keep else ("SKIP(1pt)" if len(changed) == 1 else "DROP")
        print(
            f"[{rule_id}] {flag}  dF1={delta_f1:+.4f}  "
            f"TP={after.tp} FP={after.fp} FN={after.fn}  changed={len(changed)}  {desc}"
        )
        if changed:
            print(f"         ids: {', '.join(changed)}")
            if changes["fn_fixed"]:
                print(f"         fn_fixed: {changes['fn_fixed']}")
            if changes["fp_gain"]:
                print(f"         new_fp: {changes['fp_gain']}")
            if changes["tp_lost"]:
                print(f"         tp_lost: {changes['tp_lost']}")

    out_path = ROOT / "artifacts" / "analysis" / "uti_rule_ablation.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {out_path}")
    kept = [r for r in results if r["keep"]]
    print(f"Rules to keep ({len(kept)}): {[r['rule_id'] for r in kept]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
