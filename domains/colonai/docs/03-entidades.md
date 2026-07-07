# Reglas por entidad (excepto location y size)

Fuente de verdad: `entity_post_filters.py`.

---

## `polyp`

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-E01 | `sin_before_lesiones_polyp` | «lesiones/lesión» inmediatamente tras «sin» |
| C-E02 | `negated_recidiva_polyp` | «recidiva» negada (sin signos/evidencia de…) |
| C-E03 | `oncology_history_recidiva_polyp` | «recidiva» en historia oncológica (motivo), no hallazgo endoscópico |
| C-E04 | `no_se_observan_lesion_polyp` | Tras «No se observan (otras)» |
| C-E05 | `indication_history_polyp` | «pólipo(s)» en motivo/indicación sin procedimiento posterior en hallazgos |
| C-E06 | `negated_exploration_lesion_polyp` | Tras exploración negada (sin hallar/apreciarse/observar…) |
| C-E07 | `restos_lesion_polyp` | Tras «sin evidenciar/identificar (restos de)» |
| C-E08 | `polyp_not_found_polyp` | Pólipo no encontrado/recuperado |
| C-E09 | `historia_polyp_motivo` | «historia de pólipos» / «antecedente de pólipo» en cabecera motivo |
| C-E10 | `motivo_lst_not_polyp` | «LST/LST-NG» en motivo (contexto classification, no polyp) |

### Relabel (no es drop puro)

| ID | drop_reason | Efecto |
|----|-------------|--------|
| C-E11 | `polyp_lesion_relabeled_neoplasia` | `polyp` «lesión/lesiones» → `neoplasia` si contexto neoplásico |
| C-E12 | `polyp_lesion_suppressed_neoplasia_overlap` | Elimina `polyp` si ya hay `neoplasia` solapada |

---

## `neoplasia`

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-E20 | `indication_history_neoplasia` | «neoplasia» aislada en motivo/indicación/historia |

### Suplemento (añade span)

| ID | meta.sources | Descripción |
|----|--------------|-------------|
| C-E21 | `postfilter_lesion_neo_context` | Añade `neoplasia` si «lesión» en texto + términos neo sin span existente |

Términos de contexto: `neoproliferativ*`, `neopoliferativ*` (typo), `infiltrativ*`, `neoplas*`.
Términos solo en «Orientación diagnóstica» se ignoran si la lesión está fuera de esa sección.

---

## `count`

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-E30 | `indefinite_article_before_lesion` | «una/uno/un» como artículo antes de «lesión» |
| C-E31 | `article_before_preparacion_count` | «una» antes de «preparación» (mala preparación) |
| C-E32 | `multiples_biopsias_procedure_count` | «múltiples» antes de «biopsias (1)» en línea procedimental |
| C-E33 | `motivo_antecedente_polyp_count` | Número en «antecedente de N pólipo(s)» (historia) |
| C-E34 | `angiodisplasia_breakdown_count` | «una/dos/tres» en desglose por sitio tras «tratamiento de N angiodisplasias» |
| C-E35 | `fcs_report_polyp_count` | Conteo en línea de FCS previa (`FCS abr 2015: N pólipos…`) |

### Colapso document-level

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-E36 | `count_collapsed_to_doc_total` | Elimina menciones duplicadas; conserva **un** span con el **máximo** parseable |

Contexto de conteo: solo spans inmediatamente antes de `pólipo/lesión` (salvo modo `all`).

Valores parseables: dígitos, palabras (`dos`, `tres`…), `x3`, rangos `3-4` (toma el máximo).

---

## `lumen_ocupation`

| ID | drop_reason | Descripción |
|----|-------------|-------------|
| C-E40 | `no_estenosante_not_occupation` | «no estenosante» es descriptivo, no ocupación circunferencial |

---

## `boston`

| ID | Acción | Descripción |
|----|--------|-------------|
| C-E50 | Drop | Elimina span Boston **cualitativo** cuando ya hay puntuación numérica BBPS en el informe |

Implementación: `patterns_v6.filter_boston_spans` (reutilizado desde motor regex).

---

## Entidades sin reglas activas

| Entidad | Notas |
|---------|-------|
| `procedure_extension` | El alcance lo distingue el motor; las reglas `location` evitan FP de alcance |
| `optic_diagnosis` | Sin post-filtros |
| `classification` | Sin post-filtros |
| `lesion_extension` | Reglas en [04-enriquecimiento.md](04-enriquecimiento.md) |
