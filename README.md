# Reglas de post-procesado regex (catálogo)

Catálogo reutilizable de **políticas declarativas**, **motores de guards/onset** y **scripts de tuning**
extraídos del proyecto [asma-regex](https://github.com/clarabrunet/asma-regex) (detección de
complicaciones postoperatorias en notas clínicas en español).

Objetivo: copiar o adaptar estas piezas en otros proyectos de NLP clínico basados en regex +
NegEx + composición de conceptos, sin reimplementar el trial-and-error desde cero.

## Contenido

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

## Origen y licencia

Extraído del trabajo de tuning en **asma-regex** (22 complicaciones Eur J Anaesthesiol 2015).
Mantener referencia al repositorio origen al reutilizar.

## Referencias

- Catálogo completo de patrones: [`docs/catalogo-reglas.md`](docs/catalogo-reglas.md)
- Criterios funcionales multi-eje (delirium, etc.): [`docs/criterios-funcionales.md`](docs/criterios-funcionales.md)
