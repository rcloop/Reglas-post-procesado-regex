# Patrones transversales entre dominios

Este documento enlaza reglas de **dos proyectos distintos** del catálogo por **familia de patrón**,
no por equivalencia literal. Sirve para revisión clínica, diseño de nuevas reglas y reutilización
de ideas sin mezclar código ni criterios entre dominios.

| Dominio | Carpeta | Contexto clínico |
|---------|---------|------------------|
| Complicaciones postoperatorias | Raíz (`policies/`, `engines/`, `docs/catalogo-reglas.md`) | 22 complicaciones Eur J Anaesthesiol 2015, notas clínicas |
| Colonoscopia NER | [`domains/colonai/`](../domains/colonai/) | 328 informes colonoscopia, esquema ColoNERAI |

---

## Índice de patrones transversales

| ID | Nombre | Idea central |
|----|--------|--------------|
| [T-HIST](#t-hist--historia-vs-hallazgo-actual) | Historia vs hallazgo actual | Rechazar menciones en antecedentes/motivo salvo contexto agudo |
| [T-NEG](#t-neg--negación-clínica) | Negación clínica | No contar spans en contexto negado |
| [T-ANCHOR](#t-anchor--co-ocurrencia--ancla-contextual) | Co-ocurrencia / ancla | Mención débil solo válida con concepto padre cercano |
| [T-FRIEND](#t-friend--falsos-amigos--abreviaturas) | Falsos amigos | Desambiguar abreviaturas por contexto local |
| [T-PROC](#t-proc--plantillas-procedimentales) | Plantillas procedimentales | Frases boilerplate que parecen hallazgo pero no lo son |
| [T-RESOL](#t-resol--resueltonegadodescartado) | Resuelto / negado / descartado | Mención en exploración negativa o cuadro cerrado |
| [T-AGG](#t-agg--agregación) | Agregación | Una verdad por documento o paciente ante menciones repetidas |
| [T-UNCERT](#t-uncert--incertidumbre) | Incertidumbre | `posible` vs `probable`, sospecha vs diagnóstico |
| [T-ENRICH](#t-enrich--enriquecimiento--promoción) | Enriquecimiento / promoción | Fusionar o promover spans según contexto |

---

## T-HIST — Historia vs hallazgo actual

**Idea:** el término aparece en bloque de historia/indicación, no como hallazgo del episodio actual.

| Campo | Complicaciones (asma-regex) | Colonoscopia (ColonAI) |
|-------|----------------------------|------------------------|
| **Patrones** | P5 ConText, P8 onset default, P9 onset de novo | C-L3, C-E05, C-E09, C-E20, C-E33, C-S10 |
| **Implementación** | `complication_onset_policy.json`, `onset_filter.py`, `context_triggers_es.json` | `entity_post_filters.py`, `location_filters.py` (`motivo_section`) |
| **Triggers típicos** | `antecedente de`, `historia de`, `portador de` | `Motivo de la exploración:`, `historia de pólipos`, `indicación:` |
| **Rescates** | `de novo`, `postoperatorio`, `presenta`, `desarrolla` | Procedimiento posterior en hallazgos (`polipectomía` tras mención en motivo) |

**Inspiración recomendada**

- ColonAI → asma: unificar reglas dispersas en política JSON declarativa por entidad.
- asma → ColonAI: modelo de secciones delimitadas por cabeceras estructuradas.

---

## T-NEG — Negación clínica

**Idea:** el span cae en contexto negado (`sin`, `no se observa`, `descartado`…).

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P3 NegEx-MES | C-L2b, C-L2b′, C-E01–E08 |
| **Implementación** | `negex_mes_es.json`, `negex_engine.py` | `location_filters.py`, `entity_post_filters.py` |
| **Granularidad** | Ventana NegEx global | Cláusula / proposición con rescate de parent |

**Inspiración recomendada**

- ColonAI → asma: negación por cláusula con `_proposition_has_real_parent` (rescate si hay hallazgo real en la misma unidad sintáctica).
- asma → ColonAI: capa NegEx para entidades sin post-filtros (`classification`, `optic_diagnosis`).

---

## T-ANCHOR — Co-ocurrencia / ancla contextual

**Idea:** no confiar en mención aislada; exigir concepto clínico padre en ventana local.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P13 weak literals, P7 composición (≥2 conceptos) | C-L4 parent label, C-S04 qualitative_without_lesion |
| **Implementación** | `complication_guard_policy.json` → `weak_literals` | `parent_labels.py`, `location_filters.py` |
| **Ventana** | Mismo bloque `Feecha:` o ±tokens | ±25 palabras o ±150 chars (parent predicho) |
| **Ejemplo** | `oliguria` solo si también `creatinina`/`AKI` | `location` regex-only solo si `polyp`/`úlcera` cerca |

**Inspiración recomendada**

- Formalizar patrón genérico `ANCHOR_COOCUR` reutilizable en ambos dominios.
- Aplicar a entidades ColonAI aún sin reglas (`classification`, `optic_diagnosis`).

---

## T-FRIEND — Falsos amigos / abreviaturas

**Idea:** misma forma textual, distinto sentido clínico según contexto.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P10 false friends | *(gap — no catálogo explícito)* |
| **Implementación** | `arrhythmia_false_friends.json`, `abbrev_span_guards` | Parcial: `motivo_lst_not_polyp` |
| **Ejemplos** | `FA` (arritmia vs bilirrubina), `PCR` (lab vs parada), `PE` (embolia vs exploración) | `LST` (polyp vs classification), `cm` (size vs MAE vs extension) |

**Inspiración recomendada**

- asma → ColonAI: adoptar `policies/ambiguous_tokens.json` con suppress/keep patterns.
- Prioridad ColonAI: `cm`/`mm`, `LST`, términos de cabecera administrativa.

---

## T-PROC — Plantillas procedimentales

**Idea:** frase estándar de técnica/exploración; anatomía o medida no indexa lesión.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P6 cabecera curso (administrativo) | C-L1, C-L2, C-L2g, C-S01 |
| **Implementación** | `negex_engine.make_course_header_span_filter` | `location_filters.PROCEDURAL_RULES` |
| **Ejemplos** | `SERVICIO - ARRITMIAS` (unidad, no diagnóstico) | `se explora ampolla por retroversión`, `se explora hasta ciego` |
| **Excepciones** | — | Hallazgo tras retroversión; hemorroides en recto sin retroversión |

**Inspiración recomendada**

- Unificar como `PROCEDURAL_TEMPLATE` en catálogo: plantilla + `span_predicate` + rescates clínicos.
- ColonAI tiene la biblioteca más rica; asma puede usar el patrón para líneas administrativas en notas.

---

## T-RESOL — Resuelto / negado / descartado

**Idea:** la condición se menciona pero el cuadro quedó resuelto, no visualizado o descartado.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P11 resolution guard, P12 escala negativa | C-L2b, C-L2b′, C-L2c, C-L2b″ |
| **Implementación** | `complication_guards.should_veto_slug_positive`, `delirium_scale_policy.json` | `location_filters.should_drop_location` |
| **Alcance** | Veto a nivel paciente en ventana DPO | Descarte a nivel cláusula u oración |
| **Ejemplos** | Neumonía «en resolución», fuga «descartada en TAC» | «No se visualiza ampolla rectal», «íleon sin lesiones» |

**Inspiración recomendada**

- ColonAI → asma: guards por cláusula para exploraciones negativas (ITU, neumonía, íleo).
- asma → ColonAI: veto document-level si entidad solo aparece en secciones de exclusión.

---

## T-AGG — Agregación

**Idea:** múltiples menciones del mismo hecho; evaluar una sola verdad consolidada.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P15 agregación paciente OR | C-E36 colapso `count` |
| **Implementación** | `run_single_condition_eval.py`, agregación por ventana | `count_doc_total.collapse_count_prediction_results` |
| **Granularidad** | Paciente × ventana DPO | Documento (máximo de conteos parseables) |
| **Auditoría** | Positivo si cualquier nota positiva | `drop_reason: count_collapsed_to_doc_total` |

**Inspiración recomendada**

- ColonAI: agregación similar para `location` sub-spans redundantes o `classification` en conclusión vs cuerpo.
- asma: inspirarse en `drop_reason` explícito al fusionar menciones.

---

## T-UNCERT — Incertidumbre

**Idea:** distinguir mención diagnóstica firme de sospecha o posibilidad.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P4 incertidumbre | *(no implementado)* |
| **Regla** | `posible`/`sospecha` → no; `probable` → sí | — |
| **Implementación** | `negex_engine.UNCERTAINTY_PRECEDING` | — |

**Inspiración recomendada**

- asma → ColonAI: capa explícita para `optic_diagnosis`, `neoplasia`, `classification`.
- Candidatos: «posible adenoma», «sospecha de», «?» en informes endoscópicos.

---

## T-ENRICH — Enriquecimiento / promoción

**Idea:** modificar spans (extender, fusionar, relabel) cuando el contexto lo justifica.

| Campo | Complicaciones | Colonoscopia |
|-------|--------------|--------------|
| **Patrones** | P7 composición SNOMED (multi-concepto) | C-L0, C-L0b, C-R01–R07, C-E11 |
| **Acciones** | Rescate por co-ocurrencia de conceptos | Extender guión/MAE; promover `size`→`lesion_extension`; relabel `polyp`→`neoplasia` |
| **Implementación** | `concept_composition.py` | `location_filters.enrich_location_spans`, `feature_parent_routing.py` |

**Inspiración recomendada**

- Misma filosofía: señal débil + contexto fuerte → etiqueta más específica.
- No trasladar lógica SNOMED a ColonAI ni enriquecimiento MAE a asma.

---

## Matriz rápida: qué NO trasladar

| Regla | Dominio | Motivo |
|-------|---------|--------|
| Ventana DPO (P0) | asma | Informe colonoscopia = episodio único |
| Composición SNOMED (P7) | asma | Labels fijos ColonAI, no multi-concepto SNOMED |
| Criterios funcionales CAM-ICU (P14) | asma | Definición clínica distinta del NER colonoscopia |
| Retroversión / válvula ileocecal (C-L1) | ColonAI | Sin equivalente en notas postoperatorias |
| Boston / MAE / biopsias seriadas | ColonAI | Terminología endoscópica específica |
| Relabel polyp→neoplasia | ColonAI | Esquema de entidades propio |

---

## Tabla de referencia cruzada

| ID transversal | asma-regex | ColonAI |
|----------------|------------|---------|
| T-HIST | P5, P8, P9 | C-L3, C-E05, C-E09, C-E20, C-E33, C-S10 |
| T-NEG | P3 | C-L2b, C-L2b′, C-E01–E08 |
| T-ANCHOR | P7, P13 | C-L4, C-S04 |
| T-FRIEND | P10 | *(gap)* |
| T-PROC | P6 | C-L1, C-L2, C-L2g, C-S01 |
| T-RESOL | P11, P12 | C-L2b, C-L2b′, C-L2c, C-L2e″ |
| T-AGG | P15 | C-E36 |
| T-UNCERT | P4 | *(gap)* |
| T-ENRICH | P7 | C-L0, C-R*, C-E11 |

---

## Mantenimiento

Al añadir una regla nueva en cualquier dominio:

1. Identificar si encaja en un patrón `T-*` existente.
2. Añadir la fila en la tabla de referencia cruzada de este documento.
3. Si es familia nueva, crear `T-NEW` con descripción y ejemplos en ambos dominios.
4. No duplicar implementación entre dominios sin adaptar criterio clínico.

---

*Última revisión: 2026-07-07.*
