#!/usr/bin/env python3
"""Build FN/FP review document for arrhythmia with mention snippets and TP certainty."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DOC = ROOT / "docs" / "eval_arritmia.md"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from audit_fn_arrhythmia import PATTERNS, _best_snippets  # noqa: E402
from benchmark_mapping import load_surgery_dates_by_patient  # noqa: E402
from negex_engine import preprocess_clinical_note_text, safe_read_text  # noqa: E402

ONSET_STRONG = re.compile(
    r"(?i)(de\s+novo|de\s+debut|debut\s+intraoper|nueva\s+aparici|"
    r"arritmia\s+postoperator|fa\s+postop|fa\s+po\b|pod\d|postoperatorio|"
    r"perioperator|intraoper|ipostop|post\s*op|tras\s+(?:la\s+)?(?:iq|cirug))"
)
ONSET_WEAK = re.compile(
    r"(?i)(episodio\s+de\s+fa|presenta\s+fa|entra\s+en\s+fa|fa\s+r[aá]pida|"
    r"ecg\s+en\s+fa|ritmo\s+(?:de\s+)?fa|amiodarona)"
)
CHRONIC = re.compile(
    r"(?i)(cr[oó]nic|anticoagulad|sintrom|apixaban|apixab[aá]n|portador|"
    r"antecedentes?|historia\s+de|de\s+base|habitual|desde\s+hace|"
    r"fa\s+cr[oò]nic|controlad[ao]\s+amb)"
)
SERVICE_NOISE = re.compile(
    r"(?i)(cardiolog[ií]a\s*-\s*\([^)]+\)\s*arritmias|consultamos\s+con\s+arritmias|"
    r"revisi[oó]n\s+por\s+parte\s+de\s+arritmias|unidad\s+de\s+arritmias)"
)
FALSE_FRIEND = re.compile(
    r"(?i)(intervinguda\s+fa\s+\d|hora\s+fa\s|fa\s+\d+\s*a[nñ]os\s*,\s*diab)"
)

SEVERE_TERMS = re.compile(
    r"(?i)(taquicardia\s+supraventricular|taquicardia\s+ventricular|"
    r"fl[uú]ter\s+auricular|bloqueo\s+(?:av|auriculoventricular).*(?:segundo|tercer)|"
    r"fibrilaci[oó]n\s+ventricular)"
)

# Lexicon-like hits for FP trigger audit
LEXICON_HIT = re.compile(
    r"(?i)\b(?:arritmias?|fibrilaci[oó]n\s+auricular|fl[uú]ter(?:\s+auricular)?|flutter|"
    r"\bfa\b|\baf\b|taquicardia\s+(?:ventricular|supraventricular)|"
    r"bloqueo\s+(?:auriculoventricular|av|card[ií]aco)|disritmias?\s+card|"
    r"arrhythmias?|atrial\s+fibrillation)\b"
)


def _norm_snippet(s: str, max_len: int = 320) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    if len(s) > max_len:
        return s[: max_len - 1] + "…"
    return s


def _catalan_fa_false_positive(snippet: str, match: str) -> bool:
    if FALSE_FRIEND.search(snippet):
        return True
    if match.lower() == "fa" and not re.search(r"(?i)\bfa\s+(?:r[aá]pida|de\s|parox|anticoag|cr[oò]nic)", snippet):
        if re.search(r"(?i)(?:hora|intervinguda|setmana)\s+fa\b", snippet):
            return True
    return False


def assess_tp_certainty(hit: dict | None, *, error_type: str) -> tuple[str, str]:
    """Return (grade, rationale) for clinical TP per EJA-style severe de novo arrhythmia."""
    if hit is None:
        return (
            "ninguna",
            "Sin mención explícita de arritmia/FA/flutter/TSV en ventana [0,+30d].",
        )

    sn = hit.get("snippet", "")
    match = hit.get("match", "")
    pat = hit.get("pattern", "")

    if _catalan_fa_false_positive(sn, match):
        return ("ninguna", "Falso amigo lingüístico (p. ej. catalán «fa» = hace), no FA cardíaca.")

    if SERVICE_NOISE.search(sn):
        return (
            "baja",
            "«ARRITMIAS» como servicio/consulta, no diagnóstico de complicación postoperatoria.",
        )

    if CHRONIC.search(sn) and not ONSET_STRONG.search(sn):
        return (
            "baja",
            "FA/flutter en contexto crónico/AP/anticoagulación; no encaja con arritmia grave de novo (EJA).",
        )

    if ONSET_STRONG.search(sn) or hit.get("onset_near"):
        if SEVERE_TERMS.search(sn) or pat in ("flutter", "taquicardia", "bloqueo_av", "arritmia"):
            return (
                "alta",
                "Contexto de novo/debut/postoperatorio explícito; término de gravedad EJA.",
            )
        return (
            "alta",
            "FA de novo/debut/postoperatorio documentada en el episodio actual.",
        )

    if ONSET_WEAK.search(sn) or pat == "fa_ecg":
        if CHRONIC.search(sn):
            return (
                "baja",
                "ECG/episodio FA con señales de cronicidad en el mismo fragmento.",
            )
        return (
            "media",
            "Episodio FA/ECG en curso postoperatorio sin marcador explícito de novo, pero tratamiento agudo.",
        )

    if pat == "fa_ap":
        return (
            "baja",
            "FA en antecedentes/lista de problemas; probable comorbilidad basal.",
        )

    if error_type == "FP" and LEXICON_HIT.search(sn):
        return (
            "media",
            "Mención detectable; sin benchmark positivo — revisar si episodio agudo vs etiqueta crónica.",
        )

    return (
        "media",
        "Mención de arritmia/FA sin contexto claro de novo ni de cronicidad explícita.",
    )


# Failure-cause taxonomy for grouped audit docs (sort_key = section order).
FN_FAILURE_CAUSES: dict[str, tuple[str, int]] = {
    "detector_fallo_agudo": (
        "Fallo detector — mención aguda/de novo no capturada (léxico, composición, onset o guards)",
        10,
    ),
    "detector_fallo_episodio": (
        "Fallo detector — episodio agudo sin «de novo» explícito (recall / benchmark)",
        20,
    ),
    "cronico_ap_antecedentes": (
        "Crónico / AP / antecedentes — FN aceptable (definición EJA estricta)",
        30,
    ),
    "sin_mencion": ("Sin mención de arritmia en ventana [0,+30d]", 40),
    "ventana_vacia": ("Ventana eval vacía (sin texto post-IQ)", 50),
    "falso_amigo": ("Falso amigo lingüístico (no FA cardíaca)", 60),
    "servicio_admin": ("Servicio/unidad «arritmias» sin diagnóstico agudo", 70),
}

FP_FAILURE_CAUSES: dict[str, tuple[str, int]] = {
    "posible_tp_benchmark": (
        "Posible TP real — benchmark probablemente subetiquetado",
        10,
    ),
    "fa_frecuencia_cardiaca": (
        "FA con frecuencia (lpm) — posible TP, no falso amigo",
        15,
    ),
    "falso_amigo": ("Falso amigo (catalán «fa», laboratorio, etc.)", 20),
    "cronico_ap": ("Crónico / AP / anticoagulación habitual", 30),
    "servicio_admin": ("Servicio/consulta «arritmias» administrativo", 40),
    "termino_generico": (
        "Término genérico sin episodio agudo de novo documentado",
        50,
    ),
    "detector_sobre_deteccion": (
        "Detección en contexto dudoso — revisar composición o término débil",
        55,
    ),
}


def _classify_fn_failure(
    row: dict, best: dict | None, *, snippet: str = ""
) -> tuple[str, str, int]:
    grade = (row.get("certeza_true_positive") or "").lower()
    mention = row.get("donde_se_menciona") or ""
    sn = snippet or mention

    if "ventana eval vacía" in mention:
        return "ventana_vacia", *FN_FAILURE_CAUSES["ventana_vacia"]

    if grade == "ninguna":
        if best and _catalan_fa_false_positive(sn, best.get("match", "")):
            return "falso_amigo", *FN_FAILURE_CAUSES["falso_amigo"]
        return "sin_mencion", *FN_FAILURE_CAUSES["sin_mencion"]

    if best and SERVICE_NOISE.search(sn):
        return "servicio_admin", *FN_FAILURE_CAUSES["servicio_admin"]

    if grade == "baja" or (best and best.get("pattern") == "fa_ap"):
        return "cronico_ap_antecedentes", *FN_FAILURE_CAUSES["cronico_ap_antecedentes"]

    if grade == "alta":
        return "detector_fallo_agudo", *FN_FAILURE_CAUSES["detector_fallo_agudo"]

    if grade == "media":
        if ONSET_STRONG.search(sn) or (best and best.get("onset_near")):
            return "detector_fallo_agudo", *FN_FAILURE_CAUSES["detector_fallo_agudo"]
        return "detector_fallo_episodio", *FN_FAILURE_CAUSES["detector_fallo_episodio"]

    return "detector_fallo_episodio", *FN_FAILURE_CAUSES["detector_fallo_episodio"]


def _classify_fp_failure(
    row: dict, best: dict | None, *, snippet: str = ""
) -> tuple[str, str, int]:
    grade = (row.get("certeza_true_positive") or "").lower()
    match = row.get("termino_detectado") or ""
    sn = snippet or row.get("donde_se_menciona") or ""

    if re.search(r"(?i)\bfa\s+\d+\s*(?:x|/|lpm)\b", match) or re.search(
        r"(?i)\bfa\s+\d+\s*(?:x|/|lpm)\b", sn
    ):
        return "fa_frecuencia_cardiaca", *FP_FAILURE_CAUSES["fa_frecuencia_cardiaca"]

    if grade == "alta":
        return "posible_tp_benchmark", *FP_FAILURE_CAUSES["posible_tp_benchmark"]

    if grade == "ninguna" or _catalan_fa_false_positive(sn, match):
        return "falso_amigo", *FP_FAILURE_CAUSES["falso_amigo"]

    if SERVICE_NOISE.search(sn):
        return "servicio_admin", *FP_FAILURE_CAUSES["servicio_admin"]

    if grade == "baja" or (best and best.get("pattern") == "fa_ap") or CHRONIC.search(sn):
        return "cronico_ap", *FP_FAILURE_CAUSES["cronico_ap"]

    if grade == "media":
        if ONSET_STRONG.search(sn):
            return "posible_tp_benchmark", *FP_FAILURE_CAUSES["posible_tp_benchmark"]
        return "termino_generico", *FP_FAILURE_CAUSES["termino_generico"]

    return "detector_sobre_deteccion", *FP_FAILURE_CAUSES["detector_sobre_deteccion"]


def clinical_opinion(error_type: str, grade: str, *, match: str = "") -> str:
    """
    Juicio clínico resumido para el documento «eval arritmia».
    Criterio de referencia: arritmia postoperatoria grave de novo (Eur J Anaesthesiol 2015).
    """
    g = (grade or "").lower()
    if error_type == "FN":
        if g == "alta":
            return (
                "**Sí, probable TP real.** De novo/postoperatorio documentado; "
                "el detector debería captarlo — priorizar corrección de reglas/léxico."
            )
        if g == "media":
            return (
                "**Probablemente sí.** Episodio agudo en curso postoperatorio (FA/ECG, amiodarona, etc.); "
                "revisar si el benchmark es correcto y si conviene recuperar recall."
            )
        if g == "baja":
            return (
                "**Dudoso / probablemente no.** FA o flutter crónico, antecedentes o AP; "
                "el benchmark puede estar sobre-etiquetado respecto a la definición EJA."
            )
        return (
            "**No parece TP real** en la ventana evaluada (sin mención, ventana vacía o falso amigo). "
            "El FN es coherente con la definición estricta."
        )

    # FP
    if re.search(r"(?i)\bfa\s+\d+\s*(?:x|/|lpm)\b", match or ""):
        return (
            "**Probablemente sí (TP clínico).** «FA» con frecuencia (lpm), no catalán ni laboratorio; "
            "posible subetiquetado del benchmark."
        )
    if g == "alta":
        return (
            "**Sí, posible TP real omitido en benchmark.** Contexto agudo postoperatorio claro; "
            "el FP puede ser error de la etiqueta manual."
        )
    if g == "media":
        return (
            "**Dudoso.** Hay actividad arrítmica en el postoperatorio pero sin «de novo» explícito; "
            "revisión manual recomendada."
        )
    if g == "baja":
        return (
            "**No — FP del detector.** Crónico, AP, unidad administrativa o antecedentes; "
            "conviene afinar reglas para descartarlo."
        )
    return (
        "**No — ruido lingüístico o sin arritmia cardíaca.** "
        "Bien que el benchmark sea 0; reforzar guardas si sigue disparando."
    )


def _find_detector_mentions(text: str, limit: int = 5) -> list[dict]:
    """All lexicon-like spans (for FP: what likely fired the detector)."""
    out: list[dict] = []
    for m in LEXICON_HIT.finditer(text):
        a, b = max(0, m.start() - 100), min(len(text), m.end() + 100)
        sn = re.sub(r"\s+", " ", text[a:b])
        out.append({"match": m.group(0), "snippet": sn, "pattern": "lexicon_like"})
        if len(out) >= limit:
            break
    return out


def _patient_window_text(pid: str, docs_dir: Path, surgery_dates: dict, window_end: int) -> str:
    raw_path = docs_dir / f"{pid}.txt"
    raw = safe_read_text(raw_path) if raw_path.exists() else ""
    if not raw:
        return ""
    return preprocess_clinical_note_text(
        raw,
        patient_id=pid,
        surgery_dates=surgery_dates,
        filter_from_surgery_date=True,
        window_start_offset_days=0,
        window_end_offset_days=window_end,
    )


def build_rows(
    pred: pd.DataFrame,
    docs_dir: Path,
    surgery_dates: dict,
    window_end: int,
) -> list[dict]:
    rows: list[dict] = []
    for error_type, mask in (
        ("FN", (pred.y_true == 1) & (pred.prediction == 0)),
        ("FP", (pred.y_true == 0) & (pred.prediction == 1)),
    ):
        subset = pred[mask].copy()
        for _, r in subset.iterrows():
            pid = str(r["pseudo_id"])
            text_win = _patient_window_text(pid, docs_dir, surgery_dates, window_end)

            if error_type == "FN":
                hits = _best_snippets(text_win) if text_win.strip() else []
                best = hits[0] if hits else None
                mention_col = _norm_snippet(best["snippet"]) if best else ""
                match_term = best.get("match", "") if best else ""
            else:
                hits = _find_detector_mentions(text_win) if text_win.strip() else []
                if not hits:
                    hits = _best_snippets(text_win)
                best = hits[0] if hits else None
                mention_col = _norm_snippet(best["snippet"]) if best else ""
                match_term = best.get("match", "") if best else ""
                if best and error_type == "FP":
                    mention_col = f"[predicción regex] «{match_term}»: {mention_col}"

            grade, rationale = assess_tp_certainty(best, error_type=error_type)

            if not text_win.strip() and error_type == "FN":
                mention_col = "(ventana eval vacía — sin texto post-IQ en [0,+30d])"
                grade, rationale = "ninguna", "Sin notas en ventana temporal de evaluación."

            snippet_raw = mention_col
            if error_type == "FN":
                cause_id, cause_label, cause_order = _classify_fn_failure(
                    {"certeza_true_positive": grade, "donde_se_menciona": mention_col},
                    best,
                    snippet=snippet_raw,
                )
            else:
                cause_id, cause_label, cause_order = _classify_fp_failure(
                    {
                        "certeza_true_positive": grade,
                        "donde_se_menciona": mention_col,
                        "termino_detectado": match_term,
                    },
                    best,
                    snippet=snippet_raw,
                )

            rows.append(
                {
                    "error_type": error_type,
                    "pseudo_id": pid,
                    "benchmark_positive": int(r["y_true"]),
                    "predicted_positive": int(r["prediction"]),
                    "termino_detectado": match_term,
                    "donde_se_menciona": mention_col,
                    "certeza_true_positive": grade,
                    "justificacion_certeza": rationale,
                    "causa_fallo_id": cause_id,
                    "causa_fallo": cause_label,
                    "causa_orden": cause_order,
                    "patron_mencion": (best or {}).get("pattern", ""),
                    "n_docs": int(r.get("n_docs", 0) or 0),
                }
            )
    return rows


def write_markdown(rows: list[dict], path: Path) -> None:
    lines = [
        "# Arrhythmia — auditoría FN y FP (train)",
        "",
        "Ventana de evaluación: **[0, +30 días]** post-IQ (mismo preprocesado que el pipeline).",
        "",
        "**Certeza TP** (juicio heurístico alineado a Eur J 2015 — FA/flutter/bloqueo AV 2º-3º **de novo**):",
        "`alta` | `media` | `baja` | `ninguna`",
        "",
    ]
    for et in ("FN", "FP"):
        sub = [x for x in rows if x["error_type"] == et]
        lines.append(f"## {et} (n={len(sub)})")
        lines.append("")
        lines.append(
            "| pseudo_id | término | dónde se menciona | certeza TP | justificación |"
        )
        lines.append("|-----------|---------|-------------------|------------|---------------|")
        for x in sorted(sub, key=lambda r: int(r["pseudo_id"])):
            cite = x["donde_se_menciona"].replace("|", "\\|")
            lines.append(
                f"| {x['pseudo_id']} | {x['termino_detectado']} | {cite} | "
                f"**{x['certeza_true_positive']}** | {x['justificacion_certeza']} |"
            )
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _load_metrics_report(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _config_summary(report: dict) -> str:
    mode = report.get("mode") or {}
    win = report.get("eval_time_window") or {}
    parts = [
        f"normalización `{mode.get('norm_mode', '?')}`",
        f"fuzzy={'on' if mode.get('fuzzy') else 'off'}",
    ]
    if win.get("applied"):
        end = win.get("end_offset_days")
        parts.append(f"ventana [+{win.get('start_offset_days', 0)}, +{end}d] post-IQ")
    return ", ".join(parts)


def _rows_by_failure_cause(
    subset: list[dict],
) -> list[tuple[str, str, int, list[dict]]]:
    """Group rows by causa_fallo_id; preserve cause sort order then pseudo_id."""
    buckets: dict[str, list[dict]] = {}
    meta: dict[str, tuple[str, int]] = {}
    for r in subset:
        cid = r.get("causa_fallo_id") or "otros"
        buckets.setdefault(cid, []).append(r)
        if cid not in meta:
            meta[cid] = (r.get("causa_fallo") or cid, int(r.get("causa_orden") or 999))
    groups: list[tuple[str, str, int, list[dict]]] = []
    for cid, (label, order) in sorted(meta.items(), key=lambda kv: kv[1][1]):
        items = sorted(buckets[cid], key=lambda r: int(r["pseudo_id"]))
        groups.append((cid, label, order, items))
    return groups


def _append_case_blocks(
    lines: list[str],
    items: list[dict],
    *,
    error_type: str,
) -> None:
    for x in items:
        opinion = clinical_opinion(
            error_type,
            x["certeza_true_positive"],
            match=x.get("termino_detectado", ""),
        )
        snippet = x["donde_se_menciona"].replace("\n", " ")
        term_label = (
            "Término en nota"
            if error_type == "FN"
            else "Disparador detector"
        )
        lines.extend(
            [
                f"### `{x['pseudo_id']}`",
                "",
                f"- **{term_label}:** {x['termino_detectado'] or '—'}",
                f"- **Certeza TP (heurística):** {x['certeza_true_positive']}",
                f"- **Opinión:** {opinion}",
                f"- **Fragmento:** {snippet}",
                "",
            ]
        )


def write_eval_arritmia_doc(
    rows: list[dict],
    path: Path,
    *,
    metrics_report: dict | None = None,
    predictions_path: Path | None = None,
    split: str = "train",
) -> None:
    """Write the living «eval arritmia» review document (FN/FP + clinical opinion)."""
    report = metrics_report or {}
    clf = report.get("classification") or {}
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    fn_rows = [r for r in rows if r["error_type"] == "FN"]
    fp_rows = [r for r in rows if r["error_type"] == "FP"]

    def _count_opinion(subset: list[dict], err: str, yes_grades: set[str]) -> int:
        return sum(1 for r in subset if r["certeza_true_positive"] in yes_grades)

    fn_yes = _count_opinion(fn_rows, "FN", {"alta", "media"})
    fn_no = len(fn_rows) - fn_yes
    fp_yes = _count_opinion(fp_rows, "FP", {"alta", "media"})
    fp_no = len(fp_rows) - fp_yes

    lines = [
        "# Eval arritmia",
        "",
        "Documento vivo con **falsos negativos** y **falsos positivos** del último "
        "benchmark train y juicio clínico (definición orientativa: FA/flutter/bloqueo AV "
        "2.º–3.º grado **de novo** postoperatorio, Eur J Anaesthesiol 2015).",
        "",
        "Se **regenera automáticamente** al ejecutar:",
        "",
        "- `python scripts/run_single_condition_eval.py --slug arrhythmia ...`",
        "- `python scripts/build_arrhythmia_error_audit.py --predictions ...`",
        "",
        "---",
        "",
        "## Última evaluación",
        "",
        f"| Campo | Valor |",
        f"|-------|-------|",
        f"| Generado | {now} |",
        f"| Split | {report.get('split', split)} |",
        f"| Config | {_config_summary(report) or 'véase metrics_report.json'} |",
    ]
    if predictions_path is not None:
        lines.append(f"| Predicciones | `{predictions_path.as_posix()}` |")
    if clf:
        lines.extend(
            [
                f"| TP / TN / FP / FN | {clf.get('tp', '—')} / {clf.get('tn', '—')} / "
                f"{clf.get('fp', '—')} / {clf.get('fn', '—')} |",
                f"| Precision / Recall / F1 | {clf.get('precision', '—')} / "
                f"{clf.get('recall', '—')} / {clf.get('f1', '—')} |",
            ]
        )
    lines.extend(
        [
            "",
            "### Resumen interpretativo",
            "",
            f"- **FN ({len(fn_rows)})**: {fn_yes} con mención que parece TP real (certeza alta/media); "
            f"{fn_no} probablemente no son de novo o no hay texto en ventana.",
            f"- **FP ({len(fp_rows)})**: {fp_yes} podrían ser TP clínicos no etiquetados en benchmark; "
            f"{fp_no} son ruido del detector (crónico, AP, administrativo, falso amigo).",
            "",
            "Leyenda de certeza heurística: `alta` | `media` | `baja` | `ninguna`.",
            "",
            "---",
            "",
            "## Índice de causas de fallo",
            "",
            "### FN (benchmark=1, pred=0)",
            "",
            "| Orden | Causa | n | Acción típica |",
            "|------:|-------|---|---------------|",
        ]
    )
    for _cid, label, _ord, items in _rows_by_failure_cause(fn_rows):
        action = {
            "detector_fallo_agudo": "Léxico SNOMED, composición, onset, guards",
            "detector_fallo_episodio": "Recall / benchmark / ventana",
            "cronico_ap_antecedentes": "FN aceptable; corregir gold si procede",
            "sin_mencion": "Revisar gold o ventana",
            "ventana_vacia": "Notas fuera de ventana; revisar fecha IQ",
            "falso_amigo": "FN aceptable",
            "servicio_admin": "FN aceptable",
        }.get(_cid, "Revisión manual")
        lines.append(f"| {_ord} | {label} | {len(items)} | {action} |")
    lines.extend(
        [
            "",
            "### FP (benchmark=0, pred=1)",
            "",
            "| Orden | Causa | n | Acción típica |",
            "|------:|-------|---|---------------|",
        ]
    )
    for _cid, label, _ord, items in _rows_by_failure_cause(fp_rows):
        action = {
            "posible_tp_benchmark": "Corregir gold → 1 en benchmark_corregido",
            "fa_frecuencia_cardiaca": "Revisar gold; no es falso amigo",
            "falso_amigo": "Excluders / guards (catalán, lab)",
            "cronico_ap": "Onset crónico / AP",
            "servicio_admin": "Excluder servicio arritmias",
            "termino_generico": "Onset débil / NegEx",
            "detector_sobre_deteccion": "Composición o término débil",
        }.get(_cid, "Revisión manual")
        lines.append(f"| {_ord} | {label} | {len(items)} | {action} |")
    lines.extend(
        [
            "",
            "---",
            "",
            "## Falsos negativos (benchmark = 1, predicción = 0)",
            "",
            "Agrupados por **causa de fallo** (de más urgente a revisar → FN aceptables).",
            "",
        ]
    )

    if not fn_rows:
        lines.append("_Ninguno en esta evaluación._\n")
    else:
        for cid, label, _ord, items in _rows_by_failure_cause(fn_rows):
            lines.append(f"### {label}")
            lines.append("")
            lines.append(f"*{len(items)} paciente(s) — `causa_fallo_id={cid}`*")
            lines.append("")
            _append_case_blocks(lines, items, error_type="FN")

    lines.extend(
        [
            "---",
            "",
            "## Falsos positivos (benchmark = 0, predicción = 1)",
            "",
            "Agrupados por **causa de fallo** (posible TP en benchmark → ruido del detector).",
            "",
        ]
    )

    if not fp_rows:
        lines.append("_Ninguno en esta evaluación._\n")
    else:
        for cid, label, _ord, items in _rows_by_failure_cause(fp_rows):
            lines.append(f"### {label}")
            lines.append("")
            lines.append(f"*{len(items)} paciente(s) — `causa_fallo_id={cid}`*")
            lines.append("")
            _append_case_blocks(lines, items, error_type="FP")

    lines.append(
        "---\n\n"
        "_CSV detallado: mismo directorio que `predictions.csv` → "
        "`error_audit_fn_fp.csv` (columnas `causa_fallo_id`, `causa_fallo`)._\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def run_arrhythmia_error_audit(
    pred: pd.DataFrame,
    *,
    docs_dir: Path,
    surgery_dates: dict,
    window_end: int = 30,
    out_csv: Path,
    out_md: Path,
    eval_doc: Path = DEFAULT_EVAL_DOC,
    metrics_report_path: Path | None = None,
    predictions_path: Path | None = None,
    split: str = "train",
) -> tuple[int, int]:
    """Build CSV/MD audit artifacts and refresh ``docs/eval_arritmia.md``."""
    rows = build_rows(pred, docs_dir, surgery_dates, window_end)

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "error_type",
        "pseudo_id",
        "benchmark_positive",
        "predicted_positive",
        "causa_fallo_id",
        "causa_fallo",
        "causa_orden",
        "termino_detectado",
        "patron_mencion",
        "donde_se_menciona",
        "certeza_true_positive",
        "justificacion_certeza",
        "n_docs",
    ]
    with out_csv.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)

    write_markdown(rows, out_md)
    pred_path = predictions_path or (out_csv.parent / "predictions.csv")
    write_eval_arritmia_doc(
        rows,
        eval_doc,
        metrics_report=_load_metrics_report(metrics_report_path),
        predictions_path=pred_path,
        split=split,
    )

    fn = sum(1 for r in rows if r["error_type"] == "FN")
    fp = sum(1 for r in rows if r["error_type"] == "FP")
    return fn, fp


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--predictions",
        type=Path,
        default=ROOT / "artifacts/arrhythmia_eval/arrhythmia/train/predictions.csv",
    )
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument("--window_end", type=int, default=30)
    ap.add_argument(
        "--out_csv",
        type=Path,
        default=ROOT / "artifacts/arrhythmia_eval/arrhythmia/train/error_audit_fn_fp.csv",
    )
    ap.add_argument(
        "--out_md",
        type=Path,
        default=ROOT / "artifacts/arrhythmia_eval/arrhythmia/train/error_audit_fn_fp.md",
    )
    ap.add_argument(
        "--eval_doc",
        type=Path,
        default=DEFAULT_EVAL_DOC,
        help="Living FN/FP review document (default: docs/eval_arritmia.md)",
    )
    ap.add_argument(
        "--metrics_report",
        type=Path,
        default=None,
        help="metrics_report.json from the same eval run (optional)",
    )
    args = ap.parse_args()

    pred = pd.read_csv(args.predictions)
    surgery_dates = load_surgery_dates_by_patient()
    metrics_path = args.metrics_report
    if metrics_path is None:
        candidate = args.predictions.parent / "metrics_report.json"
        if candidate.exists():
            metrics_path = candidate

    fn, fp = run_arrhythmia_error_audit(
        pred,
        docs_dir=args.docs_dir,
        surgery_dates=surgery_dates,
        window_end=args.window_end,
        out_csv=args.out_csv,
        out_md=args.out_md,
        eval_doc=args.eval_doc,
        metrics_report_path=metrics_path,
        predictions_path=args.predictions,
    )
    print(f"FN={fn} FP={fp}")
    print(f"Wrote {args.out_csv}")
    print(f"Wrote {args.out_md}")
    print(f"Wrote {args.eval_doc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
