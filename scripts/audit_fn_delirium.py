#!/usr/bin/env python3
"""Audit FN patients for delirium: mentions in eval window + likely miss reason."""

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

from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from delirium_scales import scan_delirium_scales, load_delirium_scale_policy  # noqa: E402
from negex_engine import preprocess_clinical_note_text, safe_read_text  # noqa: E402

PATTERNS = [
    ("delirio", re.compile(r"(?i)\bdelirio?s?\b")),
    ("delirium_en", re.compile(r"(?i)\bdelirium\b|\bdelirious\b")),
    ("confusion", re.compile(r"(?i)\bconfusi[oó]n\b")),
    ("desorientacion", re.compile(r"(?i)\bdesorient")),
    (
        "sindrome_confusional",
        re.compile(r"(?i)s[ií]ndrome\s+confusional|estado\s+confusional\s+agudo"),
    ),
    ("alteracion_mental", re.compile(r"(?i)alteraci[oó]n\s+mental|estado\s+mental")),
    ("agitacion", re.compile(r"(?i)agitaci[oó]n|psicomotor")),
    ("fluctuacion", re.compile(r"(?i)fluctu")),
    ("inatencion", re.compile(r"(?i)inatenci[oó]n")),
    (
        "antipsicotico_delirio",
        re.compile(r"(?i)(?:haloperidol|risperidona|quetiapina|olanzapina)"),
    ),
    ("cam_icu", re.compile(r"(?i)cam\s*[- ]?\s*icu")),
    ("icdsc", re.compile(r"(?i)\bicdsc\b")),
    (
        "nudesc",
        re.compile(r"(?i)delirio\s*[- ]?\s*nudesc|puntuaci[oó]n\s+escala\s+delirio"),
    ),
    ("gcs_bajo", re.compile(r"(?i)\bgcs\s+(?:[0-9]|1[0-4])\b")),
]

ONSET_RX = re.compile(
    r"(?i)(de\s+novo|postoperator|perioperator|pod\d|ingreso\s+quir|"
    r"estado\s+confusional\s+agudo|s[ií]ndrome\s+confusional\s+agudo|"
    r"delirio\s+postoperator|agud[ao]|fluctu|inatenci[oó]n|cam\s*[- ]?\s*icu)"
)
HISTORY_RX = re.compile(
    r"(?i)(antecedentes?|historia\s+de|demencia|alzheimer|deterioro\s+cognitivo|"
    r"cr[oó]nic|de\s+base|portador|conocid[ao])"
)
NEGEX_HINT = re.compile(
    r"(?i)(?:sin\s+delirio|no\s+presenta\s+delirio|descartad[oa]\s+delirio|"
    r"negativ[oa]\s+para\s+delirio|posible\s+delirio|sospecha\s+de\s+delirio)"
)


def _best_snippets(text: str, limit: int = 4, pad: int = 110) -> list[dict]:
    found: list[dict] = []
    for pname, rx in PATTERNS:
        for m in rx.finditer(text):
            a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
            sn = re.sub(r"\s+", " ", text[a:b])
            ctx = text[max(0, m.start() - 90) : min(len(text), m.end() + 90)]
            score = {
                "delirio": 12,
                "delirium_en": 12,
                "sindrome_confusional": 11,
                "confusion": 8,
                "desorientacion": 8,
                "nudesc": 7,
                "cam_icu": 7,
                "icdsc": 7,
                "agitacion": 6,
                "alteracion_mental": 6,
                "antipsicotico_delirio": 5,
                "fluctuacion": 5,
                "inatencion": 5,
                "gcs_bajo": 4,
            }.get(pname, 4)
            if ONSET_RX.search(ctx):
                score += 2
            if HISTORY_RX.search(ctx):
                score -= 3
            if NEGEX_HINT.search(ctx):
                score -= 4
            found.append(
                {
                    "pattern": pname,
                    "match": m.group(0).strip(),
                    "snippet": sn,
                    "onset_near": bool(ONSET_RX.search(ctx)),
                    "history_near": bool(HISTORY_RX.search(ctx)),
                    "negex_hint_near": bool(NEGEX_HINT.search(ctx)),
                    "score": score,
                }
            )
    found.sort(key=lambda x: (-x["score"], x["pattern"]))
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


def _scale_summary(text: str, policy: dict) -> list[dict]:
    return [
        {
            "scale_id": s.scale_id,
            "polarity": s.polarity,
            "score": s.score,
            "snippet": s.snippet,
        }
        for s in scan_delirium_scales(text, policy)
    ]


