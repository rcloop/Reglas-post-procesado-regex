# Procedencia — ColonAI

| Campo | Valor |
|-------|-------|
| **Repositorio** | [AaronMontM/ColonAI](https://github.com/AaronMontM/ColonAI) |
| **Rama** | `final` |
| **Carpeta origen** | `post_filters/` |
| **Dataset** | 328 informes de colonoscopia anotados (ColoNERAI / Label Studio) |
| **Idioma** | Español (esporádico catalán en el corpus) |
| **Fecha de exportación al catálogo** | 2026-07-07 |

## Qué incluye esta exportación

Documentación estructurada de las reglas activas en producción. El código ejecutable
permanece en ColonAI; este dominio es un **catálogo de referencia** para revisión clínica
y reutilización en otros motores (regex, LLM + post-filtros compartidos).

## Sincronización futura

Tras cambiar reglas en ColonAI (`location_filters.py`, `size_filters.py`, `entity_post_filters.py`):

1. Actualizar el `.md` correspondiente en `domains/colonai/docs/`.
2. Actualizar `docs/catalogo-reglas.md` (tabla resumen y conteos de impacto si hay nueva eval).
3. Revisar `policies/parent_labels.json` si cambia `parent_labels.py`.
