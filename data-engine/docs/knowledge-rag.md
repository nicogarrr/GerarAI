# RAG de conocimiento profesional (cartas, libros, memos)

Estado: **apagado por defecto, opt-in** (frontera unificada,
`app/services/unified_retrieval.py`). `KNOWLEDGE_RAG_ENABLED` es la puerta
y el kill-switch a la vez: a `false` (defecto en `config.py` y `0` en
`docker-compose.prod.yml`) la API responde 503 y la frontera salta la pata
v2 con nota. Piloto v1 ejecutado 2026-12-07 sobre corpus real del repo
(46 preguntas): ver `evals/rag/knowledge_pilot/pilot-2026-12-07.md`.
Pendiente: piloto sobre el corpus de doctrina en produccion (las cartas y
libros no estan en este checkout).

## Contradiccion resuelta: v2 en produccion vs `knowledge_rag` apagado

Verificado en codigo (2026-12-07, `main` en 26820ba): **no habia dos RAGs
de conocimiento, habia un indice y dos caminos que no se hablaban.**

| Camino | Indice que responde | Estado antes de esta PR |
|---|---|---|
| Biblioteca `/api/knowledge/chat` (`knowledge_chat.retrieve`) | `portfolio_research_documents`, MiniLM 384 (los 8.733 chunks de `KnowledgeChunk` en Postgres) + respaldo lexico SQL | Vectorial tras `CAVAAI_ENABLE_VECTOR_SEARCH=1` |
| Chat general, doctrina (`library_context.retrieve_library_context`) | El mismo legacy 384 (+ lexico) | Vectorial tras `CAVAAI_ENABLE_VECTOR_CHAT=1` |
| `/api/knowledge-rag/query` (`search_knowledge`) | `knowledge_rag_v2`, e5-large 1024 + BM25 + reranker opcional (coleccion propia, corpus por tenant en `knowledge_rag_sources`) | Apagado (`KNOWLEDGE_RAG_ENABLED=false`, 503) y **sin ningun llamante en prod**: solo tipos generados en `lib/research/openapi.generated.ts` |

Los "3.020 puntos e5-large + BM25 + reranker" de `docs/value/metrics-2026-12-03.json`
son `knowledge_rag_v2`: el reindex (`scripts/reindex_knowledge_library.py`)
los genero desde `knowledge_rag_sources`, pero ningun camino de usuario los
consultaba — el chat de biblioteca seguia en el legacy 384. La coleccion por
defecto ya era `knowledge_rag_v2` en `app/core/config.py` (v1 era el piloto a
384); lo que faltaba era encenderlo y cablearlo.

## Frontera unificada (`app/services/unified_retrieval.py`)

Una sola funcion, `retrieve_unified(question, tenant_id, db, limit=6)`:

1. **v2 verificado** (`search_knowledge`): citas con verificacion por hash,
   relleno hasta `top_k`, abstencion sin citas. Fail-fast sin tocar el
   embedder cuando Qdrant esta caido o la coleccion vacia (cargar e5-large
   para devolver vacio es un coste absurdo).
2. **Legacy vectorial** (`RAGIndex`, MiniLM 384 + BM25, RRF k=60): ordena
   candidatos; el texto de evidencia se rehidrata desde Postgres y el punto
   debe coincidir con el chunk (la verificacion sigue en
   `library_context._vector_library_context`).
3. **Lexico SQL** (`lexical_library_context`): respaldo sin vectores.

Deduplica por texto normalizado (v2 primero), capa en `limit` y nunca
devuelve `[]` en silencio: cada pata que falla o se salta queda en `notes`
y `abstain` solo es True sin ningun pasaje. Cada pata es inyectable (los
tests usan dobles; ver `tests/test_unified_retrieval.py`).