def _infer_miss_reason(text: str, hits: list[dict], scales: list[dict]) -> str:
    if not text.strip():
        return "ventana_vacia"
    if not hits:
        if scales and all(s["polarity"] == "negative" for s in scales):
            return "solo_escala_negativa"
        return "sin_mencion_en_ventana"

    patterns = {h["pattern"] for h in hits}
    has_delirio = bool(patterns & {"delirio", "delirium_en", "sindrome_confusional"})
    has_weak = bool(patterns & {"confusion", "desorientacion", "alteracion_mental"})
    has_onset = any(h.get("onset_near") for h in hits)
    has_negex = any(h.get("negex_hint_near") for h in hits)

    if has_delirio and has_onset and not has_negex:
        return "mencion_fuerte_pipeline_miss"
    if has_weak and not has_onset:
        return "termino_debil_sin_onset"
    if has_negex:
        return "posible_negacion_o_incertidumbre"
    if scales and all(s["polarity"] == "negative" for s in scales) and not has_delirio:
        return "solo_escala_negativa"
    if "nudesc" in patterns and not has_delirio:
        nudesc_hits = [h for h in hits if h["pattern"] == "nudesc"]
        if nudesc_hits and not any(h.get("onset_near") for h in nudesc_hits):
            return "nudesc_sin_delirio_clinico"
    if has_weak and has_onset:
        return "termino_debil_con_onset_pipeline_miss"
    if has_delirio:
        return "delirio_sin_onset_o_filtrado"
    return "mencion_mixed_revisar"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--predictions",
        type=Path,
        default=ROOT
        / "artifacts/single_condition_eval/delirium/train/predictions.csv",
    )
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "artifacts/single_condition_eval/delirium/train/fn_audit_mentions.json",
    )
    ap.add_argument(
        "--fn_list",
        type=Path,
        default=ROOT
        / "artifacts/single_condition_eval/delirium/train/fn_list.txt",
    )
    ap.add_argument("--window_end", type=int, default=30)
    ap.add_argument(
        "--scale_policy",
        type=Path,
        default=ROOT / "rules" / "delirium_scale_policy.json",
    )
    args = ap.parse_args()

    pred = pd.read_csv(args.predictions)
    pred_col = (
        "prediction_combined"
        if "prediction_combined" in pred.columns
        else "prediction"
    )
    fn_ids = pred[(pred.y_true == 1) & (pred[pred_col] == 0)]["pseudo_id"].astype(str).tolist()
    surgery_dates = load_surgery_dates_by_patient()
    scale_policy = load_delirium_scale_policy(args.scale_policy)

    patients: list[dict] = []
    for pid in sorted(fn_ids, key=lambda x: int(x) if str(x).isdigit() else x):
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
        scales = _scale_summary(text_win, scale_policy) if text_win.strip() else []
        reason = _infer_miss_reason(text_win, hits, scales)
        best = hits[0] if hits else {}

        if not raw.strip():
            cat = "nota_ausente"
        elif not text_win.strip():
            cat = "ventana_vacia"
        elif hits:
            cat = "mencion_en_ventana"
        else:
            cat = "sin_mencion_en_ventana"

        patients.append(
            {
                "pseudo_id": pid,
                "categoria": cat,
                "motivo_probable": reason,
                "termino": best.get("match", ""),
                "tipo_patron": best.get("pattern", ""),
                "mejor_cita": best.get("snippet", ""),
                "contexto_onset": best.get("onset_near"),
                "contexto_cronico_ap": best.get("history_near"),
                "negex_hint": best.get("negex_hint_near"),
                "escalas": scales,
                "patrones_encontrados": sorted({h["pattern"] for h in hits}),
                "todas_citas": hits,
            }
        )

    summary = {
        "n_fn": len(patients),
        "by_category": dict(Counter(p["categoria"] for p in patients)),
        "by_motivo_probable": dict(Counter(p["motivo_probable"] for p in patients)),
        "predictions_path": str(args.predictions),
        "window_end_days": args.window_end,
        "patients": patients,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    args.fn_list.write_text("\n".join(fn_ids) + ("\n" if fn_ids else ""), encoding="utf-8")

    print(f"FN total: {summary['n_fn']}")
    print("By category:", json.dumps(summary["by_category"], ensure_ascii=False))
    print("By motivo:", json.dumps(summary["by_motivo_probable"], ensure_ascii=False, indent=2))
    print(f"Wrote {args.out}")
    print(f"Wrote {args.fn_list}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
