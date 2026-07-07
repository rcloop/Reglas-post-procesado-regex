# Reglas de post-procesado regex (catálogo)

Catálogo reutilizable de **políticas declarativas**, **motores de guards/onset** y **reglas
contextuales** extraídos de proyectos de NLP clínico en español.

Objetivo: copiar o adaptar estas piezas en otros proyectos basados en regex + NegEx +
composición de conceptos, o en pipelines híbridos (regex + ML + post-filtros), sin
reimplementar el trial-and-error desde cero.

## Dominios incluidos

Este repositorio agrupa **proyectos distintos** en carpetas separadas bajo `domains/`:

| Dominio | Origen | Contenido |
|---------|--------|-----------|
| **Raíz** (`policies/`, `engines/`, …) | [asma-regex](https://github.com/clarabrunet/asma-regex) | 22 complicaciones postoperatorias (notas clínicas) |
| [`domains/colonai/`](domains/colonai/) | [ColonAI](https://github.com/AaronMontM/ColonAI) | Post-filtros NER en 328 informes de colonoscopia |

> **Importante:** no mezclar reglas entre dominios. El pipeline, entidades y criterios clínicos son diferentes.

**Patrones compartidos (sin mezclar código):** [`docs/patrones-transversales.md`](docs/patrones-transversales.md) — familias T-HIST, T-NEG, T-ANCHOR, etc. con referencias cruzadas P0–P15 ↔ C-L*/C-E*.

## Contenido (dominio asma-regex — raíz)

```
Reglas-post-procesado-regex/
├── policies/          # JSON de política (guards, onset, NegEx, filtros de léxico)
├── engines/           # Motores Python (guards unificados, onset, casos legacy)
├── scripts/           # Utilidades: ablación, auditoría FN/FP, compose configs
├── docs/              # Catálogo de patrones P0–P15 y criterios funcionales
├── examples/          # Fragmentos de política por slug (plantillas)
├── schemas/           # JSON Schema de evidencia regex
└── tests/             # Tests unitarios de guards/onset (requieren motor host)
```

## Pipeline de post-procesado (orden)

1. **Ventana temporal** (DPO) — en el proyecto host
2. **Léxico + NegEx + ConText** — `policies/context_triggers_es.json`, `negex_mes_mapping_policy.json`
3. **Composición de conceptos** — `scripts/build_compose_configs.py` + `policies/complication_guard_policy.json`
4. **Onset / historia** — `engines/onset_filter.py` + `policies/complication_onset_policy.json`
5. **Guards unificados** — `engines/complication_guards.py` + `policies/complication_guard_policy.json`
6. **Términos débiles + veto resolución** — misma política de guards
7. **Agregación paciente** — en el proyecto host

Diagrama y fichas de cada patrón: [`docs/catalogo-reglas.md`](docs/catalogo-reglas.md).

## Inicio rápido en otro proyecto

1. Copiar `policies/` → `rules/` (o la ruta que use tu proyecto).
2. Copiar `engines/*.py` a la raíz del proyecto host (o importar como paquete).
3. Ajustar rutas en `complication_guards.py` (`_POLICY_PATH`) si cambia la ubicación del JSON.
4. Registrar el slug en `complication_guard_policy.json` y `complication_onset_policy.json`.
5. Regenerar compose: `python scripts/build_compose_configs.py` (desde el host, con `concept_composition` y léxicos).
6. Evaluar y auditar: ver [`scripts/README.md`](scripts/README.md).

Guía detallada: [`docs/integracion.md`](docs/integracion.md).

## Políticas principales

| Archivo | Función |
|---------|---------|
| `complication_guard_policy.json` | Excluidores compose, weak literals, veto resolución por slug |
| `complication_onset_policy.json` | Filtro AP/antecedentes, always_count, acute_override |
| `arrhythmia_false_friends.json` | Falsos amigos FA (PCR, PE, etc.) |
| `delirium_scale_policy.json` | Escalas CAM-ICU / ICDSC (solo negación) |
| `context_triggers_es.json` | Triggers ConText temporalidad (español) |
| `term_filters.json` | Filtros al construir léxico desde SNOMED/UMLS |

## Scripts útiles

| Script | Uso |
|--------|-----|
| `build_compose_configs.py` | Genera `<slug>.compose.json` desde léxicos + guards |
| `build_*_error_audit.py` | Auditoría clínica FN/FP con taxonomía de causas |
| `ablate_*_rules.py` | Ablación regla a regla (ΔF1) |
| `audit_fn_*.py` / `audit_fp_*.py` | Exploración cualitativa de errores |
| `audit_empty_eval_window.py` | Pacientes sin texto en ventana DPO |

## Dependencias del proyecto host

Estos módulos **no** están en este repositorio; el catálogo asume que el proyecto destino ya tiene:

- `negex_engine.py` — matching, NegEx, ventanas, agregación
- `concept_composition.py` — composición SNOMED / excluders
- Léxicos por condición (`lexicons/<slug>.txt`)
- (Opcional) benchmark y splits para evaluación

## Contenido (dominio ColonAI)

```
domains/colonai/
├── docs/              # Catálogo C-L*, C-S*, C-E*, C-R* (location, size, entidades…)
├── policies/          # parent_labels.json
├── README.md
└── SOURCE.md
```

Catálogo completo: [`domains/colonai/docs/catalogo-reglas.md`](domains/colonai/docs/catalogo-reglas.md).

## Origen y licencia

| Dominio | Repositorio origen |
|---------|-------------------|
| Complicaciones (raíz) | [clarabrunet/asma-regex](https://github.com/clarabrunet/asma-regex) |
| Colonoscopia | [AaronMontM/ColonAI](https://github.com/AaronMontM/ColonAI) |

Mantener referencia al repositorio origen al reutilizar.

## Referencias

- Complicaciones — catálogo P0–P15: [`docs/catalogo-reglas.md`](docs/catalogo-reglas.md)
- Colonoscopia — catálogo ColonAI: [`domains/colonai/docs/catalogo-reglas.md`](domains/colonai/docs/catalogo-reglas.md)
- Patrones transversales entre dominios: [`docs/patrones-transversales.md`](docs/patrones-transversales.md)
- Criterios funcionales multi-eje (delirium, etc.): [`docs/criterios-funcionales.md`](docs/criterios-funcionales.md)
