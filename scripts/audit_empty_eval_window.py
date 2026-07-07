#!/usr/bin/env python3
"""Find train patients with empty 0-30d eval window and propose surgery-date fixes."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmark_mapping import (  # noqa: E402
    load_benchmark_mapping,
    load_surgery_dates_by_patient,
    normalize_patient_id,
)
from doc_splits import patient_ids_for_split, resolve_docs_dir  # noqa: E402
from negex_engine import (  # noqa: E402
    _iter_fecha_blocks,
    _parse_curso_fecha_line,
    preprocess_clinical_note_text,
    safe_read_text,
)

SURG_PATTERNS = [
    re.compile(
        r"(?i)(?:thr|tx|trasplante|transplant|cirug[ií]a|iq|intervenci[oó]n|operaci[oó]n)"
        r".{0,60}?(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})"
    ),
    re.compile(
        r"(?i)(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})"
        r".{0,40}(?:thr|tx|trasplante|transplant|cirug|iq\b|postoperator)"
    ),
    re.compile(
        r"(?i)(?:feecha|fecha)\s*(?:de\s*)?(?:cirug[ií]a|iq)"
        r".{0,30}?(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})"
    ),
    re.compile(
        r"(?i)1\.?\s*(?:thr|tx|trasplante|cirug[ií]a).{0,30}(\d{1,2})[./-](\d{1,2})[./-](\d{2,4})"
    ),
]


def _parse_d(day: str, month: str, year: str) -> date | None:
    try:
        y = int(year)
        if y < 100:
            y += 2000 if y < 50 else 1900
        return date(y, int(month), int(day))
    except ValueError:
        return None


def _chart_surgery_candidates(text: str) -> list[tuple[date, str]]:
    out: list[tuple[date, str]] = []
    for pat in SURG_PATTERNS:
        for m in pat.finditer(text):
            d = _parse_d(m.group(1), m.group(2), m.group(3))
            if d is not None:
                sn = re.sub(r"\s+", " ", m.group(0))[:100]
                out.append((d, sn))
    return out


def _note_date_range(text: str) -> tuple[date | None, date | None]:
    dates: list[date] = []
    for line in text.splitlines():
        d = _parse_curso_fecha_line(line.strip())
        if d is not None:
            dates.append(d)
    if not dates:
        return None, None
    return min(dates), max(dates)


def _resolve_note_path(docs_dir: Path, pid: str) -> Path | None:
    for name in (f"{pid}.txt", f"{pid.zfill(8)}.txt"):
        p = docs_dir / name
        if p.is_file():
            return p
    return None


def _count_blocks_in_window(text: str, surgery: date | None, window_end: int) -> int:
    if surgery is None:
        return 0
    end = surgery + timedelta(days=window_end)
    n = 0
    for fecha_line, _body in _iter_fecha_blocks(text):
        d = _parse_curso_fecha_line(fecha_line.strip())
        if d is not None and surgery <= d <= end:
            n += 1
    return n


def _first_block_on_or_after(text: str, surgery: date) -> date | None:
    for fecha_line, _body in _iter_fecha_blocks(text):
        d = _parse_curso_fecha_line(fecha_line.strip())
        if d is not None and d >= surgery:
            return d
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--benchmark",
        type=Path,
        default=ROOT / "data" / "benchmark_corregido" / "benchmark.csv",
    )
    ap.add_argument(
        "--split-manifest",
        type=Path,
        default=ROOT / "artifacts" / "splits" / "train_val_seed42.csv",
    )
    ap.add_argument("--window-end", type=int, default=30)
    ap.add_argument(
        "--out",
        type=Path,
        default=ROOT / "artifacts" / "empty_eval_window_audit.json",
    )
    args = ap.parse_args()

    docs = resolve_docs_dir("train")
    mapping = load_benchmark_mapping()
    surgery = load_surgery_dates_by_patient(args.benchmark, mapping)
    pids = patient_ids_for_split("train", docs_dir=docs, manifest=args.split_manifest.resolve())

    rows: list[dict] = []
    for pid in sorted(pids):
        path = _resolve_note_path(docs, pid)
        if path is None:
            continue
        raw = safe_read_text(path)
        win = preprocess_clinical_note_text(
            raw,
            patient_id=pid,
            surgery_dates=surgery,
            filter_from_surgery_date=True,
            window_start_offset_days=0,
            window_end_offset_days=args.window_end,
        )
        if win.strip():
            continue

        bench_d = surgery.get(normalize_patient_id(pid))
        dmin, dmax = _note_date_range(raw)
        cands = _chart_surgery_candidates(raw)
        freq = Counter(d for d, _ in cands)

        proposal: date | None = None
        snippet = ""
        for d, sn in sorted(
            cands,
            key=lambda x: abs((x[0] - bench_d).days) if bench_d else 9999,
        ):
            if (
                bench_d
                and d != bench_d
                and dmin
                and dmax
                and dmin <= d <= dmax
                and abs((d - bench_d).days) <= 90
            ):
                proposal = d
                snippet = sn
                break

        reason = "revisar_manual"
        if bench_d and dmax and dmax < bench_d:
            reason = "notas_terminan_antes_IQ_benchmark"
        elif bench_d and dmin and dmin > bench_d + timedelta(days=args.window_end):
            reason = "notas_empiezan_despues_ventana"
        elif proposal:
            reason = "posible_fecha_IQ_en_nota"
        elif not freq:
            reason = "sin_fecha_IQ_detectada_en_nota"

        if reason == "revisar_manual" and bench_d and dmax and dmax >= bench_d:
            first_after = _first_block_on_or_after(raw, bench_d)
            if first_after and first_after > bench_d + timedelta(days=args.window_end):
                reason = "primer_bloque_feecha_despues_ventana"

        rows.append(
            {
                "pseudo_id": pid,
                "benchmark_surgery_date": bench_d.isoformat() if bench_d else None,
                "note_date_min": dmin.isoformat() if dmin else None,
                "note_date_max": dmax.isoformat() if dmax else None,
                "blocks_in_window": _count_blocks_in_window(raw, bench_d, args.window_end),
                "filtered_chars_in_window": len(
                    preprocess_clinical_note_text(
                        raw,
                        patient_id=pid,
                        surgery_dates=surgery,
                        filter_from_surgery_date=True,
                        window_start_offset_days=0,
                        window_end_offset_days=args.window_end,
                    ).strip()
                ),
                "proposed_surgery_date": proposal.isoformat() if proposal else None,
                "proposed_display": (
                    proposal.strftime("%d/%m/%Y") if proposal else None
                ),
                "reason": reason,
                "top_chart_dates": [
                    {"date": d.isoformat(), "count": c} for d, c in freq.most_common(5)
                ],
                "evidence_snippet": snippet,
            }
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "n_empty_window": len(rows),
        "window_days": f"0-{args.window_end}",
        "benchmark": str(args.benchmark),
        "by_reason": dict(Counter(r["reason"] for r in rows)),
        "patients": rows,
    }
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Empty eval window: {len(rows)} patients")
    print("By reason:", payload["by_reason"])
    for r in rows:
        print(
            f"  {r['pseudo_id']} bench={r['benchmark_surgery_date']} "
            f"notes={r['note_date_min']}..{r['note_date_max']} -> {r['reason']}"
        )
        if r["proposed_surgery_date"]:
            print(f"    propose IQ {r['proposed_display']}: {r['evidence_snippet'][:90]}")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
