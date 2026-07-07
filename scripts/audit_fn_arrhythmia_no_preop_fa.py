#!/usr/bin/env python3
"""Audit FN arrhythmia with no FA/flutter in preoperative chart (6m lookback)."""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from audit_fn_arrhythmia import PATTERNS, _best_snippets  # noqa: E402
from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from build_arrhythmia_error_audit import (  # noqa: E402
    _patient_window_text,
    assess_tp_certainty,
)
from negex_engine import (  # noqa: E402
    _lookup_surgery_date_local,
    chart_text_before_surgery,
    find_first_raw_match,
    load_terms_file,
    normalize_terms_with_map,
    preprocess_clinical_note_text,
    safe_read_text,
)
from onset_filter import (  # noqa: E402
    DOCUMENT_PRIOR_FA_AUDIT_PATTERNS,
    _compile_patterns,
    filter_positives_by_onset,
    load_onset_policy,
)
from scripts._stratify_fn_preop_fa import preop_flags  # noqa: E402


def _diagnose_fn(
    pid: str,
    post: str,
    preop: str,
    norm_to_raw: dict,
    slug_policy: dict,
) -> str:
    if not post.strip():
        return "ventana_vacia"
    hits = _best_snippets(post, limit=3)
    if not hits:
        return "sin_mencion_arritmia_postop"

    raw_forms: list[str] = []
    for forms in norm_to_raw.values():
        raw_forms.extend(forms)

    matched_terms: list[str] = []
    for norm, forms in norm_to_raw.items():
        if find_first_raw_match(post, forms):
            matched_terms.append(norm)

    if not matched_terms:
        return "mencion_fuera_lexico"

    kept = filter_positives_by_onset(
        post, matched_terms, norm_to_raw, slug_policy, preoperative_text=preop
    )
    if kept:
        return "match_lexico_filtrado_despues"  # negex or patient agg
    return "onset_o_supresion"


OPINIONS: dict[str, str] = {
    "22802051": "FA en ECG postop sin «de novo»; sin basal preop. Añadir ECG+FA con onset postoperatorio.",
    "24669293": "ECG ritmo FA + cardio; mismo hueco léxico.",
    "24852329": "ECG en FA; recuperable.",
    "50650030": "TSV estrecha + CVE en lista problemas; falta TSV en léxico.",
    "54433561": "IMP dice FA crònica pese a «presenta FA»; gold discutible aunque sin FA en preop 6m.",
    "54857547": "ECG FA + MCP rescate; episodio agudo claro.",
    "61874716": "«presenta episodio FA» FC 200 + amiodarona; falta «episodio de FA» en léxico.",
    "64320818": "FA controlada con HeartMate; probable ritmo dispositivo, no debut.",
    "68511576": "ECG FA + amiodarona → RS; recuperable.",
    "95653823": "FA rápida intraop; revisar tokenización «FA rápida-->» o literal intraoperatorio.",
    "24237601": "Gold sin FA en notas [0,+30d]; no recuperable.",
    "27791345": "Idem.",
    "47932641": "Idem.",
    "54917625": "Idem.",
    "57940727": "Idem.",
    "78949086": "Idem.",
    "85307039": "Idem.",
    "96674753": "Idem.",
    "42376837": "Sin notas post-IQ en ventana.",
    "54726018": "Idem.",
    "57533837": "Idem.",
    "86393984": "Idem.",
    "66177151": "«Intervinguda fa» = catalán; no es FA cardíaca.",
    "13732000": "Consulta unidad Arritmias (DAI); no diagnóstico FA.",
    "30720853": "Nota CARDIOLOGÍA-ARRITMIAS (médico); sin FA como complicación.",
}


