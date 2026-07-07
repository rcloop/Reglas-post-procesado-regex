#!/usr/bin/env python3
"""
Compare arrhythmia metrics: current pipeline vs simplified rule
「FA/flutter in postop eval window AND absent from preop chart (6m) → positive」.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from build_arrhythmia_error_audit import FALSE_FRIEND, SERVICE_NOISE  # noqa: E402
from negex_engine import (  # noqa: E402
    _lookup_surgery_date_local,
    chart_text_before_surgery,
    preprocess_clinical_note_text,
    safe_read_text,
)

ANY_RHYTHM = re.compile(
    r"(?i)\b(?:fa\b|fibrilaci[oó]n\s+auricular|fl[uú]ter\s+auricular|"
    r"flutter\s+auricular|fibrilaci[oó]\s+auricular)\b"
)
FA_TOKEN = re.compile(r"(?i)\bfa\b")


def _fa_false_friend(text: str, start: int, end: int) -> bool:
    a, b = max(0, start - 80), min(len(text), end + 80)
    sn = text[a:b]
    if FALSE_FRIEND.search(sn):
        return True
    if SERVICE_NOISE.search(sn) and not re.search(
        r"(?i)\bfa\s+(?:r[aá]pida|de\s|parox|anticoag|cr[oò]nic)|"
        r"fibrilaci[oó]n\s+auricular|ecg\s+en\s+fa",
        sn,
    ):
        return True
    if re.search(r"(?i)(?:hora|intervinguda|setmana)\s+fa\b", sn):
        return True
    return False


def has_qualifying_fa_postop(text: str, *, fibrillation_only: bool = False) -> bool:
    if not text.strip():
        return False
    if SERVICE_NOISE.search(text) and not re.search(
        r"(?i)\bfa\b|fibrilaci[oó]n\s+auricular", text
    ):
        pass
    rx = ANY_RHYTHM if fibrillation_only else FA_TOKEN  # False = solo token FA
    for m in rx.finditer(text):
        if _fa_false_friend(text, m.start(), m.end()):
            continue
        if SERVICE_NOISE.search(text[max(0, m.start() - 120) : m.end() + 40]):
            if m.group(0).lower() == "fa" and not re.search(
                r"(?i)(?:ecg|ritmo|entra|presenta|episodio).{0,30}\bfa\b",
                text[max(0, m.start() - 60) : m.end() + 30],
            ):
                continue
        return True
    return False


def has_fa_preop(raw: str, pid: str, sd: dict) -> bool:
    cut = _lookup_surgery_date_local(sd, pid)
    if cut is None:
        return False
    pre = chart_text_before_surgery(raw, cut)
    return bool(ANY_RHYTHM.search(pre))


def metrics(y_true: pd.Series, y_pred: pd.Series) -> dict:
    y_true = y_true.astype(int)
    y_pred = y_pred.astype(int)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
        "prevalence_pred": round(y_pred.mean(), 4),
    }


def main() -> int:
    pred_path = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/predictions.csv"
    if not pred_path.exists():
        print(f"Missing {pred_path}; run eval first.", file=sys.stderr)
        return 1

    pred = pd.read_csv(pred_path)
    sd = load_surgery_dates_by_patient()
    docs = ROOT / "data/notes_train"

    rows = []
    for _, r in pred.iterrows():
        pid = str(r.pseudo_id)
        path = docs / f"{pid}.txt"
        raw = safe_read_text(path) if path.exists() else ""
        post = (
            preprocess_clinical_note_text(raw, patient_id=pid, surgery_dates=sd)
            if raw
            else ""
        )
        pre_fa = has_fa_preop(raw, pid, sd) if raw else False
        post_fa_token = has_qualifying_fa_postop(post, fibrillation_only=False)
        post_fa_any = has_qualifying_fa_postop(post, fibrillation_only=True)

        rows.append(
            {
                "pseudo_id": pid,
                "y_true": int(r.y_true),
                "pred_current": int(r.prediction),
                "pred_fa_not_preop": int(post_fa_token and not pre_fa),
                "pred_rhythm_not_preop": int(post_fa_any and not pre_fa),
                "fa_postop": post_fa_token,
                "fa_preop": pre_fa,
            }
        )

    df = pd.DataFrame(rows)
    y = df["y_true"]

    print("=== Arrhythmia train (n={}) ===\n".format(len(df)))
    for label, col in [
        ("Current pipeline (lexicon+onset)", "pred_current"),
        ("Simplified: FA token postop & !FA preop 6m", "pred_fa_not_preop"),
        ("Simplified: FA/flutter postop & !preop 6m", "pred_rhythm_not_preop"),
    ]:
        m = metrics(y, df[col])
        print(label)
        for k, v in m.items():
            print(f"  {k}: {v}")
        print()

    # Delta vs current
    cur = df["pred_current"]
    simp = df["pred_fa_not_preop"]
    changed = (cur != simp).sum()
    new_tp = ((y == 1) & (cur == 0) & (simp == 1)).sum()
    new_fp = ((y == 0) & (cur == 0) & (simp == 1)).sum()
    lost_tp = ((y == 1) & (cur == 1) & (simp == 0)).sum()
    print(f"Patients with different pred (current vs FA-not-preop): {changed}")
    print(f"  new TP: {new_tp}, new FP: {new_fp}, lost TP: {lost_tp}")

    out = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/fa_not_preop_rule_compare.csv"
    df.to_csv(out, index=False)
    print(f"\nWrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
