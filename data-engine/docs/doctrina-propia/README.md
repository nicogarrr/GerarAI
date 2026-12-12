# Doctrina propia educativa (opciones, moat, merger-arb)

Textos redactados en este repo el 2026-12-12 (`opciones.md`, `moat.md`,
`merger-arb.md`). No copian textos externos: son doctrina propia, educativa
y sin recomendación de operaciones concretas.

## Por qué NO están registrados aún en el manifiesto oficial

El manifiesto del corpus (`data-engine/evals/rag/official_sources_v1.json`)
es de fuentes oficiales externas: cada entrada exige `source_uri` https,
`license_basis_url` https, derechos coherentes con el host
(`investor.gov`/`irs.gov` = public_domain, AEAT = open_license, CNMV =
private_use) y `inbox_filename` bajo `official/` si `policy=ingest`. Un
texto propio no tiene host oficial ni base de licencia externa que citar:
registrarlo ahí forzaría una procedencia falsa o derechos dudosos. Por eso
esta PR deja los textos y la especificación exacta; registrarlos exige una
decisión del propietario, no un atajo.

## Especificación exacta de registro (cuando se decida)

1. Decisión del propietario sobre derechos y autoría: autor «GerarAI» y
   derechos `open_license` (corpus compartido entre tenants) u
   `owner_licensed`/`private_use` (solo tenant del propietario). Sin esa
   decisión no se registra nada.
2. Copiar los tres `.md` al inbox de conocimiento (p. ej.
   `official/doctrina-propia-opciones.md`) en la VM; el ingestor no
   descarga ni lee del repo.
3. Añadir al manifiesto una entrada por texto con: `id`
   (`gerarai-doctrina-opciones` / `-moat` / `-merger-arb`), `area`
   (derivados / acciones), `title`, `language: "es"`, `doc_type: "article"`,
   `rights` según la decisión, `policy: "ingest"`, `inbox_filename`,
   `retrieved_on` = fecha de registro, `conditions` con atribución
   «Doctrina propia de GerarAI, material educativo, no asesoramiento» y
   fecha de redacción. `source_uri` y `license_basis_url` requieren antes
   extender el patrón del manifiesto para doctrina propia (hoy el test
   exige https y host conocido): esa extensión es parte de la decisión,
   con su test actualizado, no un campo rellenado a ojo.
4. Ingerir con `ingest_official_sources` (preflight de derechos y tenant)
   y verificar en `knowledge_rag_sources` + colección v2 que los chunks
   existen con procedencia; dedup por sha256 ya lo hace el registro.
5. Medir con el eval de doctrina (preguntas de opciones/moat/merger-arb)
   que el Cerebro los recupera y los cita como doctrina, no como hecho de
   empresa, antes de darlo por cableado.

Hasta completar esos pasos, estos textos son documentación del repo: no
alimentan al Cerebro y nadie debe afirmar que están en el corpus.
