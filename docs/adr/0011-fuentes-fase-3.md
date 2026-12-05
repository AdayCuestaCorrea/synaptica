# D11 — Fuentes de la Fase 3: ensayos en España, línea del tiempo y neuromitos

- **Estado:** aceptada (2026-11-30, para la Fase 3; spike S6). Aday eligió las opciones recomendadas: **C** para los ensayos y **B** para la línea del tiempo (SCOPE v259). Actualizada el 2026-12-02 (v263): nada de esto añade trabajo a la cola de Sofía (ver al final).
- **Relacionadas:** [D1](0001-almacen.md) (almacén reconstruido cada día) · [D5](0005-revision.md) (cola de Sofía) · [SCOPE §4, §5 y §7](../../SCOPE.md#7-fases-y-entregables) · [S6](../../spikes/s6/README.md)

## Contexto

Neuro Diseases (Fase 3) promete en cada ficha una **línea del tiempo de estudios** y los **ensayos clínicos abiertos en España**. Neuro Learn promete un apartado de **neuromitos**. §5 solo nombra ClinicalTrials.gov para los ensayos. S6 midió el 2026-11-30, con 57 peticiones reales, tres registros de ensayos con cuatro enfermedades de ejemplo, el almacén actual y las fuentes de neuromitos. Las cifras están en el [README de S6](../../spikes/s6/README.md).

Restricciones: 0 €, sin clave ni tarjeta, los tests sin red, todo en español y en inglés, y **ninguna ficha de Neuro Diseases sin la aprobación de Sofía registrada**. La web nunca recomienda tratamientos y no tiene fichas de medicamentos (§1, §3).

Lo que pesa en la decisión:

1. **ClinicalTrials.gov** cubre todo tipo de ensayos (fármacos, dispositivos, conducta), tiene MeSH y el estado de cada centro, pero solo en inglés. Con el filtro estricto (MeSH exacto, estado global y centro español reclutando) da 27, 29, 15 y 6 ensayos. Sin ese filtro mete ruido: cáncer de pulmón en «Parkinson» y registros abandonados (`UNKNOWN`).
2. **REec** (AEMPS) es el registro oficial español: tiene título e indicación en español y en inglés, y los centros con su provincia. Pero solo cubre medicamentos, no tiene MeSH y su búsqueda libre mete ruido (ELA e infarto en «esclerosis múltiple»). **Se solapa poco con CT.gov:** de sus 56 ensayos, solo 20 están en CT.gov con su número UE.
3. **CTIS** no tiene API documentada, y para España repite lo que tiene el REec, en inglés y sin centros.
4. El **almacén** solo tiene estudios desde el 2026-11-13 y al 46 % le falta todavía el MeSH. Una línea del tiempo de años no sale de él.

## Opciones: ensayos clínicos

| | A. Solo ClinicalTrials.gov | B. Solo REec | **C. REec + ClinicalTrials.gov, unidos por número UE** |
|---|---|---|---|
| Qué se ve | Todo tipo de ensayos, con el título en inglés | Solo los de medicamentos, en los dos idiomas | Todos; los del REec, con su texto en español |
| Filtro de enfermedad | MeSH, sin revisión | Tabla de términos por enfermedad, revisada por Sofía | MeSH en CT.gov y la tabla en el REec |
| Lo que se pierde | 36 de los 56 ensayos del REec no tienen número UE en CT.gov (8 de 9 en párkinson) | Dispositivos, cirugía, ejercicio, observacionales de CT.gov | Nada de lo medido |
| Idioma | El título en español habría que generarlo (`syn titles`, con LLM) | Original de la AEMPS | Los de CT.gov, como en A |
| Coste | 1 fuente, 1 consulta por enfermedad | 1 fuente, más la tabla de términos | 2 fuentes y la unión; más tests |
| Condiciones | Citar la fuente, mostrar la fecha de proceso, tener los datos al día y **declarar cada modificación** (un título traducido lo es) | Citar el origen y la fecha de la última actualización | Las dos |

**Recomendación: C.** Es la única que no pierde un tercio de los ensayos con medicamentos en España (B) ni todos los que no son de medicamentos (A), y la que pone en español lo que la AEMPS ya tiene traducido. La unión por número UE es determinista y se prueba con fixtures. Si al principio pesa demasiado, se puede empezar por la mitad de C que sea más barata, CT.gov con el filtro estricto, y añadir el REec después.

**CTIS queda fuera** en las tres opciones: no tiene API pública y para España no aporta nada.

## Opciones: línea del tiempo de estudios

| | A. Solo el almacén | **B. Almacén + recuentos de PubMed + hitos de Sofía** | C. Carga histórica de PubMed (D6) |
|---|---|---|---|
| Qué se ve | Estudios desde 2026-11-13; crece cada día | Barras por año desde 1990 (`esearch`, solo recuento) + estudios recientes del almacén + hitos elegidos por Sofía | Todo, con cada estudio |
| Coste | 0 | 37 peticiones por enfermedad y semana | Volumen grande; reabre D6 |
| Limitación | Sin historia; la mitad de lo reciente sin MeSH (hay que mirar también título y palabras clave) | El último año sale bajo (retraso del MeSH), y hay que marcarlo así | Contra D1 (reconstrucción diaria) y para algo que nadie ha pedido |

**Recomendación: B.** Da la historia con muy pocas peticiones, sin guardar registros nuevos, y deja los hitos en manos de Sofía, igual que los Clásicos, con candidatos de OpenAlex filtrados por MeSH. La búsqueda libre de OpenAlex mete ruido («Cancer statistics, 2019»).

## Neuromitos

No hace falta decidir nada ahora. Hay una semilla abierta: Wikipedia ES «Neuromito» (CC BY-SA 4.0, una sección por mito) y su equivalente en inglés, más tres artículos CC BY (Dekker 2012, Macdonald 2017, Torrijos-Muelas 2021) para contrastar. Encaja con la regla de los textos fijos (borrador desde Wikipedia que Sofía corrige). El artículo de IBRO de 2023 es CC BY-NC-ND y solo se puede citar.

## Consecuencias

- Nuevas fuentes en §5 y en `docs/fuentes.md`: REec y PubMed `esearch` por año. Cada una con su cita y su fecha en la web.
- Nueva tabla por enfermedad (MeSH de CT.gov y términos de indicación del REec). ~~Revisada por Sofía en su cola~~: desde la v263, términos sacados de DeCS y validados contra los ensayos que están en los dos registros (ver al final).
- Ningún dato personal: del REec nunca se guardan el contacto del promotor ni el investigador de cada centro. Se muestran el hospital y la ciudad.
- Cada lista de ensayos lleva un aviso: es informativa, no una recomendación, y la decisión de participar se habla con el médico. Los ensayos solo se muestran en fichas que Sofía haya aprobado.
- Las condiciones de CT.gov obligan a declarar las modificaciones. Si su título se muestra traducido (con `syn titles`), la ficha tiene que decir que es una traducción propia y enlazar al original.
- El REec no tiene enlace directo a cada ficha (se abre con JavaScript). Cada ensayo del REec enlaza a CT.gov si está allí con su número UE. Si no, enlaza al buscador del REec y muestra el número UE para buscarlo. Es peor para el lector y es otro motivo para preferir C a B.

## Pruebas

Las fixtures están en `spikes/s6/fixtures/`, sin datos personales. Al implementar, se copian a `tests/fixtures/` y cubren: el recuento con `countTotal`, la unión por número UE (un estudio de CT.gov con `secondaryIdInfos` y uno sin), el detalle del REec con fases y centros, y el recuento de `esearch`.

## Actualización 2026-12-02 (v263): sin trabajo nuevo para Sofía

Aday preguntó si la tabla del REec y los hitos tenían que pasar por Sofía. Eligió la **opción A**: ninguno de los dos entra en su cola. En la Fase 3 su trabajo se queda en lo imprescindible, que es **aprobar cada ficha** de Neuro Diseases. Esa regla no cambia, y los ensayos siguen saliendo solo en fichas aprobadas.

**Por qué.** Elegir hitos es criterio editorial, no corregir un error. Para la tabla del REec hay una forma de comprobar los términos sin ella. Además, su cola tiene 196 tarjetas (v260) y lo que puede comprobarse con datos no debe hacerla crecer.

- **Hitos → «los más citados».** Cada ficha muestra los estudios más citados de la enfermedad según OpenAlex, filtrados por su MeSH (como los candidatos de los Clásicos) y rotulados exactamente así, nunca como «hitos». Se pierde su mirada experta: lo más citado no siempre es lo más importante.
- **Términos del REec → DeCS, con medición previa.** Los términos de indicación en español salen de DeCS, la traducción del MeSH al español que mantiene BIREME. Al arrancar la Fase 3, antes de usarlos, se miden contra los ensayos que están en el REec y en ClinicalTrials.gov con su número UE (20 en S6). En ellos el MeSH de CT.gov da la enfermedad correcta, así que no hace falta su respuesta. Si los términos fallan en esos ensayos, la decisión vuelve a Aday con las cifras: sus opciones eran que Sofía revise la tabla una vez por enfermedad (B) o volver a lo cerrado en la v259 (C).
- **Por comprobar al arrancar:** el acceso a DeCS y su licencia, que se anotan en `docs/fuentes.md` antes de usarlo.

## Actualización 2026-12-05 (v267): la parte de datos, hecha y medida

Aday pidió adelantar de la Fase 3 lo que no necesita a Sofía. `src/synaptica/diseases/` y `syn diseases mesh | trials | timeline` lo hacen con las 4 enfermedades de ejemplo de S6, sin publicar nada ni tocar `pipeline.yml`. La medida está en [`fase-3-datos.md`](../fases/fase-3-datos.md). Lo que cambia respecto a lo de arriba:

- **DeCS no hace falta.** Sus datos exigen firmar un acuerdo de licencia con BIREME/OPS. La regla del REec decide con la **indicación en inglés** y los términos de entrada de MeSH, que son de dominio público, más unos pocos `extra_terms` medidos. Contra el MeSH que ClinicalTrials.gov da a los 20 ensayos del REec que tiene con número UE, los únicos desacuerdos (3) son errores de ese MeSH. Al leer a mano los 57 ensayos, ninguno guardado es de otra enfermedad.
- **«Los más citados» no salen de un filtro MeSH de OpenAlex, que no existe.** Salen del *concept* de OpenAlex de la enfermedad, buscado por su ítem de Wikidata, filtrado después en PubMed por la enfermedad como tema principal de MeSH. Quita el ruido que vio S6.
- Con la lista de Sofía, cada enfermedad nueva es una fila de `diseases.toml`. Lo que la regla guarde se vuelve a leer a mano antes de publicarlo.

