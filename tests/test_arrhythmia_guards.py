"""Arrhythmia span guards (Catalan verbal «fa»)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from arrhythmia_guards import (  # noqa: E402
    span_is_admin_arritmia_false_positive,
    span_is_catalan_verbal_fa_false_friend,
    span_is_hepatic_lab_fa_false_friend,
)


def _fa_span(text: str, needle: str = "fa") -> tuple[int, int]:
    i = text.lower().index(needle.lower())
    return i, i + 2


def test_catalan_intervinguda_fa_duration_is_false_friend():
    text = "PSICOLOGÍA CLÍNICA - (PSI) VNP. Intervinguda fa 1m, en procés de recuperació."
    s, e = _fa_span(text)
    assert span_is_catalan_verbal_fa_false_friend(text, s, e)


def test_catalan_fa_mesos_is_false_friend():
    text = "Control al CAP. La cirurgia va ser fa 2 mesos."
    s, e = _fa_span(text)
    assert span_is_catalan_verbal_fa_false_friend(text, s, e)


def test_ecg_en_fa_is_not_false_friend():
    text = "POD2. ECG en FA, se inicia perfusión de amiodarona."
    s, e = _fa_span(text)
    assert not span_is_catalan_verbal_fa_false_friend(text, s, e)


def test_episodio_fa_is_not_false_friend():
    text = "Durante la higiene presenta episodio de FA (FC 200), bolus de amiodarona."
    s, e = _fa_span(text, "FA")
    assert not span_is_catalan_verbal_fa_false_friend(text, s, e)


def test_non_fa_span_ignored():
    text = "FA de novo en postoperatorio."
    assert not span_is_catalan_verbal_fa_false_friend(text, 0, 10)


def test_hepatic_lab_fa_is_false_friend():
    text = "ASAT 472 ALAT 434 GGT 202 FA 103 INR 1.18 TP 68.9%"
    s, e = _fa_span(text, "FA")
    assert span_is_hepatic_lab_fa_false_friend(text, s, e)


def test_fa_rate_not_lab_false_friend():
    text = "HMDN con FA 120x' con repercusión hemodinámica."
    s, e = _fa_span(text, "FA")
    assert not span_is_hepatic_lab_fa_false_friend(text, s, e)


def test_admin_avisar_arritmias_is_false_positive():
    text = "Preparado para quirófano. Avisar a arritmias antes de bajar a quirófano."
    i = text.lower().index("arritmias")
    assert span_is_admin_arritmia_false_positive(text, i, i + len("arritmias"))


def test_no_refiere_arritmias_is_false_positive():
    text = "Buena capacidad funcional. No refiere angina ni arritmias."
    i = text.lower().index("arritmias")
    assert span_is_admin_arritmia_false_positive(text, i, i + len("arritmias"))


def test_plural_arritmias_is_explicitly_suppressed():
    text = "CARDIOLOGÍA - (CGI) NOTA ARRITMIAS: Tras cirugía se valora dispositivo."
    i = text.lower().index("arritmias")
    assert span_is_admin_arritmia_false_positive(text, i, i + len("arritmias"))
