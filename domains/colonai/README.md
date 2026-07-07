# ColonAI — post-filtros NER en informes de colonoscopia

Catálogo de reglas de **post-procesado contextual** para el pipeline híbrido ColonAI
(regex + BERT + span-classifier) sobre informes de colonoscopia en español.

**Origen:** [AaronMontM/ColonAI](https://github.com/AaronMontM/ColonAI) — rama `final`, carpeta `post_filters/`.

**No confundir con** el dominio `asma-regex` (complicaciones postoperatorias) en la raíz de este repositorio.

## Qué problema resuelven

El motor predice spans NER sueltos. Muchos falsos positivos son **anatomía procedimental**
(alcance exploratorio, retroversión, motivo de la exploración) o **contexto negado/histórico**,
no hallazgos indexables según el esquema Label Studio de ColoNERAI.

## Entidades del pipeline (11)

`boston`, `procedure_extension`, `neoplasia`, `polyp`, `optic_diagnosis`, `count`,
`size`, `lumen_ocupation`, `lesion_extension`, `location`, `classification`

## Orden de aplicación

Ver [`docs/00-pipeline.md`](docs/00-pipeline.md).

## Documentación

| Documento | Contenido |
|-----------|-----------|
| [`docs/catalogo-reglas.md`](docs/catalogo-reglas.md) | Índice maestro y tabla resumen |
| [`../../docs/patrones-transversales.md`](../../docs/patrones-transversales.md) | Familias T-* compartidas con asma-regex |
| [`docs/01-location.md`](docs/01-location.md) | Reglas de `location` (mayor volumen) |
| [`docs/02-size.md`](docs/02-size.md) | Reglas de `size` |
| [`docs/03-entidades.md`](docs/03-entidades.md) | `polyp`, `count`, `neoplasia`, `lumen_ocupation`, `boston` |
| [`docs/04-enriquecimiento.md`](docs/04-enriquecimiento.md) | Enriquecimiento, routing size↔extension, colapso de `count` |
| [`policies/parent_labels.json`](policies/parent_labels.json) | Parent labels para anclas de `location` |

## Implementación en código (proyecto origen)

| Módulo | Rol |
|--------|-----|
| `location_filters.py` | Fuente de verdad de reglas `location` |
| `size_filters.py` | Reglas `size` |
| `entity_post_filters.py` | Reglas por entidad + orquestación |
| `feature_parent_routing.py` | Promoción `size` → `lesion_extension`, drops parent-aware |
| `count_doc_total.py` | Colapso document-level de `count` |
| `parent_labels.py` | Parent labels del esquema |
| `apply_post_filters.py` | Aplicar sobre predicciones JSON ya generadas |

## Uso típico

```powershell
# En el repo ColonAI, tras inferencia del motor:
python post_filters/apply_post_filters.py --predictions-dir results/hybrid_v4_raw --eval-holdout
python eval/run_gold_evaluations.py
```

## Comportamiento sobre predicciones fusionadas

| Tipo de span `location` | Reglas contextuales (procedural, hasta, motivo…) | Ancla parent (solo regex) |
|-------------------------|--------------------------------------------------|---------------------------|
| Solo `regex` | Sí | Sí |
| `bert` y/o `span` | Sí | No |

Las reglas de `location` 1–3 son contextuales (leen el texto). La ancla parent solo penaliza spans que vienen únicamente del regex.