Cableado: chat general y tesis (`library_context`, `thesis_context` y
`chat_service._deterministic_answer`, que recupera la doctrina con
`retrieve_library_context`) usan la frontera; `chat_service._rag_chunks`
NO es doctrina: sirve los documentos de la empresa (`document_chunk`) con
el indice legacy, sin puerta por flag pero sin pata v2 (ese corpus no vive
en `knowledge_rag_v2`);
`/api/knowledge/chat` consulta v2 con el flag de v2, y mantiene las rutas
legacy y SQL como respaldo. Las citas verificadas v2 llevan
`source_kind: "knowledge_rag_v2"`, `source_id` y un `chunk_id` opaco (id del
punto); no simulan un `document_id` de Biblioteca. Solo enlazan un original
si tienen una URL válida. El acceso directo a v2 es `/api/knowledge-rag/query`.
La traducción ES→EN de la consulta, cuando está disponible, también se usa en
la frontera unificada.

Flag: `KNOWLEDGE_RAG_ENABLED=false`. API y actor responden 503 / rechazan el trabajo mientras este apagado.

## Stack (decidido, no se reabre)

Qdrant + PostgreSQL + dramatiq + embeddings locales. Piezas nuevas: `llama-index-core` (MIT; solo
`TextNode`/`NodeWithScore`/`QueryBundle`/postprocesadores) y Docling (MIT, ya era dependencia).
No se anade `llama-index-vector-stores-qdrant` (el store propio sobre `qdrant-client` ya cubre el
caso; prod: servidor Qdrant 1.19.2, cliente >=1.16,<2) y se reutiliza
`app/services/hybrid_retrieval.py` (RRF en cliente). Sin LlamaParse/LlamaCloud/OpenAI.

## Flujo

```
fichero en inbox -> sha256 (dedupe por tenant) -> registro Postgres (queued)
  -> dramatiq cola "knowledge" -> Docling (PDF/EPUB/HTML/DOCX/MD; .txt sin Docling)
  -> secciones (ruta de encabezados, pagina, bbox)
  -> chunks hijo (<=200 wordpieces) dentro de padres (<=900), solape 30
  -> denso MiniLM (fastembed) + sparse BM25 -> Qdrant (hijos) / Postgres (padres)
consulta: denso + sparse -> RRF -> [reranker] -> dedupe de solapes -> padre -> verificacion -> citas [n]
```

- **Tokenizer**: all-MiniLM-L6-v2 trunca a 256 wordpieces (incluye `[CLS]/[SEP]`). El limite del hijo
  (200 por defecto, maximo configurable 250) cuenta el prefijo de contexto (`titulo > seccion: `) y los
  especiales, con el tokenizer real del modelo (copia del de fastembed, sin mutar el compartido).
  Sin modelo cae a un contador heuristico que sobrestima.
- **Padre/hijo**: se indexa solo el hijo; el padre vive en Postgres (`knowledge_rag_parents`) y se
  devuelve como `context`. Una cita es literalmente `padre.text[char_start:char_end]`.
- **Dos corpus**: `evergreen` (letter/book/memo/article/transcript) y `dated` (filing/dataset, exige
  `as_of`). `SearchFilters` conserva `evergreen` por defecto para llamantes directos, y acepta
  `corpus="any"|"dated"|"evergreen"`. La frontera unificada (`unified_retrieval`) enruta
  `corpus="any"` (o infiere `dated`/`evergreen` segun la consulta) con `include_public=True`,
  autor, `ticker` y traduccion ES->EN (`query_translation.english_variant`).
  Filtros disponibles: autor, idioma, tipo, fuente, `ticker`, `entity_kind`, `is_latest`,
  `published_from/to`, `as_of_from/to`. Todo filtrado por `tenant_id` (y `public_shared=True`
  solo bajo `include_public`/`public_only`).
- **BM25**: la coleccion usa `modifier=IDF`; documentos con `embed()`, consultas con `query_embed()`.
- **Reranker**: hook `RerankPostprocessor` (LlamaIndex) con soporte bilingue `max(score(q_orig), score(q_en))`
  cuando hay `query_variants`. Vacio por defecto (`KNOWLEDGE_RAG_RERANKER_MODEL`).
