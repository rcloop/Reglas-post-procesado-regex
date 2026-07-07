# Catálogo de reglas — ColonAI (colonoscopia)

Índice maestro de post-filtros para el pipeline híbrido ColonAI.
Cada regla tiene un **ID** (`C-xx`) para referenciarla en issues y revisiones clínicas.

**Dominio:** NER en informes de colonoscopia (328 docs, esquema Label Studio ColoNERAI).

**Relacionado:** [`README.md`](../README.md) · [`00-pipeline.md`](00-pipeline.md) · [`01-location.md`](01-location.md) · [`02-size.md`](02-size.md) · [`03-entidades.md`](03-entidades.md) · [`04-enriquecimiento.md`](04-enriquecimiento.md)

---

## Tabla resumen por entidad

| Entidad | Reglas activas | Tipo principal | Doc |
|---------|---------------:|----------------|-----|
| `location` | 25+ | Descarte contextual + enriquecimiento | [01-location.md](01-location.md) |
| `size` | 15 | Descarte (medida no lesional) | [02-size.md](02-size.md) |
| `lesion_extension` | 6 | Descarte + promoción desde `size` | [04-enriquecimiento.md](04-enriquecimiento.md) |
| `polyp` | 10 | Descarte histórico/negado + relabel | [03-entidades.md](03-entidades.md) |
| `count` | 6 + colapso | Descarte + total documento | [03-entidades.md](03-entidades.md) |
| `neoplasia` | 2 | Descarte histórico + suplemento contexto | [03-entidades.md](03-entidades.md) |
| `lumen_ocupation` | 1 | Descarte descriptivo | [03-entidades.md](03-entidades.md) |
| `boston` | 1 | Descarte cualitativo redundante | [03-entidades.md](03-entidades.md) |
| `procedure_extension` | — | No post-filtro (alcance lo captura el motor) | — |
| `optic_diagnosis` | — | Sin reglas activas | — |
| `classification` | — | Sin reglas activas | — |

---

## Biblioteca de patrones

### C-L0 — Enriquecimiento compuesto con guión

| Campo | Valor |
|-------|-------|
| **ID** | `C-L0` |
| **Entidad** | `location` |
| **Acción** | **Extiende** (no descarta) |
| **Qué hace** | Une spans unidos por guión: `ángulo esplénico-c.transverso` |
| **drop_reason** | — (enriquecimiento) |

### C-L1 — Plantillas procedurales

| Campo | Valor |
|-------|-------|
| **ID** | `C-L1` |
| **Entidad** | `location` |
| **Plantillas** | `ampolla_retroversion`, `se_verb_valvula_ileocecal`, `visualiza_ileon_distal`, `ileon_terminal_normal`, `explora_recto_sin_retroversion`, `explora_colon_derecho`, `explora_colon_izquierdo` |
| **drop_reason** | `procedural:<id>` |
| **Excepciones** | Ampolla + hallazgo (angiodisplasia, pólipo); recto sin retroversión + hemorroides |

Detalle: [01-location.md](01-location.md#c-l1-plantillas-procedurales)

### C-L2 — Alcance `se … hasta`

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2` |
| **drop_reason** | `procedure_reach_se_hasta` |
| **Ejemplo FP** | «Se explora hasta ciego» |
| **No descarta** | «desde 14 cm hasta 9 cm de MAE» (rango lesional) |

### C-L2b — Negación + lesiones

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2b` |
| **Variantes** | `preceded_by_sin_lesiones`, `sin_lesiones_in_proposition` |
| **Ejemplo** | «íleon terminal sin lesiones», «En ciego no se observan lesiones» |

### C-L2b′ — Exploración negada

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2b′` |
| **drop_reason** | `neg_exploration_location` |
| **Ejemplo** | «no se consigue acceder a ileon», «No se visualiza la ampolla rectal» |

### C-L2c — Oración de exploración pura

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2c` |
| **drop_reason** | `exploration_sentence_only` |
| **Ejemplo** | «Se explora detenidamente toda la mucosa colónica hasta el ciego» |

### C-L2d — Lista biopsias seriadas

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2d` |
| **drop_reason** | `after_biopsy_seriadas_list` |
| **Ejemplo** | «muestras seriadas de: ileon (Bote 1), colon derecho (Bote 2)…» |

### C-L2e — Resumen multi-lesión itemizado

| Campo | Valor |
|-------|-------|
| **ID** | `C-L2e` |
| **drop_reason** | `aggregate_multi_lesion_itemized` |
| **Ejemplo** | «3 pólipos en todo el trayecto: -En colon transverso…» |

### C-L2e′ / C-L2e″ / C-L2f / C-L2g

| ID | drop_reason | Resumen |
|----|-------------|---------|
| C-L2e′ | `melanosis_coli_extent` | Melanosis coli difusa, no sitio de lesión |
| C-L2e″ | `cicatriz_polipectomia_visualiza` | Cicatriz de polipectomía previa |
| C-L2f | `fijacion` | Fijación de asas / progresión endoscópica |
| C-L2g | `vic_ileon_explored_normal` | VIC/íleon explorado normal sin hallazgo |

### C-L3 — Sección Motivo

| Campo | Valor |
|-------|-------|
| **ID** | `C-L3` |
| **drop_reason** | `motivo_section` |
| **Rango** | `Motivo de la exploración:` → siguiente cabecera (`Preparación`, `Exploración`…) |

### C-L4 — Ancla parent label (solo regex)

| Campo | Valor |
|-------|-------|
| **ID** | `C-L4` |
| **drop_reason** | `no_parent_label_anchor_within_25_words` |
| **Condición** | Span `location` **solo-regex** sin parent en ±25 palabras |
| **Parent labels** | Ver [`policies/parent_labels.json`](../policies/parent_labels.json) |

### C-S01–C-S15 — Reglas `size`

Ver tabla completa en [02-size.md](02-size.md).

### C-E01–C-E10 — Reglas otras entidades

Ver [03-entidades.md](03-entidades.md).

### C-R01–C-R08 — Enriquecimiento y routing

Ver [04-enriquecimiento.md](04-enriquecimiento.md).

---

## Impacto de referencia (328 docs, gold original)

Última evaluación en ColonAI (`evaluations/vs_original_gold/`):

| Métrica | Con post-filtros |
|---------|-----------------:|
| Macro F1 (11 entidades) | 0.836 |
| Micro F1 | 0.856 |
| FP totales | 683 |
| FN totales | 320 |

Entidades con más error residual: `location`, `classification`.

Desglose histórico de `drop_reason` para `location` (~425 spans descartados): ver
[`01-location.md`](01-location.md#impacto-referencia).

---

## Mantenimiento

Al añadir o cambiar una regla en ColonAI:

1. Implementar en el módulo Python correspondiente.
2. Asignar `drop_reason` único y estable.
3. Actualizar el `.md` del dominio en este catálogo.
4. Re-ejecutar `apply_post_filters.py` + `run_gold_evaluations.py`.
5. Actualizar conteos en esta sección si cambia el impacto global.

---

*Última revisión del catálogo ColonAI: 2026-07-07.*
