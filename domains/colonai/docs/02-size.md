# Reglas de `size`

Fuente de verdad: `size_filters.py`.

Las reglas se evalúan **en orden**; la primera que coincide descarta el span.

---

## Reglas activas

| ID | drop_reason | Descripción | Ejemplo de FP |
|----|-------------|-------------|---------------|
| C-S01 | `reach_exploration_distance` | Distancia tras verbo de alcance exploratorio | «visualiza íleon en 7 cm» |
| C-S02 | `ileal_reservorio_reach_cm` | cm en asa ileal/reservorio sin ancla lesional | Alcance ileal sin pólipo/lesión |
| C-S03 | `extension_exploration_large_cm` | cm ≥10 en «Extensión exploración» sin lesión | Alcance exploratorio grande |
| C-S04 | `qualitative_without_lesion` | «gran tamaño», «diminuto», «pequeño» sin ancla | Cualitativo suelto |
| C-S05 | `esophagus_cardias_cm` | cm en cardias/esófago (distancia incisivos) | Fuera del colon |
| C-S06 | `balloon_dilation_size` | Tamaño en dilatación con balón CRE | Procedimiento, no lesión |
| C-S07 | `tattoo_mark_distance` | cm tras tatuaje de marcaje | Distancia de tatuaje |
| C-S08 | `stenosis_lumen_diameter` | «luz aproximada de unos N mm» | Apertura estenótica |
| C-S09 | `surgical_resection_extent` | cm en segmentectomía/resección quirúrgica | Antecedente quirúrgico |
| C-S10 | `history_antecedent_size` | «de N mm» en motivo/antecedentes | Historia, no hallazgo actual |
| C-S11 | `ileon_exploration_last_cm` | «últimos N cm del íleon» | Alcance exploratorio |
| C-S12 | `valvula_reach_cm` | cm tras intubación válvula sin lesión | Alcance VIC |
| C-S13 | `rectal_extent_from_mae_cm` | Extensión rectal desde MAE | `lesion_extension`, no `size` |
| C-S14 | `imaging_extent_size` | EnteroRM/TAC, grosor mural | Imagen, no endoscopia |
| C-S15 | `valve_stenosis_aperture_mm` | Rango mm en estenosis valvular | Apertura valvular |

### Regla definida pero no en lista activa por defecto

| ID | drop_reason | Notas |
|----|-------------|-------|
| C-S16 | `mae_or_procedural_distance` | Distancia a MAE/margen anal procedimental; disponible en código |

---

## Ancla lesional (contexto compartido)

Varias reglas usan `LESION_ANCHOR_RE`: si en la ventana local aparece
pólipo, lesión, LST, neoplasia, angiodisplasia, úlcera, tumor, masa, divertículo,
hemorroide, variz… **no se descarta** por reglas que dependen de «sin lesión cercana».

---

## Interacción con `lesion_extension`

- `size` con contexto de extensión longitudinal + parent extenso puede **promoverse** a
  `lesion_extension` (ver [04-enriquecimiento.md](04-enriquecimiento.md)) **antes** del colapso final.
- `lesion_extension` que solapa `size` se descarta (prioridad `size`).

---

## Parámetros

| Parámetro | Valor default |
|-----------|---------------|
| `DEFAULT_LOOKBACK` | 120 caracteres |
| `DEFAULT_CONTEXT` | 100 caracteres |
