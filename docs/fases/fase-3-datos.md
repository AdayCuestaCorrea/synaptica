# Fase 3 — la parte de datos de Neuro Diseases (adelantada, sin Sofía)

> **Medido el 2026-12-05 (SCOPE v267–v269).** Aday pidió adelantar de la Fase 3 todo lo que no necesita a Sofía. Esto es la parte de datos de las fichas de Neuro Diseases según el [ADR D11](../adr/0011-fuentes-fase-3.md): los ensayos abiertos en España y la línea del tiempo de estudios. **No se publica nada:** una ficha solo existe con su aprobación registrada, y qué enfermedades llevan ficha es su lista. Mientras tanto, la tabla (`src/synaptica/diseases/diseases.toml`) tiene las cuatro enfermedades de ejemplo del spike S6. `pipeline.yml` no se toca: los comandos se lanzan a mano hasta que se cierre la Fase 1.

```sh
uv run syn diseases mesh                 # términos MeSH de cada enfermedad → src/synaptica/diseases/mesh.json
uv run syn diseases trials [--only ID]   # ensayos → data/raw/diseases/trials/<id>.json
uv run syn diseases timeline [--only ID] # recuentos por año y los más citados → data/raw/diseases/timeline/<id>.json
```

Todas las peticiones de esta medida salieron con el User-Agent genérico de los spikes, sin correo. Fueron unas 370, en serie: unas 150 a PubMed, unas 100 al REec (la medida se repitió tres veces), unas 70 a ClinicalTrials.gov, unas 40 a MeSH y unas 10 a OpenAlex.

## 1. Ensayos: la regla del REec

La búsqueda libre del REec (`multiple`) mete otras enfermedades: S6 encontró ELA y un infarto en esclerosis múltiple. Un ensayo del REec se queda solo si su **indicación en inglés** nombra la enfermedad con un término de entrada de MeSH, de su descriptor o de los que cuelgan de él. Se comparan palabras enteras, sin mayúsculas y sin apóstrofos.

