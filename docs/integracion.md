# Integración en un proyecto host

## 1. Copiar artefactos

```text
host-project/
├── rules/                          ← policies/*.json
├── complication_guards.py          ← engines/complication_guards.py
├── onset_filter.py                 ← engines/onset_filter.py
├── arrhythmia_guards.py            ← opcional, legacy alta precisión
├── paralytic_ileus_guards.py       ← opcional
└── scripts/                        ← copiar los que necesites
```

Actualiza la ruta por defecto en `complication_guards.py`:

```python
_POLICY_PATH = Path(__file__).resolve().parent / "rules" / "complication_guard_policy.json"
```

## 2. Añadir un slug nuevo

### 2.1 Guard policy (`rules/complication_guard_policy.json`)

```json
{
  "mi_condicion": {
    "compose_excluders": ["\\\\bpatron falso amigo\\\\b"],
    "anchor_words": ["termino", "ancla"],
    "weak_literals": {
      "termino_debil": {
        "requires_any_in_note": ["confirmacion", "cultivo positiv"],
        "exclude_when_any_in_note": ["procedimental", "zero"]
      }
    },
    "patient_resolution_guard": {
      "diagnosis_patterns": ["mi condicion"],
      "local_negation_patterns": ["descartad", "sin"],
      "later_denial_patterns": ["resuelt", "descartad"]
    }
  }
}
```

Ver ejemplos en [`examples/`](../examples/).

### 2.2 Onset policy (`rules/complication_onset_policy.json`)

- Slug con solo historial: define `history_patterns`, `acute_override_patterns`, `always_count_literals`.
- Si **no** hay `onset_patterns`, el motor omite `filter_positives_by_onset` (solo historial).

### 2.3 Regenerar compose

Desde el host (con léxico `lexicons/<slug>.txt`):

```bash
python scripts/build_compose_configs.py
```

Esto fusiona `compose_excluders` de la guard policy en `<slug>.compose.json`.

## 3. Cableado en el evaluador

Orden recomendado (ver `run_single_condition_eval.py` en asma-regex):

```python
doc_preds = predict_documents(...)

# P6 onset
for rec, dp in zip(records, doc_preds):
    dp.positives = apply_slug_onset_policy(slug, rec.text, dp.positives, norm_to_raw, onset_policy, ...)

# P7 weak literals
for rec, dp in zip(records, doc_preds):
    dp.positives = apply_weak_literal_cooccurrence_filter(slug, rec.text, dp.positives, norm_to_raw)

pat_preds = aggregate_patient_predictions(doc_preds)

# P9 veto resolución (nivel paciente)
if slug_has_patient_resolution_guard(slug):
    for pp in pat_preds:
        if pp.prediction and should_veto_slug_positive(slug, chart_text[pp.patient_id]):
            pp.prediction = 0
```

## 4. Ciclo de tuning

1. **Baseline** — evaluar slug vs benchmark.
2. **Auditoría FN/FP** — `build_*_error_audit.py` o scripts `audit_fn_*`.
3. **Hipótesis** — añadir excluidor, weak literal o onset pattern.
4. **Ablación** — `ablate_*_rules.py` para medir ΔF1 por regla.
5. **Tests** — `pytest tests/test_complication_guards.py` (copiar tests al host).
6. **Regenerar compose** tras cambiar guard policy.

## 5. Patrones que más se reutilizan

| Patrón | ID | Archivo clave |
|--------|-----|----------------|
| Excluidores compose | P7 | `complication_guard_policy.json` → `compose_excluders` |
| Término débil + co-ocurrencia | P7b | `weak_literals` + `apply_weak_literal_cooccurrence_filter` |
| Veto resolución paciente | P9 | `patient_resolution_guard` |
| Rechazo AP/antecedentes | P6 | `complication_onset_policy.json` |
| Falsos amigos abreviatura | P7 | `arrhythmia_false_friends.json` (modelo para otros slugs) |
| Bundle procedimental | P7b | `exclude_when_any_in_note` (ej. bacteriemia 0) |

## 6. Tests en este repositorio

Los tests en `tests/` importan módulos del **proyecto host**. Para ejecutarlos:

```bash
export PYTHONPATH=/ruta/al/host-project:$PYTHONPATH
pytest tests/
```

O copiar `tests/` al host donde ya existen `negex_engine` y dependencias.
