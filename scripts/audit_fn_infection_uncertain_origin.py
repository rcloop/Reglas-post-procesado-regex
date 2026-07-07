#!/usr/bin/env python3
"""Audit FN patients for infection_uncertain_origin: explicit mentions in eval window."""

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
    ("sepsis", re.compile(r"(?i)\bsepsis\b|\bs[eè]psia\b")),
    (
        "choque_septico",
        re.compile(
            r"(?i)\bchoque\s+s[eé]ptic|\bshock\s+septic|\bseptic\s+shock|"
            r"\bsepticemic\s+shock|\bseptica?emic\s+shock|\bshock\s+end[oó]toxic"
        ),
    ),
    (
        "origen_incierto",
        re.compile(
            r"(?i)\binfecci[oó]n\s+de\s+origen\s+incierto|"
            r"\borigen\s+incierto|"
            r"\bfoco\s+(?:no\s+identificad|desconocid|incierto)|"
            r"\bsin\s+foco\s+(?:identificad|confirmad|claro)"
        ),
    ),
    (
        "infeccion_sistemica",
        re.compile(
            r"(?i)\binfecci[oó]n\s+sist[eé]mica|\bsystemic\s+infection|"
            r"\bbloodstream\s+infection|\binfecci[oó]n\s+del\s+torrente\s+sangu[ií]neo"
        ),
    ),
    (
        "septicemia",
        re.compile(r"(?i)\bsepticemia\b|\bseptica?emia\b"),
    ),
    (
        "sirs_infeccion",
        re.compile(
            r"(?i)s[ií]ndrome\s+de\s+respuesta\s+inflamatoria\s+sist[eé]mica.*infecci|"
            r"\bsirs\b.{0,40}\binfecci"
        ),
    ),
    (
        "bacteriemia",
        re.compile(r"(?i)\bbacteriemia\b|\bbacteremia\b"),
    ),
    (
        "sospecha_sepsis",
        re.compile(
            r"(?i)sospecha\s+(?:de\s+)?(?:sepsis|infecci[oó]n\s+sist[eé]mica)|"
            r"(?:probable|posible)\s+sepsis"
        ),
    ),
    (
        "hemocultivo_positivo",
        re.compile(
            r"(?i)(?:hemocultivo|blood\s+culture).{0,80}(?:positiv|crecimiento|"
            r"crece|aislamiento)|(?:positiv|crecimiento).{0,80}(?:hemocultivo|blood\s+culture)"
        ),
    ),
]

FOCUSED_INFECTION = re.compile(
    r"(?i)(sepsis|s[eè]psia|septic|bacteriem|hemocultiv|infecci[oó]n|fiebre|"
    r"lactato|noradrenalina|vasopresor|origen\s+incierto|foco\s+no)"
)
UNCERTAINTY_RX = re.compile(
    r"(?i)(origen\s+incierto|foco\s+(?:no|desconocid)|sin\s+foco|"
    r"origen\s+desconocid|no\s+identificad[ao])"
)
SHOCK_RX = re.compile(r"(?i)(choque\s+s[eé]ptic|shock\s+septic|septic\s+shock|noradrenalina|vasopresor)")


def _best_snippets(text: str, limit: int = 3, pad: int = 110) -> list[dict]:
    found: list[dict] = []
    for pname, rx in PATTERNS:
        for m in rx.finditer(text):
            a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
            sn = re.sub(r"\s+", " ", text[a:b])
            ctx = text[max(0, m.start() - 80) : min(len(text), m.end() + 80)]
            score = {
                "sepsis": 10,
                "choque_septico": 10,
                "origen_incierto": 11,
                "infeccion_sistemica": 9,
                "septicemia": 9,
                "sospecha_sepsis": 8,
                "sirs_infeccion": 7,
                "bacteriemia": 6,
                "hemocultivo_positivo": 5,
            }.get(pname, 5)
            if UNCERTAINTY_RX.search(ctx):
                score += 2
            if SHOCK_RX.search(ctx):
                score += 1
            found.append(
                {
                    "pattern": pname,
                    "match": m.group(0).strip(),
                    "snippet": sn,
                    "origen_incierto_near": bool(UNCERTAINTY_RX.search(ctx)),
                    "shock_near": bool(SHOCK_RX.search(ctx)),
                    "score": score,
                }
            )
    found.sort(key=lambda x: (-x["score"], x["pattern"]))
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
        default=ROOT
        / "artifacts/single_condition_eval/infection_uncertain_origin/train/predictions.csv",
    )
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT
        / "artifacts/single_condition_eval/infection_uncertain_origin/train/fn_audit_mentions.json",
    )
    ap.add_argument(
        "--fn_list",
        type=Path,
        default=ROOT
        / "artifacts/single_condition_eval/infection_uncertain_origin/train/fn_list.txt",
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
            cat = "sin_nota"
        elif not text_win.strip():
            cat = "ventana_vacia"
        elif hits:
            cat = "mencion_explicita"
        elif FOCUSED_INFECTION.search(text_win):
            cat = "mencion_parcial"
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
                "origen_incierto_cerca": best.get("origen_incierto_near"),
                "shock_cerca": best.get("shock_near"),
                "todas_citas": hits,
            }
        )

    from collections import Counter

    summary = {
        "n_fn": len(patients),
        "by_category": dict(Counter(p["categoria"] for p in patients)),
        "by_pattern": dict(
            Counter(p["tipo_patron"] for p in patients if p["tipo_patron"])
        ),
        "patients": patients,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines: list[str] = []
    for p in patients:
        if p["categoria"] == "mencion_explicita":
            cite = (p["mejor_cita"] or "")[:200]
            lines.append(f"{p['pseudo_id']}\t{p['termino']}\t{p['tipo_patron']}\t{cite}")
    lines.append("---SIN---")
    for p in patients:
        if p["categoria"] != "mencion_explicita":
            extra = ""
            if p["categoria"] == "mencion_parcial" and p["mejor_cita"]:
                extra = f"\t{(p['mejor_cita'] or '')[:120]}"
            lines.append(f"{p['pseudo_id']}\t{p['categoria']}{extra}")
    args.fn_list.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(json.dumps(summary["by_category"], indent=2))
    print(json.dumps(summary["by_pattern"], indent=2))
    print(f"Wrote {args.out}")
    print(f"Wrote {args.fn_list}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
