#!/usr/bin/env python3
"""FN/FP clinical audit for urinary_tract_infection (arrhythmia/delirium style)."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_DOC = ROOT / "docs" / "eval_itu.md"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from benchmark_mapping import load_benchmark_mapping, load_surgery_dates_by_patient  # noqa: E402
from negex_engine import preprocess_clinical_note_text, safe_read_text  # noqa: E402

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("itu_ivu", re.compile(r"(?i)\b(?:itu|ivu|uti)\b")),
    ("infeccion_urinaria", re.compile(r"(?i)infecci[oó]n.{0,30}(?:urinaria|v[ií]as?\s+urinarias?|tracto\s+urinario)")),
    ("urocultivo_pos", re.compile(r"(?i)urocultivo.{0,50}(?:positiv|crecimiento|aisl)")),
    ("urocultivo_neg", re.compile(r"(?i)urocultivo.{0,50}(?:negativ|sin\s+crecimiento)")),
    ("urocultivo_pend", re.compile(r"(?i)urocultivo.{0,30}(?:en\s+curso|pendiente|solicitad)")),
    ("orina_pos_micro", re.compile(r"(?i)orina.{0,40}(?:positiv|leucocit|nitrit|bacteri)")),
    ("disuria", re.compile(r"(?i)\bdisuri[ao]\b")),
    ("cistitis", re.compile(r"(?i)\bcistitis\b")),
    ("pielonefritis", re.compile(r"(?i)\bpielonefrit")),
    ("bacteriuria", re.compile(r"(?i)\bbacteriuri")),
    ("febril_urinario", re.compile(r"(?i)(?:s[ií]ndrome\s+febril|fiebre|pico\s+febril).{0,80}(?:urin|itu|urocult|orina)")),
    ("abx_urinario", re.compile(r"(?i)(?:ertapenem|ciprofloxacino|ceftriaxona|piperacilina|fosfomicina|nitrofurantoin).{0,80}(?:urin|itu|urocult|cistit)")),
]

ONSET_STRONG = re.compile(
    r"(?i)(de\s+novo|nueva\s+infecci[oó]n|postoperator|perioperator|pod\d|"
    r"urocultivo.{0,40}positiv|orina.{0,40}positiv|inicio.{0,30}(?:antibi[oó]tic|atb)|"
    r"pico\s+febril|s[ií]ndrome\s+febril|como\s+novedad|presenta\s+(?:itu|ivu))"
)
ONSET_WEAK = re.compile(
    r"(?i)(tratamiento\s+con|tto\s+con|antibi[oó]tic|febril|disuri|leucocituria|"
    r"sedimento.{0,30}patol[oó]gic)"
)
HISTORY = re.compile(
    r"(?i)(antecedentes?|antecedent|historia\s+de|portador|cr[oó]nic[ao]|de\s+base|"
    r"habitual|hace\s+\d+|al\s+\d{1,2}/\d{4}|ingr[eé]s\s+(?:fins|hasta)|hdom\s+per)"
)
NEGEX_HINT = re.compile(
    r"(?i)(?:sin\s+(?:itu|ivu|infecci[oó]n\s+urinaria)|no\s+(?:itu|ivu)|"
    r"descartad[oa]\s+(?:itu|ivu)|negativ[oa]\s+para|posible\s+(?:itu|ivu)|"
    r"sospecha\s+de\s+(?:itu|ivu))"
)
PROCEDURAL = re.compile(
    r"(?i)(sondaje\s+(?:vesical|intermitente)|cat[eé]ter\s+urinario|recambio\s+de\s+sv|"
    r"orina\s+clara|micci[oó]n\s+espont[aá]nea)"
)

FN_CAUSES: dict[str, tuple[str, int]] = {
    "detector_fallo_agudo": ("Fallo detector — ITU aguda documentada no capturada", 10),
    "detector_fallo_micro": ("Fallo detector — microbiología/sedimento no cubierto por léxico", 20),
    "benchmark_probable_error": ("Benchmark probablemente mal — sin ITU clínica en ventana", 30),
    "cronico_historico": ("ITU crónica/histórica — FN aceptable", 40),
    "sin_mencion": ("Sin mención de ITU en ventana [0,+30d]", 50),
    "negado_incertidumbre": ("Mención negada o incierta — FN correcto", 60),
    "procedimental": ("Procedimiento urinario sin infección — FN correcto", 70),
}

FP_CAUSES: dict[str, tuple[str, int]] = {
    "posible_tp_benchmark": ("Posible TP real — benchmark probablemente subetiquetado", 10),
    "cronico_ap": ("ITU crónica/AP/histórica — FP aceptable del detector", 20),
    "termino_debil": ("Término débil (disuria/urocultivo pendiente) sin ITU confirmada", 30),
    "procedimental": ("Catéter/sondaje/orina clara — FP del detector", 40),
    "detector_sobre_deteccion": ("Detección en contexto dudoso — revisar léxico/composición", 50),
    "falso_amigo": ("Falso positivo lingüístico (no ITU)", 60),
}


def _norm_snippet(s: str, max_len: int = 300) -> str:
    s = re.sub(r"\s+", " ", (s or "").strip())
    return s[: max_len - 1] + "…" if len(s) > max_len else s


def _best_snippets(text: str, limit: int = 4, pad: int = 100) -> list[dict]:
    found: list[dict] = []
    for pname, rx in PATTERNS:
        for m in rx.finditer(text):
            a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
            ctx = text[max(0, m.start() - 90) : min(len(text), m.end() + 90)]
            score = {
                "urocultivo_pos": 14,
                "infeccion_urinaria": 13,
                "pielonefritis": 12,
                "itu_ivu": 11,
                "orina_pos_micro": 10,
                "cistitis": 9,
                "febril_urinario": 9,
                "abx_urinario": 8,
                "disuria": 6,
                "bacteriuria": 6,
                "urocultivo_neg": 2,
                "urocultivo_pend": 1,
            }.get(pname, 5)
            if ONSET_STRONG.search(ctx):
                score += 3
            elif ONSET_WEAK.search(ctx):
                score += 1
            if HISTORY.search(ctx):
                score -= 4
            if NEGEX_HINT.search(ctx):
                score -= 5
            if PROCEDURAL.search(ctx) and pname not in ("urocultivo_pos", "infeccion_urinaria"):
                score -= 3
            found.append(
                {
                    "pattern": pname,
                    "match": m.group(0).strip(),
                    "snippet": _norm_snippet(text[a:b]),
                    "onset_strong": bool(ONSET_STRONG.search(ctx)),
                    "history_near": bool(HISTORY.search(ctx)),
                    "negex_near": bool(NEGEX_HINT.search(ctx)),
                    "score": score,
                }
            )
    found.sort(key=lambda x: (-x["score"], x["pattern"]))
    out: list[dict] = []
    seen: set[str] = set()
    for f in found:
        key = f["snippet"][:65]
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
        if len(out) >= limit:
            break
    return out


def assess_tp_certainty(hit: dict | None, *, error_type: str) -> tuple[str, str]:
    if hit is None:
        return ("ninguna", "Sin mención explícita de ITU/urocultivo positivo/disuria en ventana [0,+30d].")

    sn = hit.get("snippet", "")
    pat = hit.get("pattern", "")

    if NEGEX_HINT.search(sn):
        return ("ninguna", "Mención negada, descartada o solo incierta; no cuenta como complicación.")

    if pat == "urocultivo_neg":
        return ("ninguna", "Urocultivo negativo en ventana; no hay ITU confirmada.")

    if pat == "urocultivo_pend" and not ONSET_STRONG.search(sn):
        return ("baja", "Urocultivo pendiente/en curso sin resultado positivo documentado.")

    if HISTORY.search(sn) and not ONSET_STRONG.search(sn):
        return ("baja", "ITU en antecedentes/episodio previo; probable comorbilidad, no complicación aguda PO.")

    if pat in ("urocultivo_pos", "infeccion_urinaria", "pielonefritis") and ONSET_STRONG.search(sn):
        return ("alta", "ITU aguda confirmada (diagnóstico o microbiología positiva) en episodio actual.")

    if pat in ("urocultivo_pos", "infeccion_urinaria", "pielonefritis", "itu_ivu", "cistitis"):
        if ONSET_WEAK.search(sn) or hit.get("onset_strong"):
            return ("media", "Evidencia urinaria/infecciosa en curso postoperatorio sin marcador explícito de novo.")
        return ("media", "Mención de ITU/cistitis sin contexto claro agudo vs crónico.")

    if pat == "disuria" and not ONSET_STRONG.search(sn):
        return ("baja", "Disuria aislada; puede ser síntoma no confirmado como ITU.")

    if pat == "bacteriuria" and not ONSET_STRONG.search(sn):
        return ("baja", "Bacteriuria sin síndrome febril ni tratamiento documentado (posible asintomática).")

    if PROCEDURAL.search(sn) and pat not in ("urocultivo_pos", "infeccion_urinaria"):
        return ("ninguna", "Contexto procedimental (sondaje/orina clara) sin infección.")

    if error_type == "FP":
        return ("media", "Detección en ventana; benchmark=0 — revisar si episodio agudo vs etiqueta ausente.")

    return ("media", "Mención urinaria sin contexto claro de ITU aguda postoperatoria.")


def _classify_fn(row: dict, best: dict | None) -> tuple[str, str, int]:
    grade, _ = assess_tp_certainty(best, error_type="FN")
    sn = (best or {}).get("snippet", "")

    if grade == "ninguna":
        if best and best.get("pattern") in ("urocultivo_neg",):
            return "negado_incertidumbre", *FN_CAUSES["negado_incertidumbre"]
        if best and PROCEDURAL.search(sn):
            return "procedimental", *FN_CAUSES["procedimental"]
        return "sin_mencion", *FN_CAUSES["sin_mencion"]

    if grade == "baja" and best and best.get("history_near"):
        return "cronico_historico", *FN_CAUSES["cronico_historico"]

    if grade == "baja" and not best:
        return "benchmark_probable_error", *FN_CAUSES["benchmark_probable_error"]

    if grade == "alta":
        if best and best.get("pattern") in ("urocultivo_pos", "orina_pos_micro"):
            return "detector_fallo_micro", *FN_CAUSES["detector_fallo_micro"]
        return "detector_fallo_agudo", *FN_CAUSES["detector_fallo_agudo"]

    if grade == "media":
        if best and best.get("pattern") in ("urocultivo_pos", "orina_pos_micro", "febril_urinario"):
            return "detector_fallo_micro", *FN_CAUSES["detector_fallo_micro"]
        return "detector_fallo_agudo", *FN_CAUSES["detector_fallo_agudo"]

    return "benchmark_probable_error", *FN_CAUSES["benchmark_probable_error"]


def _classify_fp(row: dict, best: dict | None) -> tuple[str, str, int]:
    grade, rationale = assess_tp_certainty(best, error_type="FP")
    sn = (best or {}).get("snippet", "")

    if grade == "alta":
        return "posible_tp_benchmark", *FP_CAUSES["posible_tp_benchmark"]

    if grade == "baja" and best and best.get("history_near"):
        return "cronico_ap", *FP_CAUSES["cronico_ap"]

    if best and best.get("pattern") in ("disuria", "urocultivo_pend", "bacteriuria"):
        return "termino_debil", *FP_CAUSES["termino_debil"]

    if best and PROCEDURAL.search(sn):
        return "procedimental", *FP_CAUSES["procedimental"]

    if grade == "media":
        return "detector_sobre_deteccion", *FP_CAUSES["detector_sobre_deteccion"]

    return "falso_amigo", *FP_CAUSES["falso_amigo"]


def _opinion(error_type: str, cause_id: str, grade: str) -> str:
    if error_type == "FN":
        if cause_id in ("detector_fallo_agudo", "detector_fallo_micro"):
            return "**FN inaceptable** — el detector debería haber positivado."
        if cause_id == "posible_tp_benchmark":
            return "**Revisar gold** — posible error de benchmark."
        if cause_id == "benchmark_probable_error":
            return "**Benchmark probablemente mal** — gold=1 sin ITU en ventana."
        if cause_id in ("cronico_historico", "negado_incertidumbre", "procedimental", "sin_mencion"):
            return "**FN aceptable** — no hay ITU aguda documentada o está negada."
    else:
        if cause_id == "posible_tp_benchmark":
            return "**TP clínico (FP benchmark)** — considerar corregir gold a 1."
        if cause_id in ("cronico_ap", "termino_debil", "procedimental", "falso_amigo"):
            return "**FP correcto del benchmark** — el detector no debería marcar."
        if cause_id == "detector_sobre_deteccion":
            return "**Revisar detector** — mención dudosa; benchmark=0 parece correcto."
    return "**Revisar manualmente**"


def build_audit_rows(
    merged: pd.DataFrame,
    *,
    docs_dir: Path,
    surgery_dates: dict,
    window_end: int = 30,
) -> list[dict]:
    rows: list[dict] = []
    for _, r in merged.iterrows():
        pid = str(r["pseudo_id"])
        y_true = int(r["y_true"])
        y_pred = int(r["prediction"])
        if y_true == y_pred:
            continue
        error_type = "FN" if y_true == 1 else "FP"
        raw = safe_read_text(docs_dir / f"{pid}.txt")
        window = preprocess_clinical_note_text(
            raw,
            patient_id=pid,
            surgery_dates=surgery_dates,
            filter_from_surgery_date=True,
            window_start_offset_days=0,
            window_end_offset_days=window_end,
        )
        snippets = _best_snippets(window)
        best = snippets[0] if snippets else None
        grade, rationale = assess_tp_certainty(best, error_type=error_type)
        if error_type == "FN":
            cause_id, cause_label, cause_order = _classify_fn({}, best)
        else:
            cause_id, cause_label, cause_order = _classify_fp({}, best)

        rows.append(
            {
                "pseudo_id": pid,
                "error_type": error_type,
                "benchmark": y_true,
                "prediction": y_pred,
                "donde_se_menciona": best["snippet"] if best else "(sin mención ITU en ventana)",
                "termino_detectado": best["match"] if best else "",
                "patron_mencion": best["pattern"] if best else "",
                "certeza_true_positive": grade,
                "justificacion_certeza": rationale,
                "causa_fallo_id": cause_id,
                "causa_fallo": cause_label,
                "causa_orden": cause_order,
                "opinion": _opinion(error_type, cause_id, grade),
                "snippets": snippets,
                "window_chars": len(window.strip()),
            }
        )
    return rows


def write_outputs(rows: list[dict], *, out_csv: Path, out_json: Path, out_md: Path, metrics: dict) -> None:
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    flat = [{k: v for k, v in r.items() if k != "snippets"} for r in rows]
    pd.DataFrame(flat).to_csv(out_csv, index=False, encoding="utf-8")

    out_json.write_text(
        json.dumps({"metrics": metrics, "cases": rows}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    cls = metrics.get("classification") or {}
    fn_rows = [r for r in rows if r["error_type"] == "FN"]
    fp_rows = [r for r in rows if r["error_type"] == "FP"]
    fn_causes = Counter(r["causa_fallo_id"] for r in fn_rows)
    fp_causes = Counter(r["causa_fallo_id"] for r in fp_rows)

    lines = [
        "# Infección urinaria — auditoría FN/FP (train)",
        "",
        f"Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        "",
        "## Métricas pipeline",
        "",
        f"- F1: **{cls.get('f1', 0):.3f}** | P: {cls.get('precision', 0):.3f} | R: {cls.get('recall', 0):.3f}",
        f"- TP={cls.get('tp')} FP={cls.get('fp')} FN={cls.get('fn')} TN={cls.get('tn')}",
        "",
        "## Resumen causas",
        "",
        "### FN (n={})".format(len(fn_rows)),
        "",
    ]
    for cid, n in fn_causes.most_common():
        label = FN_CAUSES.get(cid, (cid, 0))[0]
        lines.append(f"- `{cid}` ({n}): {label}")
    lines.extend(["", f"### FP (n={len(fp_rows)})", ""])
    for cid, n in fp_causes.most_common():
        label = FP_CAUSES.get(cid, (cid, 0))[0]
        lines.append(f"- `{cid}` ({n}): {label}")

    for et, subset, title in (
        ("FN", fn_rows, "Falsos negativos"),
        ("FP", fp_rows, "Falsos positivos"),
    ):
        lines.extend(["", f"## {title} ({len(subset)})", ""])
        for r in sorted(subset, key=lambda x: (x["causa_orden"], int(x["pseudo_id"]))):
            lines.extend(
                [
                    f"### `{r['pseudo_id']}` — {r['causa_fallo']}",
                    "",
                    f"- **Opinión:** {r['opinion']}",
                    f"- **Certeza TP:** {r['certeza_true_positive']} — {r['justificacion_certeza']}",
                    f"- **Fragmento:** «{r['donde_se_menciona']}»",
                    "",
                ]
            )

    out_md.write_text("\n".join(lines), encoding="utf-8")


def run_uti_error_audit(
    merged: pd.DataFrame,
    *,
    docs_dir: Path,
    surgery_dates: dict,
    window_end: int = 30,
    out_csv: Path,
    out_md: Path,
    out_json: Path | None = None,
    eval_doc: Path | None = None,
    metrics_report_path: Path | None = None,
) -> tuple[int, int]:
    metrics = _load_metrics_report(metrics_report_path)
    rows = build_audit_rows(merged, docs_dir=docs_dir, surgery_dates=surgery_dates, window_end=window_end)
    json_path = out_json or out_csv.with_suffix(".json")
    write_outputs(rows, out_csv=out_csv, out_json=json_path, out_md=out_md, metrics=metrics)
    if eval_doc:
        eval_doc.write_text(out_md.read_text(encoding="utf-8"), encoding="utf-8")
    return sum(1 for r in rows if r["error_type"] == "FN"), sum(1 for r in rows if r["error_type"] == "FP")


def _load_metrics_report(path: Path | None) -> dict:
    if path is None or not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--predictions", type=Path, default=ROOT / "artifacts/single_condition_eval/urinary_tract_infection/train/predictions.csv")
    ap.add_argument("--docs_dir", type=Path, default=ROOT / "data/notes_train")
    ap.add_argument("--benchmark", type=Path, default=ROOT / "data/benchmark/benchmark.csv")
    ap.add_argument("--metrics_report", type=Path, default=ROOT / "artifacts/single_condition_eval/urinary_tract_infection/train/metrics_report.json")
    ap.add_argument("--out_csv", type=Path, default=ROOT / "artifacts/analysis/uti_error_audit_fn_fp.csv")
    ap.add_argument("--out_md", type=Path, default=ROOT / "artifacts/analysis/uti_error_audit_fn_fp.md")
    ap.add_argument("--eval_doc", type=Path, default=DEFAULT_EVAL_DOC)
    args = ap.parse_args()

    merged = pd.read_csv(args.predictions)
    mapping = load_benchmark_mapping(ROOT / "configs" / "benchmark_to_slug.json")
    surgery_dates = load_surgery_dates_by_patient(args.benchmark, mapping)
    fn_n, fp_n = run_uti_error_audit(
        merged,
        docs_dir=args.docs_dir,
        surgery_dates=surgery_dates,
        out_csv=args.out_csv,
        out_md=args.out_md,
        eval_doc=args.eval_doc,
        metrics_report_path=args.metrics_report,
    )
    print(f"Wrote {args.out_csv} ({fn_n} FN, {fp_n} FP)")
    print(f"Wrote {args.out_md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
