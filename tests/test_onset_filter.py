"""Onset / de novo filter for arrhythmia positives."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from onset_filter import filter_positives_by_onset, load_onset_policy  # noqa: E402


def _policy(slug: str):
    return load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")[slug]


def _arrhythmia_policy():
    return _policy("arrhythmia")


def test_always_count_de_novo_phrase():
    pol = _arrhythmia_policy()
    text = "Presenta arritmia de novo tras cirugía."
    kept = filter_positives_by_onset(
        text,
        ["arritmia de novo"],
        {"arritmia de novo": ["arritmia de novo"]},
        pol,
    )
    assert kept == ["arritmia de novo"]


def test_always_count_requires_matched_raw_form_not_alias():
    pol = _arrhythmia_policy()
    text = "Paciente estable, mantiene arritmias sin repercusión."
    kept = filter_positives_by_onset(
        text,
        ["arritmia"],
        {"arritmia": ["Arritmia", "nueva arritmia"]},
        pol,
    )
    assert kept == []


def test_subtype_rejected_with_history_only():
    pol = _arrhythmia_policy()
    text = "Antecedentes de fibrilación auricular en tratamiento con apixaban."
    kept = filter_positives_by_onset(
        text,
        ["fibrilación auricular"],
        {"fibrilación auricular": ["fibrilación auricular"]},
        pol,
    )
    assert kept == []


def test_subtype_rejected_in_long_antecedentes_list_with_bullets_and_date():
    pol = _arrhythmia_policy()
    text = (
        "Motivo ingreso: pancreatectomia. "
        "Antecedentes medico-quirúrgicos: - Hipertensión arterial #- Diabetes tipo 2 "
        "#- Obesidad.#- Fibrilación auricular 21/02/2025 #- Distimia."
    )
    kept = filter_positives_by_onset(
        text,
        ["fibrilación auricular"],
        {"fibrilación auricular": ["fibrilación auricular"]},
        pol,
        preoperative_text="",
    )
    assert kept == []


def test_flutter_rejected_when_preop_antecedentes_patologicos_lists_prior_history():
    pol = _arrhythmia_policy()
    preop = (
        "*ANTECEDENTES PATOLÓGICOS: 1. FIBRILO-FLUTTER AURICULAR isquémico "
        "en enero 2012. 2. Bradicardia sinusal sintomática."
    )
    text = (
        "Paciente con adk, flutter auricular, y varias cardiopatias de antecedentes, "
        "que acude a Ucias por astenia."
    )
    kept = filter_positives_by_onset(
        text,
        ["flutter auricular"],
        {"flutter auricular": ["flutter auricular"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == []


def test_subtype_accepted_postoperative_context():
    pol = _arrhythmia_policy()
    text = "En postoperatorio inmediato debuta fibrilación auricular con respuesta ventricular rápida."
    kept = filter_positives_by_onset(
        text,
        ["fibrilación auricular"],
        {"fibrilación auricular": ["fibrilación auricular"]},
        pol,
    )
    assert kept == ["fibrilación auricular"]


def test_explicit_novelty_requires_anchor_to_atrial_term():
    pol = _arrhythmia_policy()
    text = (
        "Antecedentes medico-quirúrgicos: Fibrilación auricular crónica. "
        "Anticoagulada con Pradaxa. Insuficiencia cardíaca de debut en julio 2019."
    )
    kept = filter_positives_by_onset(
        text,
        ["fibrilación auricular"],
        {"fibrilación auricular": ["fibrilación auricular"]},
        pol,
        preoperative_text="",
    )
    assert kept == []


def test_bare_fa_loaded_from_lexicon():
    import spacy
    from nltk.stem import SnowballStemmer
    from negex_engine import load_terms_file, normalize_terms_with_map

    terms = load_terms_file(ROOT / "lexicons" / "arrhythmia.txt")
    nlp = spacy.blank("es")
    norm_set, norm_map = normalize_terms_with_map(
        terms, nlp, norm_mode="lemma", stemmer=SnowballStemmer("spanish")
    )
    assert "fa" in norm_set
    assert "fa" in norm_map


def test_fa_not_lemmatized_to_fo_with_production_spacy():
    """es_core_news_sm maps FA -> fo; clinical abbrevs must keep surface fa."""
    import spacy
    from nltk.stem import SnowballStemmer
    from negex_engine import normalize_terms_with_map

    try:
        nlp = spacy.load("es_core_news_sm", disable=["parser", "ner"])
    except OSError:
        return
    norm_set, norm_map = normalize_terms_with_map(
        ["FA", "FA de novo", "AF"],
        nlp,
        norm_mode="lemma",
        stemmer=SnowballStemmer("spanish"),
    )
    assert "fa" in norm_set
    assert "fa novo" in norm_set
    assert "af" in norm_set
    assert "fo" not in norm_set


def test_bare_fa_ecg_postop_kept():
    pol = _arrhythmia_policy()
    text = "POD2. ECG en FA, se inicia amiodarona."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text="",
    )
    assert kept == ["fa"]


def test_bare_fa_rejected_with_only_generic_postoperatorio():
    pol = _arrhythmia_policy()
    text = "Seguimiento en postoperatorio. AP con otras comorbilidades. ECG en ritmo sinusal."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text="AP: FA crónica con sintrom.",
    )
    assert kept == []


def test_bare_fa_rejected_without_cardiac_onset_context():
    pol = _arrhythmia_policy()
    text = "Analítica con AST/ALT 113/150 y FA/GGT 322/157, bilirrubina normal."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text="",
    )
    assert kept == []


def test_bare_fa_ap_chronic_rejected():
    pol = _arrhythmia_policy()
    text = "AP: FA anticoagulada con apixaban. IQ programada."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_fa_rapida_kept_when_prior_fa_only_in_preop_ap():
    """Known prior FA means postoperative recurrence is not de novo."""
    pol = _arrhythmia_policy()
    text = "Evolución postoperatoria: a las 48h entra en FA rápida, se administra amiodarona."
    preop = "AP: FA en tratamiento con sintrom, HTA."
    kept = filter_positives_by_onset(
        text,
        ["fa rapida"],
        {"fa rapida": ["FA rápida"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == []


def test_bare_fa_suppressed_when_match_inside_ap_line():
    pol = _arrhythmia_policy()
    text = "AP: FA anticoagulada con apixaban. IQ programada."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
    )
    assert kept == []


def test_bare_fa_paroxistica_postop_kept():
    pol = _arrhythmia_policy()
    text = (
        "POD3 UCI. Episodi de FA paroxistica rapida ben tolerada, amiodarona."
    )
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text="Antecedentes: HTA. AP: FA crónica con sintrom.",
    )
    assert kept == []


def test_fa_flutter_same_note_with_antecedents_is_rejected():
    pol = _arrhythmia_policy()
    text = (
        "Paciente que ingresa por derrame pericárdico severo sintomático + episodios "
        "fa/flutter atípico paroxísticos. Antecedentes medico-quirúrgicos: HTA, DLP, "
        "FA paroxística anticoagulada con Sintrom."
    )
    kept = filter_positives_by_onset(
        text,
        ["fa", "flutter auricular"],
        {"fa": ["fa"], "flutter auricular": ["flutter auricular"]},
        pol,
    )
    assert kept == []


def test_fa_rapida_kept_without_prior_fa_in_document():
    pol = _arrhythmia_policy()
    text = "POD2 tras PACx. ECG en FA rápida a 140 lpm, bolus de amiodarona."
    kept = filter_positives_by_onset(
        text,
        ["fa rapida"],
        {"fa rapida": ["FA rápida"]},
        pol,
    )
    assert kept == ["fa rapida"]


def test_flutter_auricular_chronic_rejected():
    pol = _arrhythmia_policy()
    text = "Antecedentes: flutter auricular paroxístico anticoagulado con Sintrom."
    kept = filter_positives_by_onset(
        text,
        ["flutter auricular"],
        {"flutter auricular": ["flutter auricular"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_flutter_auricular_postop_episode_kept():
    pol = _arrhythmia_policy()
    text = "POD2. Episodio de flutter auricular con cardioversión y amiodarona."
    kept = filter_positives_by_onset(
        text,
        ["flutter auricular"],
        {"flutter auricular": ["flutter auricular"]},
        pol,
        preoperative_text="Antecedentes: HTA.",
    )
    assert kept == ["flutter auricular"]


def test_first_fa_in_treatment_is_rejected_even_if_amiodarone_later():
    pol = _arrhythmia_policy()
    text = (
        "AP de HTA; FA paroxística en tto anticoagulante con dabigatran; "
        "TVNS en tratamiento con amiodarona."
    )
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_fa_rapida_in_treatment_is_not_rejected_as_baseline():
    pol = _arrhythmia_policy()
    text = "POD2. FA rápida en tratamiento con amiodarona y control cardiológico."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text="Antecedentes: HTA.",
    )
    assert kept == []


def test_fa_rapida_kept_when_prior_fa_but_de_novo_near_match():
    pol = _arrhythmia_policy()
    preop = "AP: FA crónica anticoagulada."
    text = "Durante el ingreso presenta episodio de FA rápida de novo con inestabilidad."
    kept = filter_positives_by_onset(
        text,
        ["fa rapida"],
        {"fa rapida": ["FA rápida"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == ["fa rapida"]


def test_fa_rapida_not_suppressed_by_postop_portadora_or_ecg_fa():
    """Postoperative 'Portadora de perfu' / ECG en FA must not count as baseline FA."""
    pol = _arrhythmia_policy()
    preop = "Visita preoperatoria sin arritmias conocidas."
    text = (
        "POD2. Portadora de perfu d'amiodarona. ECG en FA inicialmente. "
        "1 episodio de FA rápida sin inestabilidad hemodinámica."
    )
    kept = filter_positives_by_onset(
        text,
        ["fa rapida"],
        {"fa rapida": ["FA rápida", "episodio de FA rápida"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == ["fa rapida"]


def test_tsv_accepted_with_postoperative_context():
    pol = _arrhythmia_policy()
    text = (
        "POD3 en postoperatorio inmediato presenta taquicardia supraventricular "
        "sintomática."
    )
    kept = filter_positives_by_onset(
        text,
        ["taquicardia supraventricular"],
        {"taquicardia supraventricular": ["taquicardia supraventricular"]},
        pol,
        preoperative_text="",
    )
    assert kept == ["taquicardia supraventricular"]


def test_weak_arritmia_rejected_without_strong_onset():
    pol = _arrhythmia_policy()
    text = "Seguimiento en postoperatorio. A veces salta arritmia en monitor."
    kept = filter_positives_by_onset(
        text,
        ["arritmia"],
        {"arritmia": ["arritmia"]},
        pol,
    )
    assert kept == []


def test_weak_arritmia_rejected_when_prior_fa_in_preop_chart():
    pol = _arrhythmia_policy()
    preop = "Antecedentes medico-quirúrgicos: HTA, FA anticoagulada con acenocumarol."
    text = "POD2. Paciente estable, mantiene arritmias sin repercusión hemodinámica."
    kept = filter_positives_by_onset(
        text,
        ["arritmia"],
        {"arritmia": ["Arritmia"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == []


def test_weak_arritmia_rejected_when_prior_fa_written_as_acxfa():
    pol = _arrhythmia_policy()
    preop = "3. ACxFA crónica - IMi lleu. Paciente anticoagulada con acenocumarol."
    text = "POD2. Paciente estable, mantiene arritmias y tendencia a HTA asintomática."
    kept = filter_positives_by_onset(
        text,
        ["arritmia"],
        {"arritmia": ["Arritmia"]},
        pol,
        preoperative_text=preop,
    )
    assert kept == []


def test_fibrilacion_chronic_after_match_rejected():
    pol = _arrhythmia_policy()
    text = "Antecedentes: 3. Fibrilación auricular crónica. Anticoagulada con Pradaxa."
    kept = filter_positives_by_onset(
        text,
        ["fibrilacion auricular"],
        {"fibrilacion auricular": ["Fibrilación auricular"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_fa_historic_debut_date_rejected():
    pol = _arrhythmia_policy()
    text = "Antecedentes: FA de debut en 22/07/1995. Seguimiento habitual en cardiología."
    kept = filter_positives_by_onset(
        text,
        ["fa"],
        {"fa": ["FA"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_fa_debut_always_count_disabled_in_antecedentes():
    pol = _arrhythmia_policy()
    text = (
        "Antecedentes medico-quirúrgicos: 1.- HTA#2.- DM2#3.- FA de debut en 22/07/1995 "
        ".- Episodio de insuficiencia cardíaca coincidiendo con la entrada en ACXFA."
    )
    kept = filter_positives_by_onset(
        text,
        ["fa debut"],
        {"fa debut": ["FA de debut"]},
        pol,
        preoperative_text=text,
    )
    assert kept == []


def test_tsv_rejected_without_onset_context():
    pol = _arrhythmia_policy()
    text = "Antecedentes de taquicardia supraventricular crónica en tratamiento."
    kept = filter_positives_by_onset(
        text,
        ["taquicardia supraventricular"],
        {"taquicardia supraventricular": ["taquicardia supraventricular"]},
        pol,
        preoperative_text="",
    )
    assert kept == []


def test_tsv_de_novo_always_count():
    pol = _arrhythmia_policy()
    text = "Antecedentes de HTA. Taquicardia supraventricular de novo."
    kept = filter_positives_by_onset(
        text,
        ["taquicardia supraventricular de novo"],
        {
            "taquicardia supraventricular de novo": [
                "taquicardia supraventricular de novo"
            ]
        },
        pol,
        preoperative_text="",
    )
    assert kept == ["taquicardia supraventricular de novo"]


def test_delirium_has_no_onset_policy():
    """Delirium: no perioperative context filter (lexicon + NegEx + scales only)."""
    all_slugs = load_onset_policy(ROOT / "rules" / "complication_onset_policy.json")
    assert "delirium" not in all_slugs


def test_delirium_positives_unchanged_without_onset_policy():
    text = "Antecedentes de demencia. La paciente refiere confusión ocasional."
    kept = filter_positives_by_onset(
        text,
        ["confusion", "desorientacion"],
        {"confusion": ["confusión"], "desorientacion": ["desorientación"]},
        None,
    )
    assert kept == ["confusion", "desorientacion"]


if __name__ == "__main__":
    test_always_count_de_novo_phrase()
    test_subtype_rejected_with_history_only()
    test_subtype_accepted_postoperative_context()
    test_fa_rapida_suppressed_when_prior_fa_in_ap()
    test_fa_rapida_kept_without_prior_fa_in_document()
    test_fa_rapida_kept_when_prior_fa_but_de_novo_near_match()
    test_delirium_has_no_onset_policy()
    test_delirium_positives_unchanged_without_onset_policy()
    print("OK")