- **Puerta de abstencion**: `search_knowledge` aplica un suelo minimo de relevancia (`min_dense_score`,
  por defecto `0.12`, mas `min_rerank_score` opcional) antes de devolver citas verificadas, devolviendo
  citas vacias + nota de abstencion cuando ningun candidato supera el umbral.
- **Ventana de candidatos** (`KNOWLEDGE_RAG_CANDIDATES`, por defecto 100): cuantos hijos fusionados por
  RRF llegan al reranker. Medido sobre el dataset piloto (38 casos con cita, hit@6, 2026-10-14):
  40 -> 21/38; 100 -> 26/38; subir `top_n` o bajar el peso de sparse no movio el resultado.
  Comparacion int8 vs fp32 del reranker (15 casos): 6/15 identico, mismos aciertos, ranks a +-1;
  el fp32 (~2.3 GB, ~4x mas lento en CPU) NO mejora. Limite conocido: en consultas en espanol sobre
  documentos en ingles, el reranker m3 a veces prefiere chunks en espanol y habia casos cuyo chunk
  correcto no entraba ni en la ventana (BM25 no hace cross-lingual). Cubierto con traduccion de
  consulta ES->EN (F372, `query_translation.py`): si la pregunta parece espanol se busca con la
  original Y con su traduccion (RRF entre variantes) usando solo el modelo gratuito verificado;
  sin LLM disponible degrada a la original con nota en la respuesta. Pendiente de medir en el
  piloto: rerankear tambien con la variante y quedarse el maximo. Coste: rerankear 100 pares int8
  son ~80 s en una VM ARM de 2 nucleos (peor caso medido; en un PC de sobremesa es varias veces menos).

## Procedencia por chunk (payload Qdrant)

`title, author, source_uri, filename (inbox), published_date, as_of, language, doc_type, corpus, rights,
source_sha256, text_sha256, parent_id, char_start/char_end, section_path, page_start/page_end,
bboxes[{page,l,t,r,b,origin}], extractor`. Docling aporta pagina y bbox en PDF; EPUB/HTML/MD no tienen
pagina (queda `null`, honesto). `.txt` no tiene ni encabezados ni paginas (warning en el registro).

`verify_citation` comprueba: cita == span del padre, hash de la cita, hash del padre (siempre en
consulta; una cita que falla se descarta y se cuenta en `dropped_unverified`). Para auditar contra el
original: `source_bytes` + `source_sha256` (el fichero no cambio), y `reference_page_text` (texto de la
pagina extraido con otra herramienta). **El original no se guarda en el indice**: se conserva en el inbox/
backup del usuario; `source_sha256` permite comprobar que es el mismo fichero.
Respuesta sin citas verificadas => `abstain: true`.

## Pesos necesarios (no van en el repo)

| Peso | Tamano | Licencia | Cuando |
|---|---|---|---|
| `sentence-transformers/all-MiniLM-L6-v2` (ONNX via fastembed) | ~90 MB | Apache-2.0 | ya en prod |
| `Qdrant/bm25` | ~10 MB | Apache-2.0 | ya usado por el RAG hibrido |
| `docling-project/docling-layout-heron` | ~164 MB medido | Apache-2.0 | PDF |
| `docling-project/docling-models` (TableFormer) | ~342 MB medido (snapshot trae fast 145 + accurate 213) | CDLA-Permissive-2.0 | PDF con tablas |
| reranker (opcional) | 80-570 MB | Apache-2.0 | solo si el piloto lo justifica |

