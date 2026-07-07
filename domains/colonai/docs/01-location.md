# Reglas de `location`

Fuente de verdad en código: `location_filters.py` (ColonAI `post_filters/`).

Las reglas se aplican **solo a spans con label `location`**, en el orden indicado.
Antes del filtrado se ejecuta **enriquecimiento** (C-L0, fusión sitio+MAE).

---

## Enriquecimiento (antes de descartar)

### C-L0 — Compuesto con guión

**Acción:** extiende el span, no lo descarta.

- Si el texto contiene `-` o el span toca `palabra-palabra`, se extiende al compuesto completo.
- Ejemplo: `ángulo esplénico` + `-c.transverso` → `ángulo esplénico-c.transverso`
- No acorta spans que ya cubren más (p. ej. rangos MAE).

### C-L0b — Sitio + distancia MAE

**Acción:** fusiona spans adyacentes.

- Ejemplos: `recto a 7 cm del margen anal`, `sigma, a 40 cm de MAE`
- Sitios válidos: recto, sigma, colon descendente/transverso/ascendente, ciego, ampolla rectal…

---

## Reglas de descarte (orden de evaluación)

| Orden | ID | drop_reason | Resumen |
|------:|-----|-------------|---------|
| 1 | C-L1 | `procedural:*` | Plantillas boilerplate de exploración |
| 2 | C-L1b | `procedural:se_verb_valvula_ileocecal` | «Se [verbo] … válvula ileocecal» |
| 3 | C-L2 | `procedure_reach_se_hasta` | «Se explora/visualiza … hasta X» |
| 4 | C-L2b | `preceded_by_sin_lesiones` | Span seguido de «(no\|sin) … lesión(es)» |
| 5 | C-L2b | `sin_lesiones_in_proposition` | Misma cláusula con negación + lesiones |
| 6 | C-L2b′ | `neg_exploration_location` | «(no\|sin) … verbo exploración … location» |
| 7 | C-L2b″ | `exploration_verb_negative_outcome` | Verbo exploración + outcome negativo sin hallazgo |
| 8 | C-L2c | `exploration_sentence_only` | Oración entera de alcance sin parent |
| 9 | C-L2d | `after_biopsy_seriadas_list` | Listado tras biopsias seriadas |
| 10 | C-L2e | `aggregate_multi_lesion_itemized` | Location global en resumen N pólipos itemizado |
| 11 | C-L2e′ | `melanosis_coli_extent` | Melanosis coli en todo el colon/trayecto |
| 12 | C-L2e″ | `cicatriz_polipectomia_visualiza` | Cicatriz de polipectomía visualizada |
| 13 | C-L2f | `fijacion` | Fijación de asas / anatomía de progresión |
| 14 | C-L2g | `vic_ileon_explored_normal` | VIC/íleon explorado normal |
| 15 | — | `diverticulosis_extent` | «pancolónica» como extensión de diverticulosis |
| 16 | — | `diverticulosis_predominio_sigma` | «predominio en sigma» (diverticulosis) |
| 17 | — | `no_permitiendo_ver_visibility` | «no permitiendo ver …» (oclusión de luz) |
| 18 | — | `anastomosis_situada` | «anastomosis … situada en [segmento]» |
| 19 | — | `biopsias_rectales_procedure` | «rectales» como adjunto de biopsias |
| 20 | — | `colon_derecho_ileon_normal` | Boilerplate íleon distal + colon derecho normal |
| 21 | C-L3 | `motivo_section` | Sección Motivo de la exploración |
| 22 | C-L4 | `no_parent_label_anchor_within_N_words` | Regex-only sin parent en ±N palabras |

---

## C-L1 — Plantillas procedurales

| ID plantilla | Frase detectada | Notas |
|--------------|-----------------|-------|
| `ampolla_retroversion` | *se explora la ampolla rectal por retroversión* | **Excepto** hallazgo tras retroversión (angiodisplasia, pólipo; hemorroides rescata) |
| `se_verb_valvula_ileocecal` | *se [verbo] … válvula ileocecal* | Supera, intuba, visualiza orificio… |
| `visualiza_ileon_distal` | *se visualiza el íleon distal* | |
| `ileon_terminal_normal` | *íleon terminal normal / sin lesiones* | |
| `explora_recto_sin_retroversion` | *se explora el recto sin retroversión* | **Excepto** hemorroides identificadas |
| `explora_colon_derecho` | *se explora el colon derecho* | |
| `explora_colon_izquierdo` | *se explora el colon izquierdo* | |

---

## Ejemplos clínicos

### Falsos positivos típicos (sí se filtran)

- *«Se explora la ampolla rectal por retroversión»* → `ampolla rectal` no es location de lesión
- *«Se explora hasta ciego»* → alcance (`procedure_extension`), no hallazgo
- *«Motivo de la exploración: … sigma …»* → anatomía en indicación

### Casos que NO se filtran

- *«Se explora la mucosa, identificando pólipos en sigma»* (parent en la oración)
- *«En ciego se reseca pólipo sésil»* (hallazgo, no alcance puro)
- *«desde 14 cm hasta 9 cm de margen anal»* (rango lesional)

---

## Comportamiento por fuente del span

| Fuente en `meta.sources` | Reglas C-L1–C-L3 | Regla C-L4 (ancla) |
|--------------------------|------------------|---------------------|
| Solo `regex` | Sí | Sí |
| `bert` y/o `span` | Sí | **No** |

---

## Impacto referencia

Desglose de motivos de descarte (corrida histórica 328 docs):

| Motivo | Count aprox. |
|--------|-------------:|
| `procedural:ampolla_retroversion` | 130 |
| `procedural:se_verb_valvula_ileocecal` | 97 |
| `motivo_section` | 48 |
| `exploration_sentence_only` | 28 |
| `procedure_reach_se_hasta` | 28 |
| `procedural:explora_recto_sin_retroversion` | 20 |
| `procedural:visualiza_ileon_distal` | 20 |
| `preceded_by_sin_lesiones` | 17 |
| `sin_lesiones_in_proposition` | 12 |
| `no_parent_label_anchor_within_25_words` | 11 |
| `neg_exploration_location` | 5 |
| `after_biopsy_seriadas_list` | 3 |
| Otros procedurales | 7 |

**Total spans `location` descartados:** ~425.

---

## Trabajo pendiente (ColonAI)

- [ ] Plantilla negación `no se visualiza` (FP residuales)
- [ ] Plantilla `ampolla sin retroversión` post-anastomosis
- [ ] Redirigir VIC/íleon exploratorio a `procedure_extension` (cambio de esquema)
