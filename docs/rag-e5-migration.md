# Migración del RAG legacy a e5-large + reranker (W-G4)

Fecha: 2026-12-07. Estado: **código listo, cambio opt-in**. Los defaults no
cambian: el RAG legacy sigue en MiniLM 384 (`portfolio_research_documents`)
hasta que el dueño reindexe la v2 y active el cambio. Nada de lo que responde
hoy se toca por defecto.

## Qué cambia

| | Antes (default) | Después (opt-in) |
|---|---|---|
| Colección Qdrant | `portfolio_research_documents` | `portfolio_research_documents_v2` |
| Modelo denso | `sentence-transformers/all-MiniLM-L6-v2` | `intfloat/multilingual-e5-large` |
| Dims | 384 | 1024 |
| Prefijos E5 | — | docs `passage: `, consultas `query: ` |
| Reranker | — | `BAAI/bge-reranker-v2-m3-int8` (opcional) |
| Híbrido BM25 | opt-in (`RAG_HYBRID_ENABLED`) | igual, opt-in |

El modelo e5-large **exige** los prefijos `query: `/`passage: ` (ficha oficial
del modelo; fastembed no los añade). Sin prefijos, e5-large rinde por debajo
de MiniLM. El código los pone en `RAGIndex._dense_vectors` (documentos) y
`RAGIndex._query_text` (consultas); la regla única (`needs_e5_prefixes`) vive
en `app/services/hybrid_retrieval.py` y la comparte el RAG de conocimiento.

El reranker reordena los `RAG_RERANKER_CANDIDATES` mejores (default 100) y
devuelve `limit`. Ante fallo del reranker, la búsqueda devuelve el orden
previo con warning, nunca 500. El `score` final es el del reranker y
`scores` traza `{dense, sparse, rrf, rerank}`.

El fallback sentence-transformers ahora carga el modelo **configurado**
(`rag_dense_model`), no MiniLM por defecto: con fastembed caído, el fallback
tiene que embeber en el mismo espacio que el índice.

## Reindexar la v2 (en el servidor, con la app parada o en ventana de baja carga)

```bash
cd data-engine
# 1. Seco: que se va a hacer y cuantos chunks hay
python scripts/reindex_tenant_vectors.py --tenant-id <id> --target v2 --dry-run
# 2. Reindexado real a la coleccion v2 (la historica no se toca)
python scripts/reindex_tenant_vectors.py --tenant-id <id> --target v2
# 3. Solo verificar (puntos Qdrant vs chunks en BD + dims de la coleccion)
python scripts/reindex_tenant_vectors.py --tenant-id <id> --target v2 --verify-only
```

El script verifica solo al final: puntos del tenant en la v2
(`entity_type` document_chunk/knowledge_chunk) contra chunks en BD, y dims
1024. Un descuadre es exit 1. El reindexado es idempotente (borra primero
los puntos del tenant **en la v2** y los regenera desde Postgres).

Modelos necesarios en `FASTEMBED_CACHE_PATH` (en producción,
`/data/fastembed-cache`): e5-large ~2,24 GB, reranker int8 ~570 MB. La
primera carga los descarga de Hugging Face; sin red, el reindexado falla con
error claro (no se degrada a MiniLM: mezclar espacios invalidaría el índice).

## Activar la v2 (después de reindexar TODOS los tenants)

En `.env` (o `docker-compose.prod.yml`, que ya expone las variables):

```env
RAG_COLLECTION=portfolio_research_documents_v2
RAG_DENSE_MODEL=intfloat/multilingual-e5-large
RAG_DENSE_DIMS=1024
RAG_RERANKER_MODEL=BAAI/bge-reranker-v2-m3-int8
```

Reiniciar backend. Comprobar con `RAGIndex().status()` (colección, modelo,
dims, reranker). **Sin reindexar antes, la ingesta rechaza con error de dims
y la búsqueda devuelve vacío**: fail-closed, no mezcla de espacios.

## Rollback

