# S6 — Fuentes de la Fase 3 (ensayos, línea del tiempo, neuromitos)

Spike pedido por Aday el 2026-11-30, aunque adelanta la Fase 3. Solo investigación: nada en `src/`, nada en `pipeline.yml` y ningún LLM. La decisión que sale de aquí está en borrador en [ADR D11](../../docs/adr/0011-fuentes-fase-3.md).

```sh
S6_CACHE=<scratchpad>/s6 uv run python spikes/s6/probe.py [ctgov reec ctis ctgov_list reec_detail ctis_status ctgov_strict timeline neuromyths]
S6_CACHE=<scratchpad>/s6 uv run python spikes/s6/make_fixtures.py   # fixtures desde la caché, sin red
```

**Peticiones reales: 57 en total**, en serie, con el User-Agent genérico de S1 (`synaptica-bot/<versión> (+repo)`, sin correo) y cacheadas en el scratchpad. Al repetir el sondeo no sale ninguna. Reparto: ClinicalTrials.gov 16, REec 5, CTIS 6, PubMed `esearch` 16, Europe PMC 10, OpenAlex 1 y Wikipedia 3. Todas se hicieron el 2026-11-30 y las cifras son de ese día.

## 1. Ensayos clínicos abiertos en España

### Las tres fuentes

