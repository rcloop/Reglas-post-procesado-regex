"""Unified complication guards (policy-driven)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from complication_guards import (  # noqa: E402
    apply_weak_literal_cooccurrence_filter,
    get_compose_excluders_for_slug,
    should_veto_slug_positive,
    span_is_abbrev_false_friend,
)


def test_pcr_lab_is_false_friend_for_cardiac_arrest():
    text = "Analitica: PCR 12 mg/L, sin elevacion de troponina."
    i = text.lower().index("pcr")
    assert span_is_abbrev_false_friend("cardiac_arrest", text, i, i + 3)


def test_pcr_parada_is_not_false_friend():
    text = "PCR recuperada tras RCP. Ritmo sinusal."
    i = text.lower().index("pcr")
    assert not span_is_abbrev_false_friend("cardiac_arrest", text, i, i + 3)


def test_pe_physical_exam_is_false_friend_for_pulmonary_embolism():
    text = "Exploracion fisica PE: normal. Abdomen blando."
    i = text.lower().index("pe")
    assert span_is_abbrev_false_friend("pulmonary_embolism", text, i, i + 2)


def test_tep_context_not_pe_abbrev():
    text = "AngioTC: TEP bilateral. Se anticoagula con heparina."
    assert "pe" not in text.lower().split()  # sanity: this case uses TEP token not bare PE


def test_disuria_alone_dropped_for_uti():
    norm = {"disuria": ["disuria"]}
    text = "Feecha: 01.01.2020\nPaciente refiere disuria. Resto sin cambios.\n"
    out = apply_weak_literal_cooccurrence_filter(
        "urinary_tract_infection", text, ["disuria"], norm
    )
    assert out == []


def test_disuria_with_urocultivo_kept_for_uti():
    norm = {"disuria": ["disuria"]}
    text = (
        "Feecha: 01.01.2020\n"
        "Disuria y polaquiuria. Se cursa urocultivo positivo para E. coli.\n"
    )
    out = apply_weak_literal_cooccurrence_filter(
        "urinary_tract_infection", text, ["disuria"], norm
    )
    assert out == ["disuria"]


def test_pneumonia_veto_when_only_resolved():
    text = "Neumonia nosocomial, ya resuelta. Alta proxima."
    assert should_veto_slug_positive("pneumonia", text)


def test_pneumonia_no_veto_when_active():
    text = "Neumonia nosocomial en tratamiento con piperacilina tazobactam."
    assert not should_veto_slug_positive("pneumonia", text)


def test_gi_bleeding_veto_descartado():
    text = "Se descarta hemorragia gastrointestinal activa. Hb estable."
    assert should_veto_slug_positive("gi_bleeding", text)


def test_policy_excluders_loaded_for_aki():
    ex = get_compose_excluders_for_slug("aki")
    assert any("renal cr" in p.lower() or "cronic" in p.lower() for p in ex)


def test_aki_ira_renal_context_not_false_friend():
    text = "Creatinina 2.8 mg/dl. IRA postoperatoria en contexto de hipovolemia."
    i = text.lower().index("ira")
    assert not span_is_abbrev_false_friend("aki", text, i, i + 3)


def test_aki_creatinina_weak_requires_renal_block():
    norm = {"creatinina": ["creatinina"]}
    text = "Feecha: 01.01.2020\nAnalitica: glucosa 120.\n"
    assert apply_weak_literal_cooccurrence_filter("aki", text, ["creatinina"], norm) == []


def test_hemorrhage_sangrado_weak_requires_postop_context():
    norm = {"sangrado": ["sangrado"]}
    text = "Feecha: 01.01.2020\nSangrado postoperatorio activo, se transfunde 2 CH.\n"
    out = apply_weak_literal_cooccurrence_filter(
        "postoperative_hemorrhage", text, ["sangrado"], norm
    )
    assert out == ["sangrado"]


def test_sepsis_bacteriemia_zero_dropped():
    norm = {"bacteriemiar": ["bacteriemia"]}
    text = (
        "Feecha: 01.01.2020\n"
        "Pte de realizar higiene + bacteriemia 0. Resto sin cambios.\n"
    )
    out = apply_weak_literal_cooccurrence_filter(
        "infection_uncertain_origin", text, ["bacteriemiar"], norm
    )
    assert out == []


def test_sepsis_realizada_bacteriemia_dropped():
    norm = {"bacteriemiar": ["bacteriemia"]}
    text = "Feecha: 01.01.2020\nRealizada bacteriemia. Hidrica bien tolerada.\n"
    out = apply_weak_literal_cooccurrence_filter(
        "infection_uncertain_origin", text, ["bacteriemiar"], norm
    )
    assert out == []


def test_sepsis_bacteriemia_kept_with_hc_positive():
    norm = {"bacteriemiar": ["bacteriemia"]}
    text = (
        "Feecha: 01.01.2020\n"
        "3. Bacteriemia. HC positivo para S. epidermidis. Se retira cateter.\n"
    )
    out = apply_weak_literal_cooccurrence_filter(
        "infection_uncertain_origin", text, ["bacteriemiar"], norm
    )
    assert out == ["bacteriemiar"]


def test_sepsis_veto_bacteriemia_zero_bundle():
    text = "Feecha: 01.01.2020\nHigiene corporal + bacteriemia 0.\n"
    assert should_veto_slug_positive("infection_uncertain_origin", text)