**Por qué en inglés y no DeCS.** La v263 preveía sacar los términos en español de DeCS. Sus datos son gratis, pero exigen firmar un acuerdo de licencia con BIREME/OPS ([condiciones](https://decs.bvsalud.org/en/for-developers/)), y eso lo tendría que firmar Aday. El REec da la indicación también en inglés, así que con MeSH, que es de dominio público, basta. DeCS no hace falta mientras esta medida se sostenga.

**La medida.** La verdad sale de ClinicalTrials.gov: el MeSH que da a los ensayos del REec que tiene con su número UE.

| Enfermedad | Encontrados en el REec | Se quedan | Están en CT.gov con número UE | Desacuerdos con el MeSH de CT.gov |
|---|---|---|---|---|
| Alzhéimer | 30 | 30 | 9 | 2 |
| Párkinson | 9 | 9 | 4 | 0 |
| Esclerosis múltiple | 11 | 8 | 4 | 0 |
| Epilepsia | 7 | 7 | 3 | 1 |

- **Los 3 desacuerdos son errores del MeSH de CT.gov, no de la regla.** Al leerlos, son de la enfermedad:
  - un ensayo de alzhéimer en el síndrome de Down que CT.gov marca solo como «Down Syndrome»;
  - otro de agitación en el alzhéimer que CT.gov deja sin MeSH;
  - una epilepsia en la esclerosis tuberosa que CT.gov marca como «Tuberous Sclerosis».
- **Lo que descarta en esclerosis múltiple es ruido:** ELA, un infarto agudo de miocardio y «enfermedades del sistema nervioso».
- **Se leyeron a mano los 57.** No hay ningún ensayo guardado que no sea de su enfermedad.
- **Dos arreglos salieron de leerlos:**
  1. El REec escribe «Parkinson&acute;s», «Parkinson's» y «Parkinsons» (también «Alzheimers»). Sin quitar los apóstrofos se perdían 17 de 30 ensayos de alzhéimer y 3 de 9 de párkinson.
  2. MeSH no tiene «focal-onset seizures» bajo Epilepsy, y CT.gov sí la marca así. Esas expresiones, y «dementia Alzheimer's type», van en `extra_terms`, cada una con el ensayo que la justifica. Recuperan 2 ensayos de epilepsia y 1 de alzhéimer.

**El resultado:**

| Enfermedad | CT.gov (filtro estricto) | REec | En los dos | Ensayos en la ficha |
|---|---|---|---|---|
| Alzhéimer | 27 | 30 | 4 | 53 |
| Párkinson | 30 | 9 | 1 | 38 |
| Esclerosis múltiple | 15 | 8 | 2 | 21 |
| Epilepsia | 6 | 7 | 0 | 13 |

**Cómo se unen las dos fuentes:**
- Un ensayo que está en las dos guarda el título y la indicación en español del REec, el enlace a CT.gov y los centros del REec, que son los autorizados en España.
- Uno que solo está en el REec enlaza a su buscador, con el número UE a la vista, porque el REec no tiene página por ensayo.
- **Sin datos personales:** nunca se leen el investigador de cada centro, su dirección ni el contacto del promotor. Lo comprueba un test.

## 2. Línea del tiempo

- **Estudios por año.** Se cuentan con `esearch` (solo el recuento), una petición por año desde 1990. El año en curso y el anterior se marcan como `partial`, por el retraso de MeSH. Sin clave, PubMed devolvió algún 429 a 3 peticiones por segundo, así que el comando va a 2,5.
- **Los más citados** (v263: sustituyen a los hitos y se rotulan así):
  - OpenAlex **no tiene filtro por MeSH**: `mesh.descriptor_ui` da 400 (medido).
  - Los candidatos son los 50 artículos más citados del *concept* de OpenAlex de la enfermedad, buscado por su ítem de Wikidata (hay que pasarlo como URL completa; con el QID solo da 0).
  - De ellos se quedan los que PubMed indexa con la enfermedad como tema principal de MeSH. Nunca un artículo retractado.
  - Resultado: los 10 de cada enfermedad son referencias de su campo. En párkinson: la estadificación de Braak (2002), la precisión del diagnóstico clínico (Hughes, 1992) y la α-sinucleína en los cuerpos de Lewy. En EM: la escala EDSS y los criterios de McDonald. En epilepsia: la definición y las clasificaciones de la ILAE. En alzhéimer: los criterios NINCDS-ADRDA y los de 2011. El ruido de S6 («Cancer statistics, 2019») no aparece.

| Estudios por año (PubMed, tema principal) | 1990 | 2000 | 2010 | 2020 | 2024 |
|---|---|---|---|---|---|
| Alzhéimer | 960 | 1834 | 3364 | 6060 | 7740 |
| Párkinson | 627 | 1077 | 2469 | 4424 | 4574 |
| Esclerosis múltiple | 476 | 1033 | 2017 | 3570 | 2938 |
| Epilepsia | 1222 | 2158 | 2902 | 4415 | 3852 |

## 3. Estudios recientes del almacén (v268)

La línea del tiempo de D11 acaba con los estudios recientes del almacén. `diseases.studies` los empareja con el mismo `Matcher` que las parejas del Atlas y las técnicas de Lab. Un estudio es de la enfermedad si su MeSH tiene el descriptor o uno que cuelga de él. También si el título o las palabras clave la nombran, o si el resumen la nombra dos veces (solo de la caché). El texto se lee en todos los estudios, igual que en las técnicas, porque S6 midió que al 46 % de lo reciente le falta el MeSH.

Medido sobre la copia de la rama `data` del 2026-12-05 (16 864 estudios de neurociencia desde el 2026-11-13):

| Enfermedad | Estudios | Por MeSH | Solo por texto |
|---|---|---|---|
| Alzhéimer | 663 | 321 | 342 |
| Párkinson | 380 | 186 | 194 |
| Esclerosis múltiple | 167 | 82 | 85 |
| Epilepsia | 279 | 119 | 160 |

El texto dobla lo que da MeSH, como predijo S6. Se leyeron por encima 8 títulos por texto de cada enfermedad, y todos son de ella. No hay comando propio: el almacén se lee al construir la web, como en Lab, cuando la ficha exista.

## 4. Fuentes de los neuromitos (v269)

`syn learn myth-sources` fija 25 secciones de Wikipedia (CC BY-SA 4.0), cada una en la revisión que leyó S6:
- las 18 de «Neuromito» en español, una por mito;
- las 6 subsecciones de «Neuromyths» de *Educational neuroscience*;
- la sección «Brain» de la lista de ideas erróneas, en inglés.

Tienen entre 100 y 1000 palabras. No se redacta nada.

**Aviso:** la sección española del 10 % atribuye el mito a que solo el 10 % del encéfalo serían neuronas y el resto glía. Esa proporción es en sí un error: las cifras medidas se acercan a 1 a 1. Una semilla de Wikipedia no se toma como verdad. Los textos de neuromitos tendrán que contrastarse con las fuentes inglesas y los artículos CC BY de S6 (Dekker 2012, Macdonald 2017, Torrijos-Muelas 2021), y pasar por Sofía.

## 5. Lo que falta y de quién depende

- **De Sofía:** la lista de enfermedades, los temas de Neuro Learn y la aprobación de cada ficha. Cuando llegue su lista, cada enfermedad es una fila de `diseases.toml`, más `syn diseases mesh`. Habrá que volver a leer a mano lo que la regla del REec guarde de cada enfermedad nueva, como aquí.
- **Del cierre de la Fase 1:** los dos comandos al pipeline. `timeline` basta una vez por semana; `trials`, cada día, porque CT.gov pide tener los datos al día.
- **Del diseño de la ficha:** cómo se ven la línea del tiempo y los ensayos. Debe incluir el aviso de que la lista es informativa, la fecha de proceso de CT.gov y el rótulo «los más citados». Ese diseño se hace con la ficha, que necesita a Sofía.
