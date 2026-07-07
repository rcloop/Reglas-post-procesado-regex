#!/usr/bin/env python3
"""FN audit with technical cause: lexicon, header, onset, preop FA, negex, no text."""

from __future__ import annotations

import csv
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
    _iter_raw_form_matches,
    _lookup_surgery_date_local,
    build_negex_patterns,
    chart_text_before_surgery,
    esta_negado,
    extract_block_dates,
    find_first_raw_match,
    load_terms_file,
    make_course_header_span_filter,
    load_terms_file,
    normalize_terms_with_map,
    safe_read_text,
    span_is_course_header_mention,
)
from negex_engine import combine_span_filters, make_window_span_filter  # noqa: E402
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
    raw: str,
    sd: dict,
    norm_to_raw: dict,
    arr_pol: dict,
    prior_pats: list,
    window_end: int,
) -> dict:
    cut = _lookup_surgery_date_local(sd, pid)
    preop = chart_text_before_surgery(raw, cut) if cut else ""
    flags = preop_flags(pid, sd, prior_pats)

    if not post.strip():
        return {
            "causa_fn": "ventana_vacia",
            "detalle": "Sin texto en ventana [0,+30d]",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    hits = _best_snippets(post)
    if not hits:
        return {
            "causa_fn": "sin_mencion_arritmia",
            "detalle": "No FA/flutter/TSV en texto postop (patrones audit)",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    matched_norms: list[str] = []
    for norm, forms in norm_to_raw.items():
        if find_first_raw_match(post, forms):
            matched_norms.append(norm)

    if not matched_norms:
        best = hits[0]
        return {
            "causa_fn": "mencion_fuera_lexico",
            "detalle": f"Audit ve «{best.get('match','')}» ({best.get('pattern','')}); no match léxico",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    header_f = make_course_header_span_filter(post)
    block_dates = extract_block_dates(post)
    window_f = (
        make_window_span_filter(block_dates, cut, start_offset_days=0, end_offset_days=window_end)
        if cut
        else None
    )
    span_f = combine_span_filters(window_f, header_f)

    in_window_norms: list[str] = []
    header_blocked: list[str] = []
    post_lower = post.lower()
    for norm in matched_norms:
        forms = norm_to_raw[norm]
        m = find_first_raw_match(post, forms)
        if m and span_is_course_header_mention(post, int(m["start"]), int(m["end"])):
            header_blocked.append(norm)
            continue
        has_ok_span = False
        for _s, _e, _rf in _iter_raw_form_matches(post_lower, forms, span_filter=span_f):
            has_ok_span = True
            break
        if has_ok_span:
            in_window_norms.append(norm)

    if header_blocked and not in_window_norms:
        return {
            "causa_fn": "filtro_cabecera_curso",
            "detalle": f"Léxico matchea en cabecera: {', '.join(header_blocked[:3])}",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    if not in_window_norms:
        return {
            "causa_fn": "fuera_ventana_temporal",
            "detalle": "Match léxico solo fuera de Feecha en ventana",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    after_onset = filter_positives_by_onset(
        post, in_window_norms, norm_to_raw, arr_pol, preoperative_text=preop
    )
    if not after_onset:
        dropped = set(in_window_norms)
        if any("fa rapida" in n or "rapida" in n for n in dropped) and flags["prior_policy"]:
            return {
                "causa_fn": "supresion_fa_rapida_preop",
                "detalle": "FA rápida + FA basal en preop 6m sin override",
                "fa_preop_6m": True,
            }
        return {
            "causa_fn": "filtro_onset",
            "detalle": f"Tras onset: descartado ({', '.join(sorted(dropped)[:4])})",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    # Negex on first surviving term
    term = after_onset[0]
    forms = norm_to_raw[term]
    negex = build_negex_patterns()
    if esta_negado(post, None, forms, negex_patterns=negex, span_filter=span_f):
        return {
            "causa_fn": "negex_negado",
            "detalle": f"Término «{term}» negado/incierto por NegEx",
            "fa_preop_6m": flags["any_fa_preop"],
        }

    return {
        "causa_fn": "otro_pipeline",
        "detalle": f"Léxico+onset OK ({term}); revisar agregación doc o compose",
        "fa_preop_6m": flags["any_fa_preop"],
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
    docs = ROOT / "data/notes_train"
    window_end = 30

    rows: list[dict] = []
    fn = pred[(pred.y_true == 1) & (pred.prediction == 0)]
    for _, r in fn.iterrows():
        pid = str(r.pseudo_id)
        raw = safe_read_text(docs / f"{pid}.txt") if (docs / f"{pid}.txt").exists() else ""
        post = _patient_window_text(pid, docs, sd, window_end)
        hits = _best_snippets(post) if post.strip() else []
        best = hits[0] if hits else None
        cert, just = assess_tp_certainty(best, error_type="FN")
        if not post.strip():
            cert, just = "ninguna", "Sin notas en ventana temporal de evaluación."

        dx = _diagnose_fn(pid, post, raw, sd, norm_to_raw, arr_pol, prior_pats, window_end)
        rows.append(
            {
                "pseudo_id": pid,
                "certeza_tp": cert,
                "termino_nota": best.get("match", "") if best else "",
                "donde_se_menciona": (best.get("snippet", "") if best else "")[:350],
                "causa_fn": dx["causa_fn"],
                "detalle_causa": dx["detalle"],
                "fa_preop_6m": dx["fa_preop_6m"],
                "justificacion_certeza": just,
            }
        )

    rows.sort(key=lambda x: int(x["pseudo_id"]))
    out_csv = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/fn_audit_why.csv"
    out_md = ROOT / "artifacts/arrhythmia_eval_preop_fa/arrhythmia/train/fn_audit_why.md"

    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    by_causa: dict[str, int] = {}
    for row in rows:
        by_causa[row["causa_fn"]] = by_causa.get(row["causa_fn"], 0) + 1

    lines = [
        "# FN — por qué falla el pipeline (train, eval actual)",
        "",
        f"**n = {len(rows)}**",
        "",
        "## Resumen por causa técnica",
        "",
        "| Causa | n |",
        "|-------|---|",
    ]
    for k, v in sorted(by_causa.items(), key=lambda x: -x[1]):
        lines.append(f"| `{k}` | {v} |")

    lines.extend(["", "## Detalle por paciente", ""])
    for row in rows:
        cite = row["donde_se_menciona"].replace("|", "/")[:120]
        lines.append(
            f"### {row['pseudo_id']} — `{row['causa_fn']}` "
            f"(certeza audit: **{row['certeza_tp']}**, FA preop 6m: {row['fa_preop_6m']})"
        )
        lines.append(f"- **Detalle:** {row['detalle_causa']}")
        lines.append(f"- **Juicio clínico:** {row['justificacion_certeza']}")
        if cite:
            lines.append(f"- **Cita:** {cite}…")
        lines.append("")

    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"FN={len(rows)}")
    for k, v in sorted(by_causa.items(), key=lambda x: -x[1]):
        print(f"  {k}: {v}")
    print(f"Wrote {out_csv}")
    print(f"Wrote {out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