Quitar las cuatro variables (o poner los valores por defecto) y reiniciar.
La colección histórica sigue intacta y con sus puntos: el rollback es
volver a apuntar a ella. La v2 se puede borrar en Qdrant cuando ya no haga
falta (`delete_collection`), nunca antes de confirmar el rollback.

## Medición (evals)

El golden set (`data-engine/evals/rag/rag_golden_v1.json`) tiene 65 casos:
50 originales + 10 paráfrasis (`rag-par-001..010`, misma fuente y hechos,
otra formulación) para medir recuperación semántica, no solo léxica.

```bash
cd data-engine
# Antes (default MiniLM, sobre main). APP_ENV=test es obligatorio en el
# entorno del shell (ver evals/rag/README.md, seccion 6): sin el, la ingesta
# intenta MinIO en localhost:9002 y el runner muere.
APP_ENV=test python scripts/run_rag_evals.py --json /tmp/rag-antes.json
# Despues (e5-large + reranker)
APP_ENV=test RAG_DENSE_MODEL=intfloat/multilingual-e5-large RAG_DENSE_DIMS=1024 \
  RAG_RERANKER_MODEL=BAAI/bge-reranker-v2-m3-int8 \
  RAG_EVALS_ALLOW_MODEL_DOWNLOAD=1 \
  python scripts/run_rag_evals.py --json /tmp/rag-despues.json
```

`FASTEMBED_CACHE_PATH` tiene que apuntar a un disco con sitio (en `/tmp` no
cabe e5-large: es un tmpfs de 512 MB). Si el modelo no está en caché y no se
pasa `RAG_EVALS_ALLOW_MODEL_DOWNLOAD=1`, el runner sale con 1 y un mensaje
claro; no se degrada a un stub.

### Resultados 2026-12-07 (main 26820ba, Qdrant 1.19.2 local)

| Métrica | Antes (MiniLM 384) | Después (e5-large, sin reranker) | Después (e5-large + reranker) | Umbral |
|---|---|---|---|---|
| faithfulness | 1,000 | 1,000 | no medido (ver nota) | 0,75 |
| answer_relevancy | 0,732 | 0,732 | no medido | 0,70 |
| context_precision | 0,877 | **0,945 (+0,068)** | no medido | 0,70 |
| context_recall | 1,000 | 1,000 | no medido | 0,70 |
| abstention_accuracy | 1,000 | 1,000 | no medido | 1,00 |
| source_hit_rate | 1,000 | 1,000 | no medido | 0,90 |