def main() -> int:
    pred = pd.read_csv(
        ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/predictions.csv"
    )
    sd = load_surgery_dates_by_patient()
    pol = load_onset_policy(ROOT / "rules/complication_onset_policy.json")
    arr_pol = pol["arrhythmia"]
    prior_pats = _compile_patterns(DOCUMENT_PRIOR_FA_AUDIT_PATTERNS)

    import spacy
    from nltk.stem import SnowballStemmer

    terms = load_terms_file(ROOT / "lexicons/arrhythmia.txt")
    nlp = spacy.blank("es")
    _, norm_to_raw = normalize_terms_with_map(
        terms, nlp, norm_mode="lemma", stemmer=SnowballStemmer("spanish")
    )

    docs_dir = ROOT / "data/notes_train"
    out_csv = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/fn_audit_no_preop_fa.csv"
    out_md = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/fn_audit_no_preop_fa.md"

    rows_out: list[dict] = []
    for _, r in pred.iterrows():
        if int(r.y_true) != 1 or int(r.prediction) != 0:
            continue
        pid = str(r.pseudo_id)
        flags = preop_flags(pid, sd, prior_pats)
        if flags["any_fa_preop"]:
            continue

        text_win = _patient_window_text(pid, docs_dir, sd, 30)
        hits = _best_snippets(text_win) if text_win.strip() else []
        best = hits[0] if hits else None
        grade, rationale = assess_tp_certainty(best, error_type="FN")
        if not text_win.strip():
            grade, rationale = "ninguna", "Sin notas en ventana temporal de evaluación."

        raw = safe_read_text(docs_dir / f"{pid}.txt")
        cut = _lookup_surgery_date_local(sd, pid)
        preop = chart_text_before_surgery(raw, cut) if cut else ""
        post = text_win
        causa = _diagnose_fn(pid, post, preop, norm_to_raw, arr_pol)

        rows_out.append(
            {
                "pseudo_id": pid,
                "certeza_tp": grade,
                "termino_nota": best.get("match", "") if best else "",
                "patron_audit": best.get("pattern", "") if best else "",
                "donde_se_menciona": (best.get("snippet", "") if best else "")[:400],
                "causa_probable_fn": causa,
                "fa_preop_6m": False,
                "opinion": OPINIONS.get(
                    pid,
                    "Revisar manualmente.",
                ),
            }
        )

    rows_out.sort(key=lambda x: int(x["pseudo_id"]))
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows_out[0].keys()) if rows_out else [])
        w.writeheader()
        w.writerows(rows_out)

    lines = [
        "# Auditoría: FN sin FA preoperatoria (6 meses)",
        "",
        f"**n = {len(rows_out)}** — benchmark Arritmia=1, pred=0, sin FA/flutter en cursos "
        "con `Feecha` anteriores al día de IQ (lookback 183 d).",
        "",
        "Estos son los FN donde **sí tiene sentido** perseguir recall alineado a de novo.",
        "",
        "| ID | Certeza | Término en postop | Causa técnica | Opinión |",
        "|----|---------|-------------------|---------------|---------|",
    ]
    for row in rows_out:
        cite = row["donde_se_menciona"].replace("|", "/")[:100]
        lines.append(
            f"| {row['pseudo_id']} | **{row['certeza_tp']}** | "
            f"{row['termino_nota'] or '—'} | `{row['causa_probable_fn']}` | {row['opinion']} |"
        )
        if cite.strip() and row["termino_nota"]:
            lines.append(f"| | | *«{row['termino_nota']}»:* {cite}… | | |")

    by_causa: dict[str, int] = {}
    by_cert: dict[str, int] = {}
    for row in rows_out:
        by_causa[row["causa_probable_fn"]] = by_causa.get(row["causa_probable_fn"], 0) + 1
        by_cert[row["certeza_tp"]] = by_cert.get(row["certeza_tp"], 0) + 1

    lines.extend(
        [
            "",
            "## Resumen",
            "",
            "**Por certeza:** "
            + ", ".join(f"{k}={v}" for k, v in sorted(by_cert.items())),
            "",
            "**Por causa técnica:** "
            + ", ".join(f"{k}={v}" for k, v in sorted(by_causa.items())),
            "",
            "**Recuperables (opinión):** media con `mencion_fuera_lexico` / `onset_o_supresion` "
            f"≈ {sum(1 for r in rows_out if r['certeza_tp'] == 'media' and r['causa_probable_fn'] != 'ventana_vacia')}.",
        ]
    )
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"n={len(rows_out)}")
    print(f"Wrote {out_csv}")
    print(f"Wrote {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