Total medido en sandbox para PDF: ~0.5 GB de cache HuggingFace sobre MiniLM. EPUB/MD/HTML no necesitan
los modelos de layout. Docling se configura **sin OCR, sin VLM, sin ASR, sin enriquecimientos**
(`KNOWLEDGE_RAG_DOCLING_OCR=false`, tablas `fast`). Con el VM al 95% de disco: pre-descargar los pesos
en un volumen con espacio y apuntar `DOCLING_ARTIFACTS_PATH` / `HF_HOME` ahi. Un PDF escaneado sin OCR
falla con "docling extracted no text" en vez de indexar vacio.

`llama-index-core` arrastra 22 paquetes (aiohttp, nltk, tiktoken...). El codigo no usa nltk ni tiktoken
(no se descargan datos en runtime), pero la imagen crece: medir antes de desplegar.

## Configuracion (`app/core/config.py`)

`KNOWLEDGE_RAG_ENABLED`, `_COLLECTION` (default `knowledge_rag_v2`, aparte de
`portfolio_research_documents`), `_INBOX_DIR`, `_MAX_FILE_MB` (60),
`_MIN_FREE_GB` (3: la ingesta se niega si queda menos),
`_CHILD_MAX_TOKENS` (200), `_CHILD_OVERLAP_TOKENS` (50),
`_PARENT_MAX_TOKENS` (900), `_DOCLING_OCR`, `_DOCLING_TABLE_MODE`,
`_RERANKER_MODEL` (vacio por defecto en el repo y en el compose de prod;
en la VM se afirmaba `BAAI/bge-reranker-v2-m3-int8` «segun `.env`», pero eso
no se ha verificado contra el `.env` real de la VM: no afirmar un modelo de
reranker en prod sin comprobarlo; `GET /api/knowledge-rag/status` expone el
`reranker` efectivo), `_CANDIDATES`
(100), `_MIN_DENSE_SCORE` (0.12 por defecto en codigo; `-0.12` en
`docker-compose.prod.yml`, donde el corte denso no aplica porque solo se
aplica si el valor es mayor que 0), `_MIN_RERANK_SCORE` (None por defecto en codigo;
`2` en el compose de prod, el corte evaluado en la eval de doctrina A18
con pool 32 + pasaje 1024: recall@6 0,852, abstencion 1,000; solo aplica
cuando hay modelo de reranker, ver la guarda en `POST /query`. Ojo: un
valor presente en `.env.production` manda sobre el defecto del compose), `_QUERY_TRANSLATION` (true) y
`_QUERY_TRANSLATION_TIMEOUT_S` (12).

## API (`/api/knowledge-rag`)

`GET /sources`, `GET /sources/{id}`, `GET /status`: sin cambios.

**Cambio de contrato para clientes técnicos**: `POST /query` devuelve fragmentos
directos y queda reservado a operación. Además de la identidad firmada del
usuario y su tenant, exige la cabecera de servidor `X-Knowledge-Query-Token`.
El backend la contrasta con `KNOWLEDGE_RAG_QUERY_OPERATOR_TOKEN` (mínimo 32
caracteres, distinto del token de ingesta). Sin configuración independiente,
la consulta directa queda cerrada (403 con v2 habilitado; 503 si está apagado).
No distribuir estas credenciales al navegador ni usarlas en la aplicación.

Cerebro, Guía y Biblioteca consultan la capa de recuperación interna con el
ámbito de su sesión: no necesitan este permiso de operación. Los clientes de
producto deben seguir usando sus endpoints habituales. No cambia la ingesta,
no se activa v2 ni se crea ninguna credencial.

`POST /sources` requiere identidad firmada del tenant y un token separado de operación
(`X-Knowledge-Ingest-Token`, configurado en el backend con
`KNOWLEDGE_RAG_INGEST_OPERATOR_TOKEN`, mínimo 32 caracteres). Sin token configurado
el alta HTTP queda cerrada. La ruta es relativa al staging de operación
`operator/tenant-<id>/` dentro del inbox; solo operación coloca ficheros allí.
El servidor fija `private_use`, sin usar los derechos declarados por el cliente.
Para fuentes oficiales se usa `scripts/ingest_official_sources.py` y su manifiesto
revisado. No copiar exportaciones de otros tenants al staging de operación.

