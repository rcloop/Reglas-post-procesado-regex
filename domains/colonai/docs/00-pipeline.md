# Pipeline de post-filtros ColonAI

Orden de ejecución en `entity_post_filters.filter_merged_postprocessed()`:

```mermaid
flowchart TD
    A[Predicciones fusionadas hybrid_v4] --> B[Location: enriquecer + filtrar]
    B --> C[Size: filtrar]
    C --> D[Feature routing: promover/descartar extension]
    D --> E[Boston: filtrar cualitativo si BBPS numérico]
    E --> F[Entidades: polyp count neoplasia lumen...]
    F --> G[Relabel polyp lesión → neoplasia]
    G --> H[Suplementar neoplasia por contexto lesión]
    H --> I[Colapsar count a total por documento]
    I --> J[Predicciones post-procesadas]
```

## Fases

| # | Fase | Módulo | Efecto |
|---|------|--------|--------|
| 1 | **Location enrich** | `location_filters.py` | Extiende compuestos con guión; fusiona sitio + distancia MAE |
| 2 | **Location filter** | `location_filters.py` | Descarta FP procedimentales / sin ancla |
| 3 | **Size filter** | `size_filters.py` | Descarta medidas que no son tamaño de lesión |
| 4 | **Extent routing** | `feature_parent_routing.py` | Promueve `size`→`lesion_extension`; descarta extensiones huérfanas |
| 5 | **Boston** | `patterns_v6.filter_boston_spans` | Quita Boston cualitativo si hay puntuación numérica |
| 6 | **Entity filters** | `entity_post_filters.py` | Reglas por label (polyp, count, neoplasia…) |
| 7 | **Neo relabel** | `entity_post_filters.py` | `polyp` «lesión» cerca de términos neoplásicos → `neoplasia` |
| 8 | **Neo supplement** | `entity_post_filters.py` | Añade `neoplasia` si «lesión» en texto + contexto neo sin span |
| 9 | **Count collapse** | `count_doc_total.py` | Un solo total por documento (máximo de spans parseables) |

## Entrada / salida

- **Entrada:** JSON Label Studio con `predictions[0].result` (salida de `hybrid_v4/run.py`).
- **Salida:** Mismo formato, `model_version: hybrid_v4_postfiltered`.
- **Auditoría:** `post_filter_audit.json` con `drop_reason` por span eliminado.

## Flags relevantes (`apply_post_filters.py`)

| Flag | Default | Descripción |
|------|---------|-------------|
| `--keep-motivo` | off | No aplicar regla Motivo de la exploración |
| `--predicted-parent` | off | Ancla por parent **predicho** ±150 chars (baja recall; no recomendado) |
| `--anchor-words` | 25 | Ventana de palabras para ancla parent en regex-only |
| `--with-eval` | off | Métricas inline (por defecto: `eval/run_gold_evaluations.py`) |

## Regla NO activada (referencia)

| Regla | Motivo |
|-------|--------|
| Contexto no-pólipo (±45 chars: divertículos, angiodisplasia…) | Eliminaría ~20 gold válidos; incompatible con esquema completo |