| | ClinicalTrials.gov API v2 | REec (AEMPS) | CTIS (UE) |
|---|---|---|---|
| API | Oficial, REST/JSON (`/api/v2/studies`) | Oficial, REST/JSON o XML (`reec-services/busquedaestudios`, `json/detalle/{EU CT}`), documentada por la AEMPS | **Sin API documentada.** El portal usa por dentro `POST /ctis-public-api/search` y la EMA solo ofrece CSV y RSS desde la web |
| Clave o tarjeta | No | No (la página de servicios no la pide) | No |
| Límites | **No se publica ninguno**: ni la página de la API ni la guía de migración lo mencionan (leídas en el navegador el 2026-11-30), y las respuestas no traen cabeceras de límite. Las guías de terceros que hablan de «50 por minuto» no tienen fuente oficial. Hay que ir en serie, con pausa | No se publican (el manual en PDF no se pudo leer). Fuimos a 1 petición por segundo | No se publican |
| Licencia y condiciones | [Condiciones](https://clinicaltrials.gov/about-site/terms-conditions) (actualizadas el 2023-01-31, leídas en el navegador el 2026-11-30). Al publicar o distribuir los datos hay que: (1) citar ClinicalTrials.gov como fuente; (2) mantenerlos al día; (3) mostrar con claridad la fecha en que ClinicalTrials.gov los procesó; (4) **declarar cualquier modificación**, con su descripción completa. Además: no presentarlos como algo distinto de una base de datos del Gobierno de EE. UU. y no usar sus correos para promoción. Tienen copyright internacional fuera de EE. UU. y algunos registros pueden tener derechos de terceros. No hay restricción comercial | [Aviso legal de la AEMPS](https://www.aemps.gob.es/aviso-legal/): «Se autoriza la reproducción total o parcial de los contenidos de la web, siempre que se cite expresamente su origen», y hay que mencionar la fecha de la última actualización. Habla de la web; no está claro que cubra el servicio de datos | [Aviso legal de la EMA](https://www.ema.europa.eu/en/about-us/legal-notice): se puede reproducir, también con fines comerciales, citando a la EMA. Excluye el contenido de terceros (los documentos de los promotores). No dice que cubra euclinicaltrials.eu |
| Texto en español | No | **Sí**: título, título científico, indicación, criterios y objetivos en español y en inglés | Solo en el idioma en que se presentó; casi siempre inglés |
| Enfermedad | `ConditionMeshTerm` y sus ancestros (MeSH) | Solo texto libre (`indicacion_es`/`_en`). No hay MeSH | `conditions` (texto) y `therapeuticAreas` (MeSH de nivel alto, p. ej. C10) |
| Fase | `phases` | `proposito.faseUno…faseCuatro` (0/1) | `trialPhase` (texto) |
| Centros en España | `locations` con país, ciudad, centro y **estado por centro** | `centros` con nombre, localidad, provincia y CCAA (y el investigador principal, que no se usaría) | Solo `trialCountries` («Spain:2»), sin centros |
| Fechas | Inicio, última actualización | Autorización de la AEMPS, inicio real, fin en España y global | Decisión por país, última actualización |
| Enlace | `https://clinicaltrials.gov/study/{NCT}` | **No hay enlace directo.** La web pública abre cada ficha con JavaScript (`loadDetailEstudio(<id interno>)`), sin dirección propia: `reec/estudio/{EU CT}` lleva a una página genérica y `detail.html?id=<id>` da 404 | **No confirmado**: `search-for-clinical-trials/?EUCT=<n.º UE>` abre el buscador vacío |
| Qué cubre | Todo tipo: fármacos, dispositivos, conducta, observacionales | Ensayos con medicamentos autorizados en España (y algunos observacionales) | Ensayos con medicamentos en la UE desde 2023 (Reglamento 536/2014) |

### Cuántos ensayos salen hoy

| Enfermedad | CT.gov, condición difusa + España + global «recruiting» | CT.gov, centro español «recruiting» | **CT.gov, filtro estricto** | REec, «reclutando» (texto libre) | De los del REec, cuántos están en CT.gov con su número UE |
|---|---|---|---|---|---|
| Alzhéimer | 37 | 49 | **27** | 30 | 14 |
| Párkinson | 35 | 49 | **29** | 9 | 1 |
| Esclerosis múltiple | 21 | 34 | **15** | 10 (3 no son EM) | 4 |
| Epilepsia | 14 | 18 | **6** | 7 | 1 |

*Filtro estricto:* `AREA[ConditionMeshTerm]"<MeSH>" AND AREA[OverallStatus]RECRUITING AND SEARCH[Location](AREA[LocationCountry]Spain AND AREA[LocationStatus]RECRUITING)`. Exige el MeSH exacto de la enfermedad, que el ensayo siga reclutando y que el centro que recluta esté en España.

Lo que enseñan las cifras:

- **La búsqueda por condición de CT.gov es difusa.** «Parkinson Disease» devolvió 6 ensayos de cáncer de pulmón y «Multiple Sclerosis» trajo ELA. Hay que filtrar por `ConditionMeshTerm`, y para Neuro Diseases eso encaja con los MeSH que ya usa el proyecto.
- **El estado del centro no basta.** De los 49 de alzhéimer con un centro español «recruiting», 12 tienen el estado global `UNKNOWN`: son registros que nadie actualiza desde hace tiempo. El filtro estricto los quita.
- **El REec y CT.gov se solapan poco.** De los 56 ensayos del REec, solo 20 aparecen en la lista de CT.gov con su número UE. Puede haber más en CT.gov sin ese número, pero, por ejemplo, 8 de los 9 de párkinson del REec no tienen número UE en CT.gov. Para ensayos con medicamentos en España, el REec es la fuente completa.
- **El REec necesita depurar.** Su búsqueda `multiple` busca en todos los campos. Para EM salieron ELA, un infarto agudo de miocardio y «Enfermedades del sistema nervioso». Habría que filtrar por la indicación con una tabla de términos por enfermedad que revise Sofía, igual que la tabla pareja → MeSH del Atlas.
- **CTIS no aporta nada que el REec no tenga para España.** Usa los mismos números UE, en inglés y sin centros, con códigos de estado sin documentar. Lo que el REec llama «reclutando» se reparte entre los códigos 3 y 4 del CTIS (párkinson: 2025-524064-37-00 en el 3 y 2025-522683-32-00 en el 4).

### Fixtures (`fixtures/`)

Son pequeñas (de 0,1 a 13 KB) y se generan desde la caché con `make_fixtures.py`. **No llevan datos personales:** el contacto del promotor y el investigador principal de cada centro del REec quedan como `[REDACTED in fixture: personal data]`. Los centros sí se conservan, porque son instituciones.

| Archivo | Qué es |
|---|---|
| `ctgov_count_parkinson_strict.json` | Respuesta con `countTotal` del filtro estricto |
| `ctgov_studies_parkinson_es.json` | Dos estudios, uno con número UE en `secondaryIdInfos`, solo con sus centros españoles |
| `reec_search_parkinson_recruiting.json` | Tres resultados de `busquedaestudios?estado=2` |
| `reec_detail_2023-503713-29-00.json` | Un detalle completo, con dos centros |
| `ctis_search_parkinson_es.json` | Un resultado de la búsqueda interna del CTIS (por si algún día se usa; la recomendación es no usarlo) |
| `esearch_count_parkinson_2025.json` | Un recuento de PubMed para la línea del tiempo |

## 2. Línea del tiempo de estudios por enfermedad

Medido sobre la copia de la rama `data` del 2026-11-30, reconstruida con `syn build --as-of 2026-11-29`.

- **El almacén no tiene historia.** `int_pubmed__records` tiene 11 688 estudios, todos entrados entre el 2026-11-13 y el 2026-11-30. El almacén se reconstruye a partir de lo ingerido (D1) y la ingesta es incremental (`--days 3`), así que una línea del tiempo de años no puede salir de ahí.
- **Lo reciente sí está**, pero con un retraso de MeSH. En 2,5 semanas hay, con el MeSH exacto (sin descendientes), 279 estudios de alzhéimer, 163 de párkinson, 66 de EM y 71 de epilepsia. **El 46 % de los registros no tiene MeSH todavía** (`Publisher` 2999, `PubMed-not-MEDLINE` 3153, `In-Process` 109, frente a 5426 MEDLINE). Si se busca la enfermedad en el título o en las palabras clave de los que no tienen MeSH, salen 323, 173, 60 y 124 más. Un filtro solo por MeSH perdería alrededor de la mitad de lo reciente.
- **La historia cuesta poco con `esearch`** (solo recuento, sin descargar registros). Con `"<MeSH>"[MeSH Major Topic] AND <año>[pdat]`:

  | | 1995 | 2005 | 2015 | 2025 |
  |---|---|---|---|---|
  | Alzhéimer | 1320 | 2416 | 4348 | 7732 |
  | Párkinson | 717 | 1427 | 3279 | 4554 |
  | EM | 586 | 1351 | 2777 | 2894 |
  | Epilepsia | 1432 | 2376 | 3585 | 4259 |

  Una serie de 1990 a hoy cuesta 37 peticiones por enfermedad. Con 3 por segundo sin clave, se hace en segundos, y basta una vez por semana. El último año sale bajo por el mismo retraso de MeSH, y hay que marcarlo así.
- **Los hitos no salen solos.** La búsqueda libre de OpenAlex ordenada por citas devuelve, para «alzheimer disease», los criterios NINCDS-ADRDA de 1984 (bien), pero también «Global burden of 369 diseases» y «Cancer statistics, 2019». Los hitos tendría que elegirlos Sofía, como los Clásicos, con candidatos de OpenAlex filtrados por PubMed/MeSH.

## 3. Neuromitos (Neuro Learn): semillas con licencia

Solo se han localizado; no se ha redactado nada.

| Fuente | Licencia | Para qué serviría |
|---|---|---|
| Wikipedia ES, [«Neuromito»](https://es.wikipedia.org/wiki/Neuromito) (rev. 170822928) | CC BY-SA 4.0 | Tiene una sección «Lista de neuromitos» y una sección por mito: hemisferio dominante, cerebro masculino y femenino, estilos de aprendizaje, el 10 %, primer y segundo idioma, cerebro cableado… Es la mejor semilla en español |
| Wikipedia EN, «Neuromyth» (redirige a *Educational neuroscience*, sección «Neuromyths», rev. 1387279378) | CC BY-SA 4.0 | La versión en inglés |
| Wikipedia EN, *List of common misconceptions about science, technology, and mathematics*, sección «Brain» (rev. 1388541225) | CC BY-SA 4.0 | Ideas erróneas sobre el cerebro fuera del ámbito educativo |
| Dekker et al. 2012, *Front Psychol*, PMC3475349 | CC BY | La encuesta de referencia: 32 afirmaciones, 15 de ellas neuromitos |
| Macdonald et al. 2017, *Front Psychol*, PMC5554523 | CC BY | Réplica, con quién cree cada mito |
| Torrijos-Muelas et al., *Front Psychol* 2020 (publicado el 2021-01-12), PMC7835631 | CC BY | Revisión sistemática de los neuromitos en la educación |
| Schmied y Jamaludin, *IBRO Neurosci Rep* 2023, PMC10776319 | CC BY-NC-ND | **No sirve para adaptar** (ND), solo para citarla |

No se han mirado la licencia de *Understanding the Brain* de la OCDE (el origen del término) ni la de otros libros. Las tres de Wikipedia encajan con la regla de los textos fijos (borrador desde Wikipedia que Sofía corrige) y con la licencia CC BY-SA de los textos propios.