Antes de encender v2 en un entorno con datos previos, revisar las altas históricas
contra el manifiesto y los orígenes internos conocidos. Aislar y retirar registros,
padres y puntos no verificados antes de servir consultas. La tabla antigua no guarda
qué vía creó una fuente; los derechos declarados por sí solos no prueban procedencia.

## Integracion en prod

1. Migracion `0052_knowledge_rag`: **aplicada en prod** (`alembic upgrade head`, ya en 0059 head).
2. Cola **`knowledge`**: la consume el servicio `worker-knowledge` de `docker-compose.prod.yml`
   (worker dedicado, 1 proceso / 1 hilo: Docling es pesado en RAM; 12 GB de VM). El inbox
   (`./knowledge-inbox`) se monta `:ro` en backend y worker-knowledge.
   Las exportaciones privadas de tesis, ProPicks y Strategy Lab usan
   `KNOWLEDGE_RAG_EXPORT_DIR=/data/knowledge-rag-exports` en productores y
   consumidor, sobre el volumen `duckdb_data` ya compartido. Cada archivo
   se escribe de forma atómica con ámbito de tenant y hash; no se registra
   desde el API de operación. Los trabajos de archivos previos conservan su
   resolución por el inbox original; no se mueven al actualizar el código.
   Los pesos Docling/HF van también en `duckdb_data` (`DOCLING_ARTIFACTS_PATH` / `HF_HOME`).
3. El encendido es un paso manual: `KNOWLEDGE_RAG_ENABLED` es `false` por
   defecto en codigo (`config.py`) y `0` en `docker-compose.prod.yml`
   (`${KNOWLEDGE_RAG_ENABLED:-0}`). Para encenderlo,
   `KNOWLEDGE_RAG_ENABLED=1` en `.env.production` (y recrear backend +
   worker-knowledge tras el despliegue); para apagarlo,
   `KNOWLEDGE_RAG_ENABLED=0` (kill-switch). Antes de confiar en el v2 en prod,
   verificar que `knowledge_rag_v2` tiene puntos y que los umbrales efectivos
   son los esperados (`GET /api/knowledge-rag/status` expone
   `collection_points`, `qdrant_reachable`, `dense_gate_active` y
   `rerank_gate_active` con su motivo, además de los valores configurados) y
   que el piloto de doctrina esta decidido (ver "Plan de piloto").
