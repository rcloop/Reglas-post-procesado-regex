# Enriquecimiento y routing de features

Fuente de verdad: `feature_parent_routing.py`, `count_doc_total.py`, `entity_post_filters.py`.

Estas reglas **modifican** spans (extienden, promueven, fusionan) además de descartar.

---

## Parents por tipo de medida

### Focal → `size`

Parents: `polyp`, `lipoma`, `angiodysplasia`, `diverticula`, `hemorrhoid`, `hemorrhoids`

### Extensivo → `lesion_extension` / `lumen_ocupation`

Parents: `ulcer`, `ulceration`, `neoplasia`, `scar`, `stenosis`, `stricture`,
`mucosal_inflammation`, `mass`, `lesion`, `extrinsic_compression`, `radiation_proctitis`, `anastomosis`

---

## Promoción `size` → `lesion_extension`

| ID | promote_reason | Condición |
|----|----------------|-----------|
| C-R01 | `extent_verb_parent_promote` | Verbo de extensión (`se extiende`, `afectando`…) + parent extenso |
| C-R02 | `longitudinal_extent_promote` | Span con `desde/hasta`, cm MAE, cuadrantes… + parent extenso |
| C-R03 | `scar_extent_promote` | «cicatriz extensa de unos N mm» |
| C-R04 | `valvular_stenosis_extent_promote` | Estenosis valvular + rango mm |
| C-R05 | `ulcer_area_extent_promote` | «área triangular de N-N mm» + contexto úlcera |
| C-R06 | `area_mucosa_extent_promote` | «área mucosa de N cm» |
| C-R07 | `extrinsic_compression_extent_promote` | «zona de N mm» + compresión extrínseca |

**No promueve** si hay contexto de pólipo (`polyp`, Paris, NICE, asa fría, LST…).

---

## Descarte `lesion_extension`

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-R10 | `parent_focal_drop_extension` | Extension cerca de parent focal (pólipo…) |
| C-R11 | `polyp_context_drop_extension` | Contexto procedimental de pólipo |
| C-R12 | `anchor_focal_drop_extension` | Ancla textual focal sin parent predicho |
| C-R13 | `bare_dimension_drop` | Solo «N-N mm/cm» sin verbo de extensión ni marcador longitudinal |
| C-R14 | `reach_exploration_distance` | Misma regla que size C-S01 |
| C-R15 | `size_priority_overlap` | `lesion_extension` solapa `size` → gana `size` |

---

## Inyección regex de `lesion_extension`

Tras promoción, el pipeline puede añadir spans `lesion_extension` desde regex (`patterns_v6`)
si no están ya cubiertos por predicciones existentes.

---

## Colapso de `count` (C-E36)

**Problema:** el informe repite el total («4 pólipos» en exploración + «1 pólipo» por segmento).

**Solución:**

1. Parsear todos los spans `count` con contexto pólipo/lesión.
2. Calcular `doc_total = max(valores)`.
3. Conservar un solo span anclado en la primera mención relevante.
4. Registrar el resto con `drop_reason: count_collapsed_to_doc_total`.

**Evaluación:** el protocolo ColonAI compara **totales por documento**, no cada mención suelta.

---

## Ventanas de contexto

| Parámetro | Valor |
|-----------|-------|
| `PREDICTED_PARENT_WINDOW_CHARS` | 150 |
| `DEFAULT_LESION_NEO_CONTEXT_WINDOW` | 120 |
