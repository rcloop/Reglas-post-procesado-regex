from datetime import date
from pathlib import Path

from delirium_functional import resolve_functional_window_from_record
from negex_engine import DocRecord, filter_chart_eval_window_raw, limpiar_documento
from paralytic_ileus_guards import (
    chart_has_active_ileus_diagnosis,
    should_veto_paralytic_ileus_positive,
)


def test_veto_when_only_resolved_mentions():
    text = "Ileo paralitico, resuelto. Eventracion reparada."
    assert chart_has_active_ileus_diagnosis(text) is False
    assert should_veto_paralytic_ileus_positive(text) is True


def test_no_veto_when_active_ileus():
    text = "Persiste ileo paralitico clinico, no gases, SNG productiva."
    assert chart_has_active_ileus_diagnosis(text) is True
    assert should_veto_paralytic_ileus_positive(text) is False


def test_sugestivo_de_counts_as_active():
    text = (
        "TC abdominal: hallazgos sugestivos de ileo paralitico. "
        "Se coloca SNG productiva."
    )
    assert chart_has_active_ileus_diagnosis(text) is True
    assert should_veto_paralytic_ileus_positive(text) is False


def test_sugestivo_veto_when_later_denial():
    text = (
        "TC sugestivo de ileo paralitico. "
        "Evolucion favorable, ileo paralitico resuelto, tolera dieta."
    )
    assert chart_has_active_ileus_diagnosis(text) is False
    assert should_veto_paralytic_ileus_positive(text) is True


def test_sospecha_de_still_excluded():
    text = "Sospecha de ileo paralitico vs obstruccion mecanica."
    assert chart_has_active_ileus_diagnosis(text) is False


def test_56199632_window_keeps_late_ileus_outside_veto_logic():
    """Late ileus mention outside 0-30 DPO must not appear in the windowed chart."""
    surgery = date(2024, 7, 22)
    patient_id = "56199632"
    raw = """
Feecha: 27.07.2024  Hoora: 09:00:00
CIRURGIA - (URO)
1. Suboclusion intestinal post IQ. FAMIS + SNG productiva. Distension abdominal.

Feecha: 15.11.2024  Hoora: 08:00:00
Reingreso por coleccion + ileo paralitico prolongado. Manejo conservador.
"""
    window_text = filter_chart_eval_window_raw(
        raw,
        patient_id=patient_id,
        surgery_date=surgery,
        filter_from_surgery_date=True,
        window_start_offset_days=0,
        window_end_offset_days=30,
    )
    full_chart_collapsed = limpiar_documento(raw)

    assert "suboclusion" in window_text.lower()
    assert "ileo paralitico" not in window_text.lower()
    assert chart_has_active_ileus_diagnosis(window_text) is False
    assert chart_has_active_ileus_diagnosis(full_chart_collapsed) is True

    rec = DocRecord(
        patient_id=patient_id,
        label=0,
        file_name=f"{patient_id}.txt",
        text="collapsed-regex-text",
        window_raw_text=window_text,
    )
    resolved = resolve_functional_window_from_record(
        rec,
        docs_dir=Path("/nonexistent"),
        surgery_dates={patient_id: surgery},
        filter_from_surgery_date=True,
        window_start_offset_days=0,
        window_end_offset_days=30,
    )
    assert resolved == window_text
