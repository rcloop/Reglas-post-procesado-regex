# Procedencia

Contenido extraído del repositorio de desarrollo:

- **Origen:** [clarabrunet/asma-regex](https://github.com/clarabrunet/asma-regex)
- **Contexto:** detección regex de 22 complicaciones postoperatorias (notas clínicas ES)
- **Fecha de exportación:** 2026-07-07

## Qué incluye esta exportación

| Componente | Descripción |
|------------|-------------|
| `policies/` | Políticas JSON de guards, onset, NegEx, filtros |
| `engines/` | `complication_guards.py`, `onset_filter.py`, guards legacy |
| `scripts/` | Ablación, auditoría FN/FP, build compose |
| `docs/catalogo-reglas.md` | Catálogo de patrones P0–P15 |
| `examples/` | Fragmentos por slug para copiar/pegar |

## Sincronización futura

Para actualizar desde asma-regex, volver a copiar los archivos listados en `README.md`
y revisar el diff de `policies/complication_guard_policy.json` y `complication_onset_policy.json`.
