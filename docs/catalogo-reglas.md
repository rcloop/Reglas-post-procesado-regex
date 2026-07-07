# Catálogo de reglas de detección de complicaciones

Documento de referencia **versionado y público** para el repositorio. Resume las
reglas del pipeline regex y las presenta como **patrones reutilizables** que
pueden inspirar la detección de cualquiera de las 22 complicaciones del
checklist Eur J Anaesthesiol 2015 (o complicaciones nuevas).

**Audiencia:** desarrolladores, revisores clínicos y colaboradores externos que
no tengan el benchmark local.

**Relacionado:** [`README.md`](../README.md) · [`eval_pipeline_policy.json`](../configs/eval_pipeline_policy.json) · [`complication_terminology.json`](../configs/complication_terminology.json) · [`docs/README.md`](README.md)

---

## Cómo usar este catálogo

1. **Elegir complicación** en la [tabla resumen](#tabla-resumen-por-complicación) (sección 5).
2. **Ver qué patrones ya aplican** (columna *Activo*) y cuáles son candidatos
   (*Inspiración*).
3. **Abrir la ficha del patrón** (sección 4) para saber dónde está en código y
   cómo activarlo en otro slug.
4. **Regenerar activos** tras cambiar política o léxico:
   `python scripts/build_compose_configs.py` (o `run_lexicon_pipeline.py build compose --slug <slug>`).

Las reglas no son exclusivas de un slug: la arritmia aporta patrones de
*falsos amigos* y *onset de novo*; el delirio aporta *criterios funcionales
multi-eje*; el íleo aporta *guards de resolución/diferencial*. Cualquier
complicación puede adoptar variantes de estos patrones.

---

## 1. Arquitectura del pipeline

Orden de aplicación en evaluación (`scripts/run_single_condition_eval.py`):

```mermaid
flowchart TD
    A[Nota clínica] --> B[P0 Ventana temporal DPO]
    B --> C[P1 Léxico exacto]
    C --> D[P2 NegEx + incertidumbre]
    D --> E[P3 ConText temporalidad]
    E --> F[P4 Filtro span cabecera curso]
    F --> G[P5 Composición SNOMED]
    G --> H[P6 Onset / historia]
    H --> I[P7 Guards unificados]
    I --> J[P7b Términos débiles]
    J --> K[P8 Rama funcional]
    K --> L[P9 Agregación + veto resolución]
```

**Política global:** [`configs/eval_pipeline_policy.json`](../configs/eval_pipeline_policy.json)

**22 slugs:** [`lexicons/complications_index.json`](../lexicons/complications_index.json)

---

## 2. Inventario de archivos de reglas

| Carpeta / archivo | Rol |
|-------------------|-----|
| `lexicons/<slug>.txt` | Términos de detección (SNOMED + UMLS + `doc_literals`) |
| `lexicons/<slug>.compose.json` | Composición de conceptos (generado) |
| `lexicons/<slug>.functional.json` | Criterios funcionales multi-eje (opcional) |
| `configs/complication_terminology.json` | Definición clínica, SNOMED/CUI, ventana DPO |
| `configs/functional_criteria/<slug>.json` | Perfil operacional funcional (opcional) |
| `rules/complication_onset_policy.json` | Onset postoperatorio / rechazo AP |
| `rules/negex_mes_es.json` | Negación clínica (NegEx-MES español) |
| `rules/context_triggers_es.json` | Temporalidad (`había presentado`, `antecedente de`…) |
| `rules/term_filters.json` | Calidad al construir léxico desde SNOMED/UMLS |
| `rules/anatomy_tokens.json` | Tokens anatómicos (composición) |
| `rules/delirium_scale_policy.json` | Escalas de cribado delirio (solo negativo) |
| `rules/complication_guard_policy.json` | Política declarativa: excluidores, weak literals, veto resolución (19 slugs) |
| `rules/arrhythmia_false_friends.json` | Falsos amigos FA |
| `complication_guards.py` | Motor unificado (`make_slug_mention_span_filter`, weak literals, veto) |
| `arrhythmia_guards.py` / `paralytic_ileus_guards.py` | Guards legacy de alta precisión |
| `negex_engine.py` / `onset_filter.py` / `concept_composition.py` | Motor regex, onset e historia, composición |

---

## 3. Ventanas temporales de evaluación

Definidas en [`configs/complication_terminology.json`](../configs/complication_terminology.json)
(`eval_time_window`). El detector solo busca en bloques `Feecha:` dentro del
intervalo **desde fecha de cirugía** (benchmark).

| Slug | Ventana DPO | Referencia clínica |
|------|-------------|-------------------|
| `aki` | 0–7 | KDIGO / definición doc ≤7 días |
| `postoperative_hemorrhage` | 0–3 | Pérdida sangre ≤72 h |
| `paralytic_ileus` | 0–30 | Íleo ≥3 d PO (tope eval 30 d) |
| `ssi_deep` | 0–30 (365 si implante) | CDC SSI profunda |
| Resto (18 slugs) | 0–30 | Convención NSQIP / default proyecto |

**Patrón reutilizable:** al añadir una complicación, fijar siempre
`start_offset_days` / `end_offset_days` en `complication_terminology.json`
antes de tunear léxico.

---

## 4. Biblioteca de patrones de reglas

Cada patrón tiene un **ID** para referenciarlo en issues, PRs y la tabla de la
sección 5.

### P0 — Ventana postoperatoria

| Campo | Valor |
|-------|-------|
| **ID** | `P0-eval-window` |
| **Qué hace** | Recorta el texto a notas entre DPO inicio y fin; opcionalmente desde fecha IQ del benchmark. |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `negex_engine.filter_chart_eval_window_raw`, `eval_pipeline_policy.json` → `preprocess` |
| **Inspiración para otros slugs** | Complicaciones con ventana distinta (p. ej. hemorragia 72 h, AKI 7 d) solo cambian config; la lógica es común. |

---

### P1 — Léxico terminológico (SNOMED + UMLS)

| Campo | Valor |
|-------|-------|
| **ID** | `P1-lexicon-build` |
| **Qué hace** | Construye `lexicons/<slug>.txt` desde conceptos SNOMED, CUIs UMLS y `doc_literals` del doc de definiciones. |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `scripts/build_complication_lexicons.py`, `configs/complication_terminology.json` |
| **Filtros de calidad** | `rules/term_filters.json` (rechaza `(finding)`, abreviaturas ruidosas, etc.) |
| **Inspiración** | Añadir `doc_literals` para formas clínicas españolas que SNOMED no trae (ej. `FA de debut` en arritmia). |

---

### P2 — Normalización y match exacto

| Campo | Valor |
|-------|-------|
| **ID** | `P2-lemma-match` |
| **Qué hace** | Lemma spaCy (`es_core_news_sm`), strip de acentos, Aho-Corasick exacto; abreviaturas cortas (`FA`, `ITU`) sin lematizar. |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `negex_engine.py`, `eval_pipeline_policy.json` → `regex` |
| **Inspiración** | Mantener lista `_SHORT_LEXICON_TERMS` al introducir siglas de 2–3 letras en nuevos slugs. |

---

### P3 — Negación (NegEx-MES)

| Campo | Valor |
|-------|-------|
| **ID** | `P3-negex` |
| **Qué hace** | Suprime menciones negadas (`no`, `sin`, `descartado`, `ausencia de`…). |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `rules/negex_mes_es.json`, `rules/negex_mes_mapping_policy.json` |
| **Inspiración** | Revisar triggers si un slug tiene muchos FP por plantillas de exclusión («sin signos de neumonía»). |

---

### P4 — Incertidumbre clínica (`posible` vs `probable`)

| Campo | Valor |
|-------|-------|
| **ID** | `P4-uncertainty` |
| **Qué hace** | `posible`, `sospecha`, `?` → **no cuenta**; `probable` → **sí cuenta**. |
| **Aplica a** | Los 22 slugs (léxico y composición) |
| **Implementación** | `negex_engine.UNCERTAINTY_PRECEDING`, README sección *Clinical uncertainty* |
| **Inspiración** | Útil en infecciones, íleo, SSI: evita positivar diagnósticos solo planteados. Si un slug necesita más recall en «compatible con», valorar excepción documentada (no por defecto). |
| **Regla documento** | Una sola mención afirmativa en el ingreso positiva al paciente. |

---

### P5 — Temporalidad / historia (ConText)

| Campo | Valor |
|-------|-------|
| **ID** | `P5-history-context` |
| **Qué hace** | Suprime eventos históricos (`había presentado`, `antecedente de`, `episodio previo`…). |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `rules/context_triggers_es.json` |
| **Inspiración** | Ampliar `history_of_preceding` con frases multi-palabra del corpus (conservador). Crítico en ITU crónica, FA de base, neumonía previa. |

---

### P6 — Filtro cabecera de curso clínico

| Campo | Valor |
|-------|-------|
| **ID** | `P6-course-header` |
| **Qué hace** | Descarta hits en la línea `SERVICIO - (UNIDAD) ESPECIALIDAD` (unidad administrativa, no diagnóstico). |
| **Aplica a** | Los 22 slugs |
| **Implementación** | `negex_engine.make_course_header_span_filter` |
| **Inspiración** | Patrón clave para «ARRITMIAS» como servicio; análogo: «INFECCIOSAS», «UROLOGÍA» sin diagnóstico en la misma línea. |

---

### P7 — Composición de conceptos SNOMED

| Campo | Valor |
|-------|-------|
| **ID** | `P7-composition` |
| **Qué hace** | Si no hay match léxico, busca ≥2 conceptos distintos en ventana de tokens; rescate typo Levenshtein-1; excluye anatomía pura. |
| **Aplica a** | Slugs con `lexicons/<slug>.compose.json` (los 22 tras `build_compose_configs.py`) |
| **Implementación** | `concept_composition.py`, `scripts/build_compose_configs.py` |
| **Knobs por defecto** | `min_distinct=2`, `max_token_window=5`, `fuzzy_max_edits=1` |
| **Excluidores globales** | `PCR` como proteína C reactiva (no parada cardíaca) |
| **Tokens onset en composición** | `debut`, `novo`, `postoperatoria`, `postop`… en todos los slugs |
| **Inspiración** | Cualquier slug con sinónimos separados en SNOMED (`síndrome` + `confusional`). Ajustar `anchor_words` y `extra_excluders` en `SLUG_OVERRIDES`. |

**Overrides actuales en composición:**

| Slug | Ajuste |
|------|--------|
| `paralytic_ileus` | Excluidores anatómicos ileo/ileostomía; anclas `ileo`, `paralitico` |
| `arrhythmia` | Excluidores FA lab/catalán; `fa`/`af` no como singleton |
| `delirium` | Excluidores delirio negado; anclas `delirio`, `delirium` |
| `cardiac_arrest` | `max_token_window=4` |
| `gi_bleeding` | `max_token_window=5` |

---

### P8 — Onset e historia en antecedentes (política `default`)

| Campo | Valor |
|-------|-------|
| **ID** | `P8-onset-default` |
| **Qué hace** | Rechaza menciones en AP/antecedentes salvo contexto agudo/postoperatorio en ±90 caracteres. |
| **Aplica a** | Todos los slugs (vía `default` en onset policy) |
| **Implementación** | `rules/complication_onset_policy.json` → `slugs.default`, `onset_filter.py` |
| **Inspiración** | Base para cualquier complicación **crónica vs aguda**: TVP previa, neumonía de base, ERC. |

**Elementos de `default` reutilizables:**

- `always_count_literals`: `de novo`, `postoperatorio`, `perioperatorio`…
- `acute_override_patterns`: `presenta`, `desarrolla`, `tras cirugía`…
- `history_patterns`: `crónico`, `de base`, `portador de`…
- `reject_conditional_si_prefix`: plan condicional «si FA» / PRN no cuenta

---

### P9 — Onset específico *de novo* (plantilla arritmia)

| Campo | Valor |
|-------|-------|
| **ID** | `P9-onset-de-novo` |
| **Qué hace** | Política extendida: términos desnudos (`fa`, `arritmia`) exigen marcadores de episodio agudo; suprime cronicidad y listados en AP. |
| **Aplica a** | `arrhythmia` (implementado); **plantilla** para IAM de novo, TVP nueva, bloqueo AV nuevo… |
| **Implementación** | `rules/complication_onset_policy.json` → `slugs.arrhythmia`, `onset_filter._filter_arrhythmia_positives` |
| **Inspiración** | Copiar bloque `arrhythmia` a nuevo slug en JSON + tests en `tests/test_onset_filter.py`. |
| **Doc detalle** | [`eval_arritmia.md`](eval_arritmia.md), [`arrhythmia_fa_cardiac_context.md`](arrhythmia_fa_cardiac_context.md) |

---

### P10 — Falsos amigos / abreviaturas ambiguas

| Campo | Valor |
|-------|-------|
| **ID** | `P10-false-friends` |
| **Qué hace** | Span filter que descarta abreviaturas con otro sentido en contexto local. |
| **Aplica a** | `arrhythmia`; también `cardiac_arrest` (`PCR` lab), `pulmonary_embolism` (`PE` exploración) vía `complication_guard_policy.json` |
| **Implementación** | `arrhythmia_guards.py`, `complication_guards.span_is_abbrev_false_friend` |
| **Inspiración** | Replicar para: `PCR` (lab vs parada), `PE` (embolia vs physical exam), `MINS` vs otras siglas, `OR` (quirófano vs odds ratio en tablas). Patrón: `make_<slug>_mention_span_filter` + JSON de `suppress_patterns` / `keep_patterns`. |

---

### P11 — Guard de resolución / diferencial / negación tardía

| Campo | Valor |
|-------|-------|
| **ID** | `P11-resolution-guard` |
| **Qué hace** | Veto a nivel paciente si el cuadro quedó resuelto, descartado o solo figura en diferencial. |
| **Aplica a** | `paralytic_ileus` + 8 slugs con `patient_resolution_guard` en `complication_guard_policy.json` (neumonía, ITU, SSI×3, fuga, GI, hemorragia PO) |
| **Implementación** | `paralytic_ileus_guards.py`, `complication_guards.should_veto_slug_positive` |
| **Inspiración** | Neumonía «en resolución», fuga anastomótica «descartada en TAC», delirio «CAM negativo» (parcialmente cubierto por P12). Útil cuando el léxico captura menciones históricas en el mismo ingreso. |
| **Doc** | [`eval_ileo.md`](eval_ileo.md) |

---

### P12 — Escalas de cribado (filtro negativo)

| Campo | Valor |
|-------|-------|
| **ID** | `P12-scale-negative` |
| **Qué hace** | Dentro de anclas de escala (CAM-ICU, ICDSC, Nu-DESC), suprime el término del léxico si la lectura es negativa; no añade positivos desde puntuación. |
| **Aplica a** | `delirium` |
| **Implementación** | `delirium_scales.py`, `rules/delirium_scale_policy.json` |
| **Inspiración** | Adaptar a qSOFA/NEWS negativos, escalas de dolor que mencionan «confusión» en ítems, etc. |

---

### P13 — Términos débiles con co-ocurrencia en bloque

| Campo | Valor |
|-------|-------|
| **ID** | `P13-weak-term-cooccur` |
| **Qué hace** | Términos aislados débiles (`desorientado`, `agitado`) solo cuentan si ≥N grupos de criterio aparecen en el **mismo bloque** `Feecha:`. |
| **Aplica a** | `delirium` (≥4/8 grupos); `urinary_tract_infection` (`disuria`); `bacteremia` (`hemocultivo`); `aki` (`oliguria`) |
| **Implementación** | `complication_guards.apply_weak_literal_cooccurrence_filter` (delirio delega en `delirium_scales`) |
| **Inspiración** | Sepsis: fiebre + leucocitos + foco; AKI: creatinina + oliguria + «lesión renal»; neumonía: infiltrado + fiebre + antibiótico. |

---

### P14 — Criterios funcionales multi-eje (EJA / ICDSC-like)

| Campo | Valor |
|-------|-------|
| **ID** | `P14-functional-axes` |
| **Qué hace** | Positivo si ≥M de N ejes sintomáticos en ventana (bloques `Feecha:` independientes); bypass con diagnóstico formal o escala positiva. |
| **Aplica a** | `delirium` (3 de 5 ejes; bypass CAM-ICU+/ICDSC≥4) |
| **Implementación** | `functional_criteria.py`, `delirium_functional.py`, `configs/functional_criteria/delirium.json`, `lexicons/delirium.functional.json` |
| **Estado eval** | Rama aparcada por defecto (`functional_temporal.disabled_slugs`); activar con `--functional-temporal` |
| **Inspiración** | Íleo paralítico (FAMIS + SNG + distensión — rama archivada), ARDS (Berlín), KDIGO AKI. Ver [`functional_criteria.md`](functional_criteria.md). |
| **Doc** | [`delirium_functional_vocab.md`](delirium_functional_vocab.md), [`eval delirio.md`](eval%20delirio.md) |

---

### P15 — Agregación paciente OR

| Campo | Valor |
|-------|-------|
| **ID** | `P15-patient-or` |
| **Qué hace** | Paciente positivo si cualquier documento en ventana positiva; ramas léxico y funcional se combinan con OR. |
| **Aplica a** | Todos; combinado explícito en `delirium` |
| **Implementación** | `run_single_condition_eval.py`, `eval_pipeline_policy.json` → `functional_temporal.patient_combine` |

---

## 5. Tabla resumen por complicación

Leyenda: **Activo** = en producción hoy · **—** = no implementado · **Candidato** = patrón recomendable según definición EJA / auditorías.

| # | Slug | Ventana DPO | Patrones activos | Próximo tuning | Auditoría |
|---|------|-------------|------------------|----------------|-----------|
| 1 | `aki` | 0–7 | P0–P8, P7†, P13†, P15 | P14 KDIGO | — |
| 2 | `ards` | 0–30 | P0–P8, P7†, P15 | P14 Berlín, P11 | — |
| 3 | `anastomotic_leak` | 0–30 | P0–P8, P7†, P11†, P15 | P10 fuga fugaz | — |
| 4 | `arrhythmia` | 0–30 | P0–P10, P9†, P15 | — | [`eval_arritmia.md`](eval_arritmia.md) |
| 5 | `cardiac_arrest` | 0–30 | P0–P8, P7†, P10†, P15 | — | — |
| 6 | `cardiogenic_pulmonary_edema` | 0–30 | P0–P8, P7†, P15 | P9 de novo | — |
| 7 | `dvt` | 0–30 | P0–P8, P7†, P15 | P9 TVP nueva | — |
| 8 | `delirium` | 0–30 | P0–P8, P7†, P12, P13, P14‡, P15 | P14 en eval | [`eval delirio.md`](eval%20delirio.md) |
| 9 | `gi_bleeding` | 0–30 | P0–P8, P7†, P11†, P15 | — | — |
| 10 | `infection_uncertain_origin` | 0–30 | P0–P8, P7†, P15 | P13 fiebre+foco | — |
| 11 | `bacteremia` | 0–30 | P0–P8, P7†, P13†, P15 | P10 HC plantilla | — |
| 12 | `ami` | 0–30 | P0–P8, P7†, P15 | P9 IAM de novo | — |
| 13 | `mins` | 0–30 | P0–P8, P7†, P15 | P13 troponina | — |
| 14 | `pneumonia` | 0–30 | P0–P8, P7†, P11†, P15 | P14 infiltrado+síntomas | — |
| 15 | `paralytic_ileus` | 0–30 | P0–P8, P7†, P11†, P15 | P14 archivado | [`eval_ileo.md`](eval_ileo.md) |
| 16 | `postoperative_hemorrhage` | 0–3 | P0–P8, P7†, P11†, P15 | P13 Hb+transfusión | — |
| 17 | `pulmonary_embolism` | 0–30 | P0–P8, P7†, P10†, P15 | P9 TEP vs crónico | — |
| 18 | `stroke` | 0–30 | P0–P8, P7†, P15 | P9 AVC agudo | — |
| 19 | `ssi_superficial` | 0–30 | P0–P8, P7†, P11†, P15 | — | — |
| 20 | `ssi_deep` | 0–30 / 365‡ | P0–P8, P7†, P11†, P15 | — | — |
| 21 | `ssi_organ_space` | 0–30 | P0–P8, P7†, P11†, P15 | P13 colección+ATB | — |
| 22 | `urinary_tract_infection` | 0–30 | P0–P8, P7†, P11†, P13†, P15 | recall microbiología | [`eval_itu.md`](eval_itu.md) |

† Desde `rules/complication_guard_policy.json` → `complication_guards.py` + `build_compose_configs.py`.  
‡ P14 delirio: opcional (`--functional-temporal`); íleo funcional archivado.

---

## 6. Playbook: añadir reglas a una complicación

Pasos recomendados (orden conservador: primero recall con léxico, luego precisión):

1. **Definición y ventana** — Entrada en `complication_terminology.json` + `doc_literals`.
2. **Léxico** — `python scripts/run_lexicon_pipeline.py build --slug <slug>`.
3. **Política de guards** — Editar `rules/complication_guard_policy.json`; regenerar composición:
   `python scripts/build_compose_configs.py --slugs <slug>`.
4. **Eval baseline** — `python scripts/run_single_condition_eval.py --slug <slug> --split train`.
5. **Auditoría FN/FP** — Clasificar errores (plantilla en `docs/eval_*.md`).
6. **Elegir patrones** — Según causas:
   - FP en AP → **P8**
   - Abreviatura ambigua → **P10**
   - Solo «posible» → ya cubierto por **P4**
   - Cuadro resuelto en mismo ingreso → **P11**
   - Sinónimo no en léxico → **P7**
   - Definición = N criterios → **P14**
7. **Tests** — `tests/test_complication_guards.py` + casos por slug.
8. **Documentar** — Actualizar esta tabla y, si hay eval, `docs/eval_<slug>.md`.

---

## 7. Políticas transversales (recordatorio)

### Incertidumbre (todos los slugs)

| Modificador | ¿Cuenta? |
|-------------|----------|
| `posible`, `sospecha`, `?` | No |
| `probable` | Sí |
| Negación | No |
| Una mención afirmativa en el ingreso | Positiva al paciente |

### Comandos útiles

```bash
# Evaluar una complicación
python scripts/run_single_condition_eval.py --slug <slug> --split train

# Reconstruir léxico + composición
python scripts/run_lexicon_pipeline.py build compose --slug <slug>

# Delirio con rama funcional
python scripts/run_single_condition_eval.py --slug delirium --split train --functional-temporal

# Desactivar onset (debug)
python scripts/run_single_condition_eval.py --slug <slug> --split train --no_onset_filter
```

---

## 8. Mantenimiento de este documento

- **Actualizar** la tabla de la sección 5 cuando un slug gane un guard, override de
  composición o rama funcional.
- **No incluir** PHI ni extractos de notas (solo referencias a `docs/eval_*.md`
  generados localmente).
- **Versión:** alinear con `schema_version` de `eval_pipeline_policy.json` y
  commits que toquen `rules/` o `*_guards.py`.

---

*Última revisión del catálogo: 2026-07-05. Pipeline: `eval_pipeline_policy.json` schema 1.0.*
