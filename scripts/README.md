# Scripts del catálogo

Scripts copiados desde **asma-regex**. Están pensados para ejecutarse desde la **raíz del proyecto host**
(con `negex_engine`, `concept_composition`, léxicos, benchmark y splits).

## Generación y política

| Script | Descripción |
|--------|-------------|
| `build_compose_configs.py` | Genera `lexicons/<slug>.compose.json` desde `.txt` + guard policy |

## Auditoría de errores (FN/FP)

| Script | Slug / ámbito |
|--------|----------------|
| `build_uti_error_audit.py` | ITU — plantilla con taxonomía de causas FN/FP |
| `build_arrhythmia_error_audit.py` | Arritmia |
| `audit_fn_arrhythmia.py` | FN arritmia (exploración) |
| `audit_fn_arrhythmia_why.py` | FN arritmia — motivo detallado |
| `audit_fn_arrhythmia_no_preop_fa.py` | FN sin FA preoperatoria |
| `audit_fn_delirium.py` | FN delirium |
| `audit_fp_delirium.py` | FP delirium |
| `audit_fn_infection_uncertain_origin.py` | FN sepsis |
| `audit_empty_eval_window.py` | Pacientes sin notas en ventana DPO |
| `_audit_tp_candidates.py` | Candidatos TP para revisión |

## Ablación de reglas

| Script | Descripción |
|--------|-------------|
| `ablate_uti_rules.py` | Desactiva reglas UTI una a una; reporta ΔF1 |
| `ablate_arrhythmia_rules.py` | Idem arritmia (onset, preop FA, etc.) |

## Experimentos puntuales

| Script | Descripción |
|--------|-------------|
| `compare_fa_preop_absence_rule.py` | Comparar regla ausencia FA preoperatoria |

## Adaptar a un slug nuevo

1. Copiar `build_uti_error_audit.py` → `build_<slug>_error_audit.py`.
2. Cambiar `SLUG`, patrones clínicos (`PATTERNS`) y taxonomía `FN_CAUSES` / `FP_CAUSES`.
3. Copiar `ablate_uti_rules.py` → `ablate_<slug>_rules.py` y registrar candidatos de regla.

## Variables y rutas típicas (asma-regex)

- `data/benchmark/benchmark.csv`
- `configs/benchmark_to_slug.json`
- `rules/complication_guard_policy.json`
- `artifacts/single_condition_eval/<slug>/`

Ajustar `ROOT` y constantes al layout del proyecto host.