Casos medidos: 65 (44 con respuesta + 16 de abstención + 5 controles
negativos), exit 0, todas las puertas en verde. Baseline anterior (2026-10-01,
55 casos, PR #787, no de main): faithfulness 1,000 / answer_relevancy 0,760 /
context_precision 0,866 / context_recall 1,000 / abstention 1,000 /
source_hit 1,000.

**El reranker no se pudo medir end-to-end en esta VM.** Lo que se sabe:

- Funciona aislado: carga (`BAAI/bge-reranker-v2-m3-int8`), puntúa y reordena,
  con traza `{dense, rerank}`; cubierto por 18 tests en
  `tests/test_rag_e5_migration.py` (reorden, sin reranker, caído, híbrido,
  lotes).
- Sin lotes, un solo lote de 19 pasajes largos llegó a 4,7 GB de RSS y el OOM
  killer mató el runner 5 veces (exit 137 confirmado una vez). Por eso
  `RAGIndex._rerank` puntúa en lotes de 4 (`_RERANK_BATCH_SIZE`): el pico por
  búsqueda queda en ~1,8 GB y el resultado no cambia (el cross-encoder puntúa
  cada pareja por separado).
- Con lotes, la evaluación con reranker avanza (2 primeros casos `[ok]`) pero
  a ~2 min/caso en esta VM (1,5 CPU compartidas): 65 casos tardarían ~2 h.
  Medir la variante completa en CI o en una máquina con más RAM y CPU antes
  de activarla en producción; la activación con solo e5-large sí está medida
  (tabla, +0,068 en `context_precision`).

## Límites conocidos

- El corpus del golden (`doc-rag-architecture`) describe el RAG legacy **por
  defecto** (MiniLM 384, colección histórica). La migración no cambia los
  defaults, así que el documento sigue siendo fiel; si algún día el default
  cambia a e5, hay que regenerar ese documento y sus casos.
- El reranker `BAAI/bge-reranker-v2-m3-int8` es el multilingüe recomendado
  (Apache-2.0). `jina-reranker-v2-base-multilingual` es CC-BY-NC: no usar.
- La ventana de candidatos del reranker (100) es la medida en el piloto de
  conocimiento (38 casos, hit@6): por encima de 100 no entraban más aciertos.
- El reindexado re-embebe todos los chunks del tenant: en colecciones grandes
  (917 k chunks SEC + 213 k IR en la histórica, según métricas 2026-12-03)
  tarda horas en CPU. Medir el tiempo por tenant en el primer reindexado
  antes de comprometer una ventana.

## Readiness de modelos fastembed (r33) y precarga de la cache

`/health/ready` incluye el check opcional `embeddings`: exige en disco
(cache configurada `FASTEMBED_CACHE_PATH` o la horneada `/opt/hf/fastembed`)
o ya cargados en el proceso los modelos de los carriles encendidos (denso
legacy si el backend es fastembed, sparse si el híbrido está activo,
denso+sparse de conocimiento/noticias si esos flags están a 1 y los
rerankers configurados). Sin pesos —o con el fallo de carga ya cacheado
por el warmup— el estado agregado es `degraded` con HTTP 200 (la app sirve
sin RAG; un 503 marcaría el contenedor unhealthy). Códigos:
`error:embedding_model_missing`, `error:embedding_model_load_failed`,
`error:fastembed_not_installed`. MiniLM y `Qdrant/bm25` van horneados en
la imagen; e5-large y el reranker int8 no: viven en el volumen
`/data/fastembed-cache` de backend/worker-knowledge y con
`HF_HUB_OFFLINE=1` no se descargan solos.

Precarga (ops, en la VM, una vez por modelo ausente; descarga ~2,24 GB
e5-large + ~570 MB reranker, sin secretos: modelos públicos):

```bash
# En el servicio que usa el modelo (backend para búsqueda, worker-knowledge
# para ingesta; comparten el volumen /data, basta uno):
docker compose -f docker-compose.prod.yml exec \
  -e HF_HUB_OFFLINE=0 backend python -c "
from fastembed import TextEmbedding, SparseTextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
TextEmbedding('intfloat/multilingual-e5-large')
SparseTextEmbedding('Qdrant/bm25')
TextCrossEncoder('BAAI/bge-reranker-v2-m3-int8')
"
# Reiniciar backend (y worker-knowledge si ingiere): el fallo de carga
# queda cacheado por proceso y solo el reinicio lo limpia.
docker compose -f docker-compose.prod.yml restart backend
curl -s localhost:8000/health/ready   # checks.embeddings == "ok"
```

Solo precargar los modelos de los carriles que se vayan a encender; con
los flags apagados el check no exige e5-large ni reranker.

Ojo con el nombre en disco del reranker: fastembed descarga
`BAAI/bge-reranker-v2-m3-int8` desde el repo canónico
`onnx-community/bge-reranker-v2-m3-ONNX`, así que en la cache aparece como
`models--onnx-community--bge-reranker-v2-m3-ONNX` (con `-ONNX`, no
`-int8`). La sonda de readiness reconoce ese directorio canónico; no hace
falta ningún alias `models--BAAI--bge-reranker-v2-m3-int8` (el creado en
producción el 2026-12-13 como workaround puede retirarse tras desplegar
la sonda corregida). Lo mismo aplica a MiniLM, horneado como
`models--Qdrant--all-MiniLM-L6-v2-onnx`.
