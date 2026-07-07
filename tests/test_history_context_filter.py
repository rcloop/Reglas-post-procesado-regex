"""Default antecedentes / AP history-context filter (all complication slugs)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from onset_filter import (  # noqa: E402
    apply_slug_onset_policy,
    filter_positives_by_conditional_si,
    filter_positives_by_history_context,
    load_onset_policy,
)


def _default_policy():
    return load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")["default"]


def test_rejects_antecedentes_de_line():
    pol = _default_policy()
    text = "Antecedentes de delirio en tratamiento con quetiapina."
    kept = filter_positives_by_history_context(
        text,
        ["delirio"],
        {"delirio": ["delirio"]},
        pol,
    )
    assert kept == []


def test_keeps_postoperative_explicit_context():
    pol = _default_policy()
    text = "Como novedad desarrolla sd confusional. Iniciamos haloperidol."
    kept = filter_positives_by_history_context(
        text,
        ["sindrome confusional"],
        {"sindrome confusional": ["sd confusional", "sindrome confusional"]},
        pol,
    )
    assert kept == ["sindrome confusional"]


def test_rejects_prior_admission_narrative():
    pol = _default_policy()
    text = (
        "IQ de M1 hepaticas fa 2 mesos, durant ingres sdr confusional "
        "pero al tornar a casa millor."
    )
    kept = filter_positives_by_history_context(
        text,
        ["sindrome confusional"],
        {"sindrome confusional": ["sdr confusional"]},
        pol,
    )
    assert kept == []


def test_rejects_when_preop_ap_lists_term():
    pol = _default_policy()
    post = "Hoy paciente con fibrilacion auricular rapida."
    preop = "Antecedentes: fibrilacion auricular cronica con sintrom."
    kept = filter_positives_by_history_context(
        post,
        ["fibrilacion auricular"],
        {"fibrilacion auricular": ["fibrilacion auricular"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == []


def test_delirium_slug_uses_default_history_filter():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Antecedentes de confusion y demencia."
    kept = apply_slug_onset_policy(
        "delirium",
        text,
        ["confusion"],
        {"confusion": ["confusion"]},
        policy_by_slug,
    )
    assert kept == []


def test_rejects_prn_si_delirium_strong_term():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Dejo haloperidol media ampolla PRN si delirium. Control evolutivo."
    kept = apply_slug_onset_policy(
        "delirium",
        text,
        ["delirium"],
        {"delirium": ["delirium"]},
        policy_by_slug,
    )
    assert kept == []


def test_keeps_delirium_without_conditional_si():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Paciente con delirium y confuso, pero colaborador."
    kept = apply_slug_onset_policy(
        "delirium",
        text,
        ["delirium"],
        {"delirium": ["delirium"]},
        policy_by_slug,
    )
    assert kept == ["delirium"]


def test_conditional_si_does_not_match_sindrome():
    pol = _default_policy()
    text = "Diagnosticado de sindrome confusional agudo."
    kept = filter_positives_by_conditional_si(
        text,
        ["sindrome confusional"],
        {"sindrome confusional": ["sindrome confusional"]},
        pol,
    )
    assert kept == ["sindrome confusional"]


def test_arrhythmia_still_uses_specialized_policy():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Antecedentes de fibrilacion auricular en tratamiento con apixaban."
    kept = apply_slug_onset_policy(
        "arrhythmia",
        text,
        ["fibrilacion auricular"],
        {"fibrilacion auricular": ["fibrilacion auricular"]},
        policy_by_slug,
    )
    assert kept == []


def test_sepsis_keeps_numbered_active_problem_list():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = (
        "Antecedentes: HTA. 3. SDRA. Insuficiencia respiratoria. "
        "4. SEPSIS PER CATETER. HC positivo en punta de cateter."
    )
    kept = apply_slug_onset_policy(
        "infection_uncertain_origin",
        text,
        ["sepsis"],
        {"sepsis": ["sepsis"]},
        policy_by_slug,
    )
    assert kept == ["sepsis"]


def test_sepsis_rejects_admission_reason():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Liquido quiloso sobreinfectado. Ingres per sepsis origen intrabdominal."
    kept = apply_slug_onset_policy(
        "infection_uncertain_origin",
        text,
        ["sepsis"],
        {"sepsis": ["sepsis"]},
        policy_by_slug,
    )
    assert kept == []


def test_sepsis_rejects_negated_mention_not_afebril_false_positive():
    policy_by_slug = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    text = "Afebril sense dades de sepsis. PCR estable."
    kept = apply_slug_onset_policy(
        "infection_uncertain_origin",
        text,
        ["sepsis"],
        {"sepsis": ["sepsis"]},
        policy_by_slug,
    )
    assert kept == []
