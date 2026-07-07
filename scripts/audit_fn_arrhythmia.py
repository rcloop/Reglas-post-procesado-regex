#!/usr/bin/env python3
"""Audit FN patients for arrhythmia: explicit mentions in eval window."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from negex_engine import preprocess_clinical_note_text, safe_read_text  # noqa: E402

PATTERNS = [
    ("arritmia", re.compile(r"(?i)\barritmias?\b")),
    (
        "fibrilacion_auricular",
        re.compile(
            r"(?i)\bfibrilaci[oó]n\s+auricular\b|\bfibrilaci[oó]\s+auricular\b|\bfib\s+auricular\b|"
            r"\bFA\s+r[aá]pida\b|\bFA\s+de\s+debut\b|\bFA\s+de\s+novo\b|\bFA\s+parox"
        ),
    ),
    (
        "fa_ecg",
        re.compile(
            r"(?i)(?:ECG|ritmo|entra\s+en|persiste\s+con|presenta)\s+.{0,25}\bFA\b|"
            r"\bFA\b.{0,20}(?:lpm|lx|amiodarona|anticoag)"
        ),
    ),
    (
        "fa_ap",
        re.compile(
            r"(?i)(?:AP|antecedentes|comorbilidades|Dx|diagn[oó]stico).{0,200}\bFA\b|"
            r"\bFA\b.{0,40}(?:sintrom|anticoag|tto)"
        ),
    ),
    (
        "flutter",
        re.compile(
            r"(?i)\bfl[uú]ter\s+auricular\b|\bfl[uú]ter\b|\bflutter\b"
        ),
    ),
    ("taquicardia", re.compile(r"(?i)\btaquicardia\s+(?:ventricular|supraventricular)\b")),
    (
        "bloqueo_av",
        re.compile(
            r"(?i)\bbloqueo\s+(?:auriculoventricular|AV|card[ií]aco)\s+de\s+(?:segundo|tercer)\s+grado\b"
        ),
    ),
    ("arrhythmia_en", re.compile(r"(?i)\b(?:cardiac\s+)?arrhythmias?\b")),
    ("disritmia", re.compile(r"(?i)\bdisritmias?\s+card")),
]

ONSET_RX = re.compile(
    r"(?i)(de\s+novo|nueva\s+aparici|postoperator|perioperator|de\s+debut|episodio\s+de\s+fa)"
)
HISTORY_RX = re.compile(
    r"(?i)(antecedentes?|historia\s+de|cr[oó]nic|de\s+base|portador|en\s+tto)"
)


def _best_snippets(text: str, limit: int = 3, pad: int = 110) -> list[dict]:
    found: list[dict] = []
    for pname, rx in PATTERNS:
        for m in rx.finditer(text):
            a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
            sn = re.sub(r"\s+", " ", text[a:b])
            ctx = text[max(0, m.start() - 80) : min(len(text), m.end() + 80)]
            found.append(
                {
                    "pattern": pname,
                    "match": m.group(0).strip(),
                    "snippet": sn,
                    "onset_near": bool(ONSET_RX.search(ctx)),
                    "history_near": bool(HISTORY_RX.search(ctx)),
                    "score": (
                        10
                        if pname == "arritmia"
                        else 9
                        if "fibrilacion" in pname
                        else 8
                        if pname in ("flutter", "bloqueo_av", "taquicardia")
                        else 6
                        if pname == "fa_ecg"
                        else 4
                    )
                    + (2 if ONSET_RX.search(ctx) else 0)
                    - (3 if HISTORY_RX.search(ctx) else 0),
                }
            )
    found.sort(key=lambda x: -x["score"])
    out: list[dict] = []
    seen: set[str] = set()
    for f in found:
        key = f["snippet"][:60]
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
        if len(out) >= limit:
            break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--predictions",
        type=Path,
        default=ROOT / "artifacts/arrhythmia_eval/arrhythmia/train/predictions.csv",
    )
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "artifacts/arrhythmia_eval/arrhythmia/train/fn_audit_mentions.json",
    )
    ap.add_argument("--window_end", type=int, default=30)
    args = ap.parse_args()

    pred = pd.read_csv(args.predictions)
    fn_ids = pred[(pred.y_true == 1) & (pred.prediction == 0)]["pseudo_id"].astype(str).tolist()
    surgery_dates = load_surgery_dates_by_patient()

    patients: list[dict] = []
    for pid in sorted(fn_ids, key=lambda x: int(x) if x.isdigit() else x):
        raw_path = args.docs_dir / f"{pid}.txt"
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
        if not raw.strip():
            cat = "ventana_vacia" if not text_win.strip() else "sin_mencion_en_ventana"
        elif not text_win.strip():
            cat = "ventana_vacia"
        elif hits:
            cat = "mencion_explicita"
        else:
            cat = "sin_mencion_en_ventana"

        best = hits[0] if hits else {}
        patients.append(
            {
                "pseudo_id": pid,
                "categoria": cat,
                "termino": best.get("match", ""),
                "tipo_patron": best.get("pattern", ""),
                "mejor_cita": best.get("snippet", ""),
                "contexto_de_novo": best.get("onset_near"),
                "contexto_cronico_ap": best.get("history_near"),
                "todas_citas": hits,
            }
        )

    from collections import Counter

    summary = {
        "n_fn": len(patients),
        "by_category": dict(Counter(p["categoria"] for p in patients)),
        "patients": patients,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary["by_category"], indent=2))
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
