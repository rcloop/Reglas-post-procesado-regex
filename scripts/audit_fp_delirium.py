#!/usr/bin/env python3
"""Audit FP patients for delirium: pipeline triggers + clinical context in eval window."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from concept_composition import find_composition_spans, load_compose_config  # noqa: E402
from delirium_scales import load_delirium_scale_policy, scan_delirium_scales  # noqa: E402
from negex_engine import (  # noqa: E402
    build_negex_patterns,
    build_spacy_docs,
    load_negex_config,
    load_terms_file,
    normalize_terms_with_map,
    predict_documents,
    preprocess_clinical_note_text,
    safe_read_text,
    DocRecord,
)
from onset_filter import apply_slug_onset_policy, load_onset_policy  # noqa: E402
from delirium_scales import apply_delirium_scales_doc, apply_functional_only_lexicon_filter  # noqa: E402

# Shared patterns with audit_fn_delirium.py
PATTERNS = [
    ("delirio", re.compile(r"(?i)\bdelirio?s?\b")),
    ("delirium_en", re.compile(r"(?i)\bdelirium\b|\bdelirious\b")),
    ("confusion", re.compile(r"(?i)\bconfusi[oó]n\b")),
    ("desorientacion", re.compile(r"(?i)\bdesorient")),
    (
        "sindrome_confusional",
        re.compile(r"(?i)s[ií]ndrome\s+confusional|estado\s+confusional\s+agudo"),
    ),
    ("confusional", re.compile(r"(?i)\bconfusional\b")),
    ("sindrome_cerebral", re.compile(r"(?i)s[ií]ndrome\s+cerebral")),
    ("agitacion", re.compile(r"(?i)agitaci[oó]n|psicomotor")),
    ("fluctuacion", re.compile(r"(?i)fluctu")),
    (
        "nudesc",
        re.compile(r"(?i)delirio\s*[- ]?\s*nudesc|puntuaci[oó]n\s+escala\s+delirio"),
    ),
    ("cam_icu", re.compile(r"(?i)cam\s*[- ]?\s*icu")),
    ("icdsc", re.compile(r"(?i)\bicdsc\b")),
]

HISTORY_RX = re.compile(
    r"(?i)(antecedentes?|historia\s+de|demencia|alzheimer|deterioro\s+cognitivo|"
    r"cr[oó]nic|de\s+base|portador|conocid[ao])"
)
NEGEX_HINT = re.compile(
    r"(?i)(?:sin\s+delirio|no\s+presenta\s+delirio|descartad[oa]\s+delirio|"
    r"negativ[oa]\s+para\s+delirio|posible\s+delirio|sospecha\s+de\s+delirio)"
)
UNCERTAINTY_HINT = re.compile(
    r"(?i)(?:posible|probable|sospecha|descartar|a\s+descartar|sin\s+evidencia)"
)


def _best_snippets(text: str, limit: int = 5, pad: int = 110) -> list[dict]:
    found: list[dict] = []
    for pname, rx in PATTERNS:
        for m in rx.finditer(text):
            a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
            ctx = text[max(0, m.start() - 90) : min(len(text), m.end() + 90)]
            found.append(
                {
                    "pattern": pname,
                    "match": m.group(0).strip(),
                    "snippet": re.sub(r"\s+", " ", text[a:b]),
                    "history_near": bool(HISTORY_RX.search(ctx)),
                    "negex_hint_near": bool(NEGEX_HINT.search(ctx)),
                    "uncertainty_near": bool(UNCERTAINTY_HINT.search(ctx)),
                }
            )
    found.sort(key=lambda x: x["pattern"])
    out: list[dict] = []
    seen: set[str] = set()
    for f in found:
        key = f["snippet"][:70]
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
        if len(out) >= limit:
            break
    return out


def _pipeline_positives(
    text: str,
    *,
    raw_terms: list[str],
    compose_cfg,
    onset_by_slug: dict,
    scale_policy: dict,
) -> tuple[list[str], list[str], list[str]]:
    """Return (raw_positives, after_onset, final_positives) for one document."""
    import spacy
    from condition_detector import normalize_doc_spacy_lemma
    from nltk.stem import SnowballStemmer

    nlp = spacy.blank("es")
    stemmer = SnowballStemmer("spanish")
    dictionary, norm_to_raw = normalize_terms_with_map(
        raw_terms, nlp, norm_mode="lemma", stemmer=stemmer
    )
    negex = build_negex_patterns(load_negex_config(ROOT / "rules" / "negex_mes_es.json"))
    rec = DocRecord(patient_id="_", label=0, file_name="_", text=text, preoperative_text="")
    doc_sp = build_spacy_docs([rec], nlp)[0]
    norm = normalize_doc_spacy_lemma(doc_sp)
    dp = predict_documents(
        records=[rec],
        docs_spacy=[doc_sp],
        normalized_docs=[norm],
        dictionary_terms=sorted(dictionary),
        norm_to_raw_forms=norm_to_raw,
        negex_patterns=negex,
        fuzzy_config=None,
        context_patterns=None,
        doc_contexts=None,
        mention_filters=None,
        compose_config=compose_cfg,
    )[0]
    raw_pos = list(dp.positives)
    after_onset = apply_slug_onset_policy(
        "delirium", text, raw_pos, norm_to_raw, onset_by_slug
    )
    final = apply_delirium_scales_doc(
        "delirium", text, after_onset, norm_to_raw, scale_policy
    )
    final = apply_functional_only_lexicon_filter(
        "delirium",
        text,
        final,
        norm_to_raw,
    )
    return raw_pos, after_onset, final


def _infer_fp_reason(
    *,
    final_positives: list[str],
    raw_positives: list[str],
    hits: list[dict],
    scales: list[dict],
) -> str:
    pos = set(final_positives)
    raw = set(raw_positives)
    patterns = {h["pattern"] for h in hits}

    if "__composition__" in pos:
        if patterns & {"sindrome_confusional", "confusional", "sindrome_cerebral"}:
            return "composicion_sindrome_confusional"
        return "composicion_otra"

    if pos & {"delirio", "delirium", "delirio agudo", "delirium symptom"} or patterns & {
        "delirio",
        "delirium_en",
    }:
        if any(h.get("negex_hint_near") for h in hits):
            return "delirio_con_hint_negacion_incertidumbre"
        if any(h.get("history_near") for h in hits):
            return "delirio_contexto_cronico_ap"
        return "lexicon_delirio_fuerte"

    if pos & {"confusion", "desorientacion"}:
        return "termino_debil_con_onset"

    if "nudesc" in patterns and "delirio" not in patterns:
        return "mencion_escala_nudesc_sin_delirio_clinico"

    if scales and not pos:
        return "escala_filtrada_pero_otro_trigger"

    if not hits and not pos:
        return "sin_mencion_auditoria_pipeline_positivo"

    if any(h.get("uncertainty_near") for h in hits):
        return "mencion_incertidumbre"

    return "otro_revisar"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--predictions",
        type=Path,
        default=ROOT / "artifacts/single_condition_eval/delirium/train/predictions.csv",
    )
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "artifacts/single_condition_eval/delirium/train/fp_audit_mentions.json",
    )
    ap.add_argument(
        "--fp_list",
        type=Path,
        default=ROOT / "artifacts/single_condition_eval/delirium/train/fp_list.txt",
    )
    ap.add_argument("--window_end", type=int, default=30)
    args = ap.parse_args()

    pred = pd.read_csv(args.predictions)
    pred_col = (
        "prediction_combined"
        if "prediction_combined" in pred.columns
        else "prediction"
    )
    fp_ids = pred[(pred.y_true == 0) & (pred[pred_col] == 1)]["pseudo_id"].astype(str).tolist()

    surgery_dates = load_surgery_dates_by_patient()
    compose_cfg = load_compose_config(ROOT / "lexicons/delirium.compose.json")
    onset_by_slug = load_onset_policy(ROOT / "rules/complication_onset_policy.json")
    scale_policy = load_delirium_scale_policy()
    raw_terms = load_terms_file(ROOT / "lexicons/delirium.txt")

    patients: list[dict] = []
    for pid in sorted(fp_ids, key=lambda x: int(x) if str(x).isdigit() else x):
        raw_path = args.docs_dir / f"{pid}.txt"
        if not raw_path.exists():
            raw_path = args.docs_dir / f"{str(pid).zfill(8)}.txt"
        raw = safe_read_text(raw_path) if raw_path.exists() else ""
        text_win = (
            preprocess_clinical_note_text(
                raw,
                patient_id=pid,
                surgery_dates=surgery_dates,
                filter_from_surgery_date=True,
                window_start_offset_days=0,
                window_end_offset_days=args.window_end,
            )
            if raw
            else ""
        )
        hits = _best_snippets(text_win) if text_win.strip() else []
        scales = [
            {
                "scale_id": s.scale_id,
                "polarity": s.polarity,
                "score": s.score,
                "snippet": s.snippet,
            }
            for s in scan_delirium_scales(text_win, scale_policy)
        ] if text_win.strip() else []

        raw_pos, after_onset, final_pos = (
            _pipeline_positives(
                text_win,
                raw_terms=raw_terms,
                compose_cfg=compose_cfg,
                onset_by_slug=onset_by_slug,
                scale_policy=scale_policy,
            )
            if text_win.strip()
            else ([], [], [])
        )

        comp_spans = (
            find_composition_spans(text_win, compose_cfg) if text_win.strip() else []
        )
        comp_labels = [list(c) for c in comp_spans[:3]]

        reason = _infer_fp_reason(
            final_positives=final_pos,
            raw_positives=raw_pos,
            hits=hits,
            scales=scales,
        )
        best = hits[0] if hits else {}

        patients.append(
            {
                "pseudo_id": pid,
                "motivo_probable": reason,
                "positivos_pipeline": {
                    "raw": raw_pos,
                    "tras_onset": after_onset,
                    "final": final_pos,
                },
                "composicion_spans": comp_labels,
                "termino": best.get("match", ""),
                "tipo_patron": best.get("pattern", ""),
                "mejor_cita": best.get("snippet", ""),
                "negex_hint": best.get("negex_hint_near"),
                "contexto_cronico_ap": best.get("history_near"),
                "escalas": scales,
                "patrones_encontrados": sorted({h["pattern"] for h in hits}),
                "todas_citas": hits,
            }
        )

    summary = {
        "n_fp": len(patients),
        "by_motivo_probable": dict(Counter(p["motivo_probable"] for p in patients)),
        "by_positivo_final": dict(
            Counter(
                term
                for p in patients
                for term in (p.get("positivos_pipeline") or {}).get("final") or []
            )
        ),
        "predictions_path": str(args.predictions),
        "window_end_days": args.window_end,
        "patients": patients,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    args.fp_list.write_text("\n".join(fp_ids) + ("\n" if fp_ids else ""), encoding="utf-8")

    print(f"FP total: {summary['n_fp']}")
    print("By motivo:", json.dumps(summary["by_motivo_probable"], ensure_ascii=False, indent=2))
    print("By termino final:", json.dumps(summary["by_positivo_final"], ensure_ascii=False, indent=2))
    print(f"Wrote {args.out}")
    print(f"Wrote {args.fp_list}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