4. Regenerar `openapi.json` / `openapi.generated.ts` si cambia la API (sin cambios desde #924).

## Encendido gated (A17: eval primero, flag despues, rollback por flag)

El encendido no es solo `KNOWLEDGE_RAG_ENABLED=1`. Si no hay un umbral denso
positivo o un reranker configurado con umbral finito, `/query` responde 503 y
la frontera unificada marca v2 como no disponible antes de cargar modelos.
Compose declara un suelo denso por defecto (0.12); ese valor por sí solo no certifica el piloto.
Una puerta densa activa exige una puntuación densa válida por pasaje, incluso
si sigue funcionando BM25. Una cita que pasa la verificación literal por hash
no certifica relevancia. No elegir un umbral al azar: eval primero, flag después.
La evaluación usa embeddings/retrieval locales y no gasta cuota LLM.

1. **Verificar la coleccion y el reranker efectivo** en la VM:
   `GET /api/knowledge-rag/status` (con sesion): `collection_points > 0`,
   `reranker` y `dense_gate_active`/`rerank_gate_active` con su motivo. Si
   no hay reranker, la unica puerta posible es la densa.
2. **Correr la eval de doctrina** contra la coleccion real (tenant 2, 27
   casos con cita + 8 fuera de corpus), dentro del contenedor backend o con
   el entorno de `data-engine/` apuntando a Qdrant/Postgres de prod en
   lectura:
   `python scripts/run_knowledge_eval.py --tenant-id 2 --out /tmp/prod-eval.json`
   y, para calibrar el umbral, repetir con `--min-rerank-score <valor>` (con
   reranker) o `--min-dense-score <valor>` (sin reranker); el informe trae
   `threshold_sweep` y `dense_threshold_sweep` para elegir el corte.
3. **Puerta fail-closed** (exit code del script): bloquean `recall@6 >= 0.80`,
   `abstention_rate >= 0.85`, `citation_verifiable_rate = 1.0` y que la
   configuracion evaluada tenga puerta de abstencion activa.
   `citation_precision >= 0.60` se reporta sin bloquear (mal calibrado para
   `top_k=6`, ver Plan de piloto). Si la puerta no pasa, no se enciende: se
   ajusta umbral/reranker y se repite la eval.
4. **Encender por flag con los umbrales evaluados** en `.env.production`:
   `KNOWLEDGE_RAG_ENABLED=1`, `KNOWLEDGE_RAG_MIN_DENSE_SCORE=<evaluado>`,
   `KNOWLEDGE_RAG_MIN_RERANK_SCORE=<evaluado>` y
   `KNOWLEDGE_RAG_RERANKER_MODEL=<modelo>` si la puerta es la de rerank;
   recrear backend + worker-knowledge y re-verificar `/status`
   (`dense_gate_active`/`rerank_gate_active` en true segun la puerta elegida).
5. **Rollback**: `KNOWLEDGE_RAG_ENABLED=0` y recrear los mismos servicios; la
   Biblioteca vuelve al camino legacy sin tocar datos (la coleccion v2 queda
   intacta para reintentar).

## Plan de piloto (v1 ejecutado 2026-12-07; pendiente el de doctrina)

Objetivo: decidir con datos si el pipeline sirve y si hace falta reranker, antes de ingerir la biblioteca.

**v1 ejecutado** (esta PR): corpus real del repo, 8 documentos propios
(`evals/rag/knowledge_pilot/corpus/*.txt`, copias literales, 115.381 bytes,
derechos `open_license`), 46 preguntas en `questions.v1.json` (10 factuales,
10 conceptuales, 6 comparativas, 6 con filtro, 6 cruzando ES/EN, 8 sin
respuesta), medido con `scripts/run_knowledge_pilot.py` (ingesta real +
`search_knowledge` + `score_pilot`, Qdrant `:memory:`, sin LLM). Resultados
en `evals/rag/knowledge_pilot/pilot-2026-12-07.md`: con e5-large (config de
produccion) recall@6 **0,816** (pasa, >= 0,80) y verifiable **1,0** (pasa),
pero citation_precision **0,228** (umbral 0,60, mal calibrado para top_k=6)
y abstention_rate **0,0** (no existe mecanismo de abstencion en la capa de
recuperacion: las 8 sin respuesta recibieron citas). 2 de 4 umbrales sin
cumplir, con causa conocida y registrada en el informe; no se declara el
piloto "pasado". Limite: el corpus es del
repo, no de doctrina — mide la mecanica del pipeline, no el recall sobre
cartas y libros. **Pendiente**: decidir el umbral de precision y el
mecanismo de abstencion, y repetir el mismo protocolo con el corpus de
doctrina en produccion (2 cartas ES, 2 cartas EN, 1-2 libros EPUB, 1 memo,
1 PDF con tablas fechado como `dated`; ~50-150 MB en disco con vectores).

1. **Corpus** (doctrina, pendiente): 6-10 documentos con licencia clara/uso privado (2 cartas ES, 2 cartas EN, 1-2 libros EPUB,
   1 memo, 1 PDF con tablas fechado como `dated`). ~50-150 MB en disco con vectores.
2. **Preguntas**: 30-50 segun `evals/rag/knowledge_pilot/questions.template.json` (10 factuales, 10
   conceptuales, 6 comparativas entre documentos, 6 con filtro autor/fecha, 6 cruzando ES/EN, 6-8
   sin respuesta). Cada una con `expected_quote` literal copiado del original y el sha256.
3. **Medir** con `app/services/knowledge_rag/pilot.py::score_pilot`: `recall@1/3/6`, `citation_precision`,
   `citation_verifiable_rate` (debe ser 1.0), `abstention_rate` en las sin respuesta.
4. **Umbrales propuestos** (a validar por el usuario): recall@6 >= 0.80, citation_precision >= 0.60,
   verifiable = 1.0, abstencion >= 0.85.
5. **Comparativas baratas**: sin reranker vs ms-marco (EN) vs bge-v2-m3-int8 (ES); child 160 vs 200 tokens;
   pesos RRF dense/sparse 1:1 vs 1:2.
6. Registrar tiempos (Docling s/pagina en el A1 ARM) y disco real antes de escalar.

## Migracion de la biblioteca historica (2026-12-09)

El corpus legacy ya estaba extraido y troceado en Postgres
(`knowledge_documents`/`knowledge_chunks`). Re-extraer 124 documentos con
Docling habria costado horas y perdido paginas ya resueltas, asi que
`app/services/knowledge_rag/legacy_migration.py` reconstruye un
`ExtractedDocument` con esos chunks (seccion y pagina incluidas) y lo pasa por
el MISMO pipeline de indexado v2: chunking padre/hijo, e5-large, BM25 y Qdrant
`knowledge_rag_v2`.

La corrida de 2026-12-09 usa `--direct-chunks`: conserva cada chunk legacy
1:1 como padre e hijo. Es un `shortcut: chunks legacy (<=2.500 caracteres,
dentro de la ventana de e5-large) en vez de re-trocear a 200/900; revisar si
se necesita precision@1 o si el corpus crece`. Mantiene offsets, pagina,
seccion y verificacion de cita exacta, y evita 3,5x mas puntos (20.391 hijos
frente a 5.889). El modo con re-chunking v2 sigue disponible para un reindex
de precision posterior.

Reglas de procedencia, sin inventar datos:

- `source_sha256` es el checksum del fichero original cuando existe; si no, el
  sha256 del texto migrado.
- `published_date` solo si el legacy la tenia; `as_of` no se rellena.
- Tipos: `fund_letter -> letter`, `book -> book`, `article/paper/
  third_party_thesis/historical_case/own_thesis -> article`,
  `sector_report/personal_note/personal_postmortem -> memo`.
- Derechos: los tipos privados y `visibility=tenant_private` quedan en
  `private_use`; `public=true` con licencia declarada pasa a `open_license`
  (o `public_domain` si la licencia lo dice); el resto queda en `unknown` y no
  se comparte. No se deduce una licencia que el legacy no declare.

Alcance: tenant 2, **124 documentos de doctrina** (5.889 chunks legacy).
Las 725 tesis propias (`own_thesis`) quedan fuera por defecto: su version
publicada se sincroniza aparte (`app://theses/<TICKER>/v<N>`) y migrarlas
duplicaria versiones. `--include-own-thesis` las incluye si se decide lo
contrario. La parte 3/3 de la antologia de Marks (doc 976, 998 chunks) se
ingirio antes con la biblioteca legacy y entra en la migracion.

Procedimiento (dry-run siempre primero):

```bash
cd data-engine
python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2
python scripts/migrate_legacy_knowledge_to_rag_v2.py --tenant-id 2 --apply
python scripts/verify_knowledge_migration.py --tenant-id 2
```

Antes de `--apply`: backup de `knowledge_rag_sources`,
`knowledge_rag_parents`, `knowledge_documents` y `knowledge_chunks`
(`pg_dump -Fc`) y snapshot de Qdrant (`POST
/collections/knowledge_rag_v2/snapshots`, comprobar checksum). El lote se puede
partir en shards con `--document-ids-file`; cada documento es idempotente y una
fuente ya `indexed` se salta. Un fallo por documento se registra y no detiene el
lote.

La selección del lote solo incluye documentos `ready` cuyo marcador de versión
no indica que están superados.

Las nuevas subidas por `/api/knowledge/documents/upload` encolan un snapshot
privado de sus fragmentos SQL después de guardar el documento y solo con RAG v2
habilitado. No se copian al inbox. Al subir otra versión, la fuente y los
padres anteriores se retiran en la misma transacción; los vectores se limpian
después de confirmar. Si falla el despacho, se registra el fallo en el estado
de la fuente sin deshacer la subida.

La verificación exige un corpus no vacío y coteja padres SQL y puntos Qdrant
por cada fuente del tenant. Un faltante y un duplicado en fuentes distintas
no se compensan. Con cualquier descuadre devuelve exit 1. La comprobación
local con SQLite/Qdrant de test no acredita la corrida de producción ni la
evaluación de relevancia. Resultados de la corrida de producción: pendientes.

## Limites declarados

- Piloto v1 sobre corpus del repo (no de doctrina): el recall sobre cartas y libros sigue sin medirse.
- Una pregunta acotada a un `document_id` o `collection_id` conserva su
  alcance exacto con las lecturas legacy/SQL. El índice migrado no tiene un
  vínculo fiable con cada documento o colección: no ampliamos esa pregunta
  a toda la Biblioteca para intentar obtener citas v2.
- La frontera unificada aplica `corpus="any"` (o inferido `dated`/`evergreen`),
  `include_public=True`, extraccion de autor/ticker y traduccion ES->EN
  (`query_translation.english_variant`, fail-closed) ademas de la deduplicacion
  y recuperacion de `knowledge_rag_v2`.
- `ChunkConfig.child_overlap_tokens` queda alineado en `50` con `config.py`.
- Tablas markdown: al partirse por filas, `embed_text` repite la cabecera de
  2 lineas al inicio de cada chunk hijo partido manteniendo `text` literal y
  verificable por offset contra el padre.
- El chunker evita partir frases tras abreviaturas comunes (`Mr.`, `Mrs.`,
  `Inc.`, `Ltd.`, `S.A.`, `U.S.`, `vs.`).
- Qdrant local (`:memory:`) en los tests ignora los indices de payload; contra el servidor real (1.19.2) pendiente del piloto.
- La verificacion contra el original exige conservar el fichero; no se guarda copia.
- Embeddings multilingues: MiniLM es principalmente ingles; el recall en ES esta por medir (BM25 compensa en parte).

## Notas de auditoría (PR #924)

- **Citas**: verifican texto literal y hash contra el original, **no relevancia**. La calidad real (MiniLM ES/EN, abstención) la mide el piloto de 30-50 preguntas; hasta entonces no es "profesional".
- **Derechos**: `rights=unknown/private_use` se aceptan, pero **no se deben ingerir libros con copyright sin permiso legal**; etiquetar no basta.
- **IDs**: los ids SQL y de punto Qdrant llevan namespace `tenant:source_id:sha`; los mismos bytes en dos tenants no colisionan.
- **Conexión BD**: `index_source` trabaja en 3 fases (txn corta, trabajo sin sesión: Docling/embeddings/Qdrant, txn corta de persistencia). `/query` hace rollback antes de embeddings/Qdrant.
- **Chunks**: hard split por palabras y, si hace falta, por caracteres; validación final (hijo ≤200, padre ≤900 tokens) y `ChunkingError` en vez de truncar.
- **Estado/reintento**: errores permanentes dejan `Source.status=failed` con `error`; los transitorios también se marcan y se re-lanzan para el retry de dramatiq. Volver a hacer POST de los mismos bytes sobre una fuente `failed` la re-encola (`requeued=true`).
- **Dependency audits**: `nltk` 3.10.3 (transitiva de llama-index-core) tiene PYSEC-2026-3740 sin parche; ignorada en CI con justificación. `npm audit --omit=dev` falla por `next` (no tocado por este PR).
