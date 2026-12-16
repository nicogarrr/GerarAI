"""Retrieval hibrido denso+sparse sobre Qdrant con fusion RRF (lado cliente).

Diseno para produccion (VM CPU-only, RAM limitada):
- Denso: fastembed (ONNX CPU) con el MISMO modelo de produccion
  (``sentence-transformers/all-MiniLM-L6-v2``, 384 dims). Vectores
  equivalentes al backend torch (coseno ~1.0 medido), sin reindexado.
- Sparse sibling: BM25 estadistico via fastembed (``Qdrant/bm25``, ~10 MB,
  multilingue por construccion). Se eligio frente a SPLADE++ porque los
  modelos SPLADE disponibles en fastembed son solo-ingles
  (``prithivida/Splade_PP_en_v1``, ~0.5 GB) y la biblioteca tiene espanol;
  BM25 ataca exactamente la debilidad medida en FinMTEB (los BoW/BM25
  baten a los densos en similaridad financiera) con coste casi nulo:
  ~0.06 ms/doc y ~70 MB extra frente a ~9.7 ms/doc del denso.
- Fusion RRF en Python (no ``query_points``+prefetch de servidor) para no
  depender de la version de Qdrant (prod ya va en 1.19.2; los pesos de
  servidor exigen >= 1.17, pero la fusion en cliente da el mismo resultado
  sin acoplar al despliegue). Formula (rank 1-based):
  ``score = sum(w / (k + rank))`` por lista, con k y pesos configurables.

Todo import de fastembed es perezoso: sin la dependencia instalada las
funciones de embedding lanzan ``FastembedUnavailable`` y el llamador
(``app/services/rag.py``) degrada a denso-only con warning, nunca 500.
"""

from __future__ import annotations

import contextlib
import contextvars
import logging
import os
import threading
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

DEFAULT_DENSE_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_SPARSE_MODEL = "Qdrant/bm25"
DEFAULT_SPARSE_VECTOR_NAME = "bm25"
DEFAULT_RRF_K = 60

# Coleccion versionada del RAG legacy con e5-large (migracion W-G4): 1024 dims.
# La historica (portfolio_research_documents, MiniLM 384) sigue siendo el
# default; la v2 se puebla con scripts/reindex_tenant_vectors.py --target v2
# y se activa con RAG_COLLECTION + RAG_DENSE_MODEL + RAG_DENSE_DIMS.
LEGACY_COLLECTION_V2 = "portfolio_research_documents_v2"
E5_LARGE_MODEL = "intfloat/multilingual-e5-large"
E5_LARGE_DIMS = 1024


def needs_e5_prefixes(model: str) -> bool:
    """La familia E5 exige prefijos "query: "/"passage: "; el resto no.

    Regla unica para los dos RAGs (legacy y conocimiento): fastembed NO
    anade los prefijos (su query_embed/passage_embed delegan en embed), asi
    que los pone el llamador antes de embeber. El MiniLM legacy no los lleva.
    """
    return "e5" in model.rsplit("/", 1)[-1].lower()

# La coleccion historica usa vector denso anonimo (single); en forma dict
# el servidor lo direcciona con clave vacia. Verificado contra
# qdrant-client local; el path hibrido es opt-in con fallback a denso-only.
DEFAULT_DENSE_VECTOR_NAME = ""

# Prefetch por rama para la fusion: sobremuestrea respecto al limit pedido.
PREFETCH_MULTIPLIER = 3
PREFETCH_MINIMUM = 30


# Cache de modelos por proceso. La clave incluye la clase del modelo para que
# un cambio de implementacion (p. ej. un mock en tests) no devuelva una
# instancia vieja. Cargar el ONNX en cada llamada costaba ~13 s en frio.
_MODEL_CACHE: dict[tuple, object] = {}
# Los FALLOS tambien se cachean: sin esto, un modelo sin pesos locales
# reintentaba la descarga en CADA lote de embeddings y cada lote caia luego
# al fallback sentence-transformers (worker a 103 % CPU, 5-nov-2026). El
# fallo se relanza como la MISMA excepcion (comportamiento deterministico,
# mismo patron que RAGIndex.warm_fallback); clear_model_cache() lo resetea.
_MODEL_FAILURES: dict[tuple, BaseException] = {}
_MODEL_LOCK = threading.Lock()
# Presencia de pesos en disco ya verificada (kind, modelo, caches) -> instante
# monotono. Solo se cachea el "presente": la sonda de readiness tiene deadline
# de 1 s y repetir el escaneo de disco en cada ronda (con la CPU saturada por
# un backfill) la hacia vencer con error:TimeoutError y dejaba el hilo de la
# sonda ocupado tras el deadline. El "ausente" NO se cachea: poblar la cache
# (el arreglo de ops) se ve en la siguiente ronda sin reiniciar.
_PRESENT_CACHE: dict[tuple, float] = {}
_PRESENT_TTL_SECONDS = 60.0


# La imagen hornea los modelos del carril caliente en /opt/hf/fastembed
# (data-engine/Dockerfile.prod: ENV FASTEMBED_CACHE_PATH=/opt/hf/fastembed
# + pre-descarga antes de HF_HUB_OFFLINE=1), pero el compose de produccion
# re-apunta FASTEMBED_CACHE_PATH al volumen persistente /data/fastembed-cache
# (para e5-large, no horneado). Con la cache de runtime vacia y HF offline,
# la carga falla aunque el modelo este horneado en la imagen: _cached_model
# reintenta contra esta ruta antes de dar el modelo por perdido. El guard
# scripts/dockerfile-fastembed-models-guard.test.ts fija que esta ruta y la
# del Dockerfile sean la misma.
BAKED_FASTEMBED_CACHE_DIR = "/opt/hf/fastembed"


# Sufijos de cuantizacion que fastembed no conserva en el repo canonico:
# pedir ``BAAI/bge-reranker-v2-m3-int8`` descarga
# ``onnx-community/bge-reranker-v2-m3-ONNX`` (el int8 va dentro, como
# fichero), asi que el directorio en cache lleva ``-ONNX`` donde el nombre
# pedido lleva ``-int8``.
_QUANTIZATION_SUFFIXES = ("-int8", "-fp16", "-quantized")


def _model_name_variants(model: str) -> set[str]:
    """Nombres de repo (sin org, en minusculas) legitimos para un modelo.

    El repo canonico de fastembed no siempre coincide con el nombre pedido
    (A22): MiniLM se hornea como ``Qdrant/all-MiniLM-L6-v2-onnx`` y el
    reranker int8 se descarga como
    ``onnx-community/bge-reranker-v2-m3-ONNX``. Variantes aceptadas: el
    nombre tal cual, con sufijo ``-onnx``, y con el sufijo de cuantizacion
    sustituido por ``-onnx``. NO se acepta el nombre sin cuantizacion a
    secas (``bge-reranker-v2-m3``): ese directorio seria otro modelo
    (precision completa) y darlo por bueno seria un ready falso.
    """
    basename = model.rsplit("/", 1)[-1].lower()
    variants = {basename, basename + "-onnx"}
    for suffix in _QUANTIZATION_SUFFIXES:
        if basename.endswith(suffix):
            variants.add(basename[: -len(suffix)] + "-onnx")
    if basename.endswith("-onnx"):
        variants.add(basename[: -len("-onnx")])
    return variants


def _model_dirs_in(cache_dir: str, model: str) -> list[str]:
    """Directorios del modelo dentro de una cache fastembed/HF.

    fastembed/HF guardan cada modelo como ``models--<org>--<nombre>``
    dentro de la cache; la org canonica puede diferir de la pedida (A22,
    medido en produccion main-753d707d: pedir
    ``sentence-transformers/all-MiniLM-L6-v2`` hornea
    ``models--Qdrant--all-MiniLM-L6-v2-onnx``), asi que se casa por nombre
    (ver ``_model_name_variants``) ignorando la org. La ruta exacta va
    primero; el resto, en orden alfabetico. Puede haber mas de uno (p. ej.
    un alias ``models--BAAI--bge-reranker-v2-m3-int8`` junto al canonico
    ``models--onnx-community--bge-reranker-v2-m3-ONNX``): quien comprueba
    pesos debe mirar todos, no solo el primero.
    """
    dirs: list[str] = []
    candidate = os.path.join(cache_dir, "models--" + model.replace("/", "--"))
    if os.path.isdir(candidate):
        dirs.append(candidate)
    variants = _model_name_variants(model)
    try:
        entries = os.listdir(cache_dir)
    except OSError:
        return dirs
    for entry in sorted(entries):
        lowered = entry.lower()
        if not lowered.startswith("models--"):
            continue
        # models--<org>--<nombre>: el nombre puede contener "--" si el
        # repo original llevaba "/" extra; se reune todo tras la org.
        parts = lowered[len("models--"):].split("--")
        if len(parts) < 2 or "--".join(parts[1:]) not in variants:
            continue
        path = os.path.join(cache_dir, entry)
        if os.path.isdir(path) and path not in dirs:
            dirs.append(path)
    return dirs


def _model_dir_in(cache_dir: str, model: str) -> str | None:
    """Primer directorio del modelo en la cache, si esta ahi."""
    dirs = _model_dirs_in(cache_dir, model)
    return dirs[0] if dirs else None


def _baked_model_dir(model: str) -> str | None:
    """Directorio del modelo en la cache horneada, si esta ahi.

    Sin ese directorio no se reintenta la carga: un segundo intento contra
    una cache vacia solo repetiria la descarga (o el fallo).
    """
    return _model_dir_in(BAKED_FASTEMBED_CACHE_DIR, model)


def _dense_threads_kwargs(kind: str) -> dict[str, int]:
    """Hilos ONNX explicitos para el modelo denso, solo si el servicio los pide.

    Sin ``FASTEMBED_DENSE_THREADS`` no se pasa nada y fastembed decide:
    su defecto en Linux es el suelo de la cuota cgroup de CPU, asi que
    con techo 1,50 el worker-knowledge inferia e5-large con 1 hilo
    (medido el 16-dic-2026: available_cpu_count()=1, uso ~1,0 CPU y
    lote de 16 hijos cada ~55 s con ~870 fuentes encoladas). El carril
    de ingesta fija 2 hilos con techo 2,50; backend/consultas no fijan
    la variable y conservan el defecto. Sparse/reranker no la leen.
    """
    if kind != "dense":
        return {}
    raw = (os.environ.get("FASTEMBED_DENSE_THREADS") or "").strip()
    if not raw:
        return {}
    try:
        threads = int(raw)
    except ValueError:
        return {}
    return {"threads": threads} if threads > 0 else {}


def _cached_model(kind: str, cls: type, model: str):
    key = (kind, cls, model)
    cached = _MODEL_CACHE.get(key)
    if cached is not None:
        return cached
    failure = _MODEL_FAILURES.get(key)
    if failure is not None:
        raise failure
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        failure = _MODEL_FAILURES.get(key)
        if failure is not None:
            raise failure
        try:
            cached = cls(model, **_dense_threads_kwargs(kind))
        except Exception as exc:
            # La cache configurada (FASTEMBED_CACHE_PATH) puede estar vacia
            # aunque el modelo este horneado en la imagen (A12: el backend
            # arrancaba con warmup fallido y cada embedding denso caia al
            # fallback torch). Segundo intento contra la cache horneada, solo
            # lectura local: con local_files_only no hay intento de red; si
            # la copia horneada esta incompleta (o la clase no acepta esos
            # kwargs), se conserva el error ORIGINAL y el fallo se cachea
            # como antes.
            if _baked_model_dir(model) is not None:
                try:
                    cached = cls(
                        model,
                        cache_dir=BAKED_FASTEMBED_CACHE_DIR,
                        local_files_only=True,
                        **_dense_threads_kwargs(kind),
                    )
                except Exception:
                    _MODEL_FAILURES[key] = exc
                    raise
            else:
                _MODEL_FAILURES[key] = exc
                raise
        _MODEL_CACHE[key] = cached
        return cached


def clear_model_cache() -> None:
    with _MODEL_LOCK:
        _MODEL_CACHE.clear()
        _MODEL_FAILURES.clear()
        _PRESENT_CACHE.clear()


class FastembedUnavailable(RuntimeError):
    """fastembed no esta instalado o no pudo cargarse (fallback a denso-only)."""


class EmbeddingBusy(FastembedUnavailable):
    """La puerta de inferencia densa esta saturada (transitorio, no averia).

    Distinto del fallo de carga: NO debe disparar el circuit breaker
    permanente de RAGIndex ni el fallback sentence-transformers (mas
    pesado, agravaria la saturacion). El llamador degrada esta peticion
    (sparse-only / lexico / sin resultados) y la siguiente reintenta.
    """


# Puerta de inferencia densa por proceso: sin cota, busquedas concurrentes
# + ingest/backfill (miles de fragmentos) apilaban sesiones ONNX sobre la
# misma CPU (cada una con sus hilos) y todo se enlentecia a la vez,
# incluida la sonda de readiness. Dos en vuelo aprovechan la VM sin
# sobre-suscribirla; el resto espera (documentos) o degrada (consultas).
_EMBED_GATE = threading.BoundedSemaphore(2)
# Una consulta (1 texto) no espera mas que esto por un hueco: pasado el
# plazo degrada a sparse/lexico en vez de colgar la biblioteca detras de
# un backfill. Los lotes de documentos esperan sin plazo (throughput).
_EMBED_QUERY_WAIT_SECONDS = 3.0
# Techo de lote efectivo: un batch_size enorme (o todos los chunks de un
# documento en una llamada) retenia la puerta y la memoria; trocear y
# soltar la puerta entre trozos deja intercalar consultas.
_EMBED_MAX_BATCH = 32
# Marca de "esto es una consulta" sin cambiar firmas que los tests mockean
# (_dense_vectors de un solo argumento): el llamador de busqueda envuelve la
# llamada y embed_dense aplica el fail-fast solo dentro del scope. Un
# documento de un solo chunk (ultimo lote de un backfill) NO es consulta y
# espera su hueco como el resto de documentos.
_EMBED_QUERY_SCOPE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "gerarai_embedding_query", default=False
)


@contextlib.contextmanager
def embedding_query_scope():
    """Las llamadas a embed_dense dentro degradan (EmbeddingBusy) en vez
    de encolar detras de ingest/backfill si la puerta esta saturada."""
    token = _EMBED_QUERY_SCOPE.set(True)
    try:
        yield
    finally:
        _EMBED_QUERY_SCOPE.reset(token)


def fastembed_available() -> bool:
    """Sonda de disponibilidad sin cargar modelos (barata, sin efectos)."""
    try:
        import fastembed  # noqa: F401
    except Exception:
        return False
    return True


# Default de fastembed cuando FASTEMBED_CACHE_PATH no esta fijada (la imagen
# la fija a la cache horneada y el compose de produccion la re-apunta al
# volumen /data/fastembed-cache en backend y worker-knowledge).
DEFAULT_FASTEMBED_CACHE_DIR = "/tmp/fastembed_cache"


def _configured_cache_dirs() -> list[str]:
    """Caches donde un modelo puede vivir, en orden de carga real.

    La configurada (FASTEMBED_CACHE_PATH o el default de fastembed) es la
    que usa ``cls(model)`` sin kwargs; la horneada es el reintento de
    ``_cached_model``. Un modelo presente en cualquiera de las dos carga
    sin red; ausente de ambas, con HF_HUB_OFFLINE=1 no cargara jamas.
    """
    configured = (os.environ.get("FASTEMBED_CACHE_PATH") or "").strip()
    dirs = [configured or DEFAULT_FASTEMBED_CACHE_DIR]
    if BAKED_FASTEMBED_CACHE_DIR not in dirs:
        dirs.append(BAKED_FASTEMBED_CACHE_DIR)
    return dirs


# Presupuesto del escaneo de pesos: la sonda corre con deadline de 1 s en un
# executor compartido; un os.walk(followlinks=True) sin cota sobre el volumen
# de cache (blobs + snapshots de varios modelos, e5-large incluido) podia
# pasarse del deadline con la CPU saturada y el hilo seguia ocupado despues,
# encolando rondas siguientes. El layout HF/fastembed pone los pesos a
# profundidad <=3 (models--*/snapshots/<hash>/<fichero>, o directo bajo
# models--*/), asi que basta un barrido acotado en profundidad y entradas.
_PAYLOAD_SCAN_MAX_DEPTH = 3
_PAYLOAD_SCAN_MAX_ENTRIES = 512


def _model_payload_present(model_dir: str, kind: str) -> bool:
    """True si el directorio del modelo contiene pesos utilizables.

    El directorio solo no basta: una descarga interrumpida deja
    ``models--*`` con refs y sin blobs. Denso y reranker exigen un
    ``.onnx`` no vacio; el sparse BM25 no lleva ONNX (tokenizer/vocab),
    asi que basta cualquier fichero no vacio bajo el snapshot. Los
    snapshots de HF son symlinks a blobs: se sigue el enlace del fichero
    (getsize) y un enlace roto no cuenta. Barrido acotado (ver
    _PAYLOAD_SCAN_*): nunca recorre el arbol entero del volumen.
    """
    stack: list[tuple[str, int]] = [(model_dir, 0)]
    scanned = 0
    while stack:
        current, depth = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    scanned += 1
                    if scanned > _PAYLOAD_SCAN_MAX_ENTRIES:
                        return False
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if depth < _PAYLOAD_SCAN_MAX_DEPTH:
                                stack.append((entry.path, depth + 1))
                            continue
                    except OSError:
                        continue
                    if kind != "sparse" and not entry.name.lower().endswith(".onnx"):
                        continue
                    try:
                        if os.path.getsize(entry.path) > 0:
                            return True
                    except OSError:
                        continue
        except OSError:
            continue
    return False


def embedding_models_status(required) -> str:
    """Estado de los modelos fastembed requeridos, para readiness.

    ``required`` es un iterable de pares ``(kind, model)`` con kind en
    ``dense``/``sparse``/``rerank`` (los que la configuracion activa de
    verdad; el llamador decide). Devuelve ``ok`` o ``error:<codigo>`` con
    codigo de lista blanca (sin rutas ni nombres de modelo: el endpoint
    es publico).

    No carga ningun modelo: cargar el ONNX cuesta segundos y cientos de
    MB, incompatible con el deadline de la sonda. Se comprueba, por
    modelo: ya cargado en este proceso (ok), fallo de carga cacheado por
    el warmup o una busqueda previa (``embedding_model_load_failed``: el
    proceso degrada a fallback hasta reiniciar, aunque el disco se
    arregle), o pesos presentes en la cache configurada u horneada. Sin
    pesos y con HF offline el modelo no puede aparecer solo:
    ``embedding_model_missing``. Antes de esta sonda ese estado era
    invisible: readiness 7/7 con el RAG degradado en silencio.
    """
    # Dedupe: el llamador pide el mismo denso/sparse por cada carril
    # encendido (legacy + conocimiento + noticias) y cada duplicado
    # repetia el escaneo de disco dentro del deadline de 1 s.
    wanted = list(
        dict.fromkeys((str(kind), str(model)) for kind, model in required if model)
    )
    if not wanted:
        return "ok"
    import importlib.util

    if importlib.util.find_spec("fastembed") is None:
        return "error:fastembed_not_installed"
    cache_dirs = _configured_cache_dirs()
    for kind, model in wanted:
        if any(key[0] == kind and key[2] == model for key in _MODEL_CACHE):
            continue
        if any(key[0] == kind and key[2] == model for key in _MODEL_FAILURES):
            return "error:embedding_model_load_failed"
        present_key = (kind, model, tuple(cache_dirs))
        verified_at = _PRESENT_CACHE.get(present_key)
        if verified_at is not None and time.monotonic() - verified_at < _PRESENT_TTL_SECONDS:
            continue
        present = False
        for cache_dir in cache_dirs:
            # Todos los directorios que casan (exacto, canonico, alias):
            # uno vacio o de una descarga interrumpida no debe tapar al
            # que si tiene pesos.
            if any(
                _model_payload_present(model_dir, kind)
                for model_dir in _model_dirs_in(cache_dir, model)
            ):
                present = True
                break
        if not present:
            return "error:embedding_model_missing"
        _PRESENT_CACHE[present_key] = time.monotonic()
    return "ok"


def embed_dense(
    texts: list[str],
    model: str = DEFAULT_DENSE_MODEL,
    batch_size: int = 5,
) -> list[list[float]]:
    """Embeddings densos normalizados via fastembed (ONNX CPU).

    Lanza ``FastembedUnavailable`` si la dependencia falta, el error
    original si el modelo falla (el llamador decide degradar), o
    ``EmbeddingBusy`` si una consulta no consigue hueco en la puerta de
    inferencia a tiempo. Procesa en lotes configurables (por defecto 5
    fragmentos, VAL-PERF-005), soltando la puerta entre lotes.
    """
    try:
        from fastembed import TextEmbedding
    except Exception as exc:
        raise FastembedUnavailable(
            "fastembed is not installed; dense embeddings unavailable "
            f"(model={model!r}). Install fastembed to enable the ONNX backend."
        ) from exc
    if not texts:
        return []
    chunk = min(max(int(batch_size or 1), 1), _EMBED_MAX_BATCH)
    is_query = _EMBED_QUERY_SCOPE.get()
    vectors: list[list[float]] = []
    for start in range(0, len(texts), chunk):
        part = texts[start : start + chunk]
        if is_query:
            acquired = _EMBED_GATE.acquire(timeout=_EMBED_QUERY_WAIT_SECONDS)
        else:
            acquired = _EMBED_GATE.acquire()
        if not acquired:
            raise EmbeddingBusy(
                "dense embedding gate saturated; degrade this request "
                f"(model={model!r}) instead of queueing behind ingest/backfill"
            )
        try:
            # La carga del modelo va DENTRO de la puerta: fuera, una
            # consulta esperaria sin plazo en _MODEL_LOCK tras una carga
            # lenta y el fail-fast no serviria de nada.
            embedding = _cached_model("dense", TextEmbedding, model)
            vectors.extend(
                list(vector) for vector in embedding.embed(part, batch_size=len(part))
            )
        finally:
            _EMBED_GATE.release()
    return vectors


@dataclass(frozen=True)
class SparseEmbedding:
    """Sparse embedding en formato Qdrant (indices + valores)."""

    indices: list[int]
    values: list[float]


def embed_sparse(
    texts: list[str], model: str = DEFAULT_SPARSE_MODEL
) -> list[SparseEmbedding]:
    """Embeddings sparse (BM25 por defecto) via fastembed.

    Lanza ``FastembedUnavailable`` si la dependencia falta.
    """
    try:
        from fastembed import SparseTextEmbedding
    except Exception as exc:
        raise FastembedUnavailable(
            "fastembed is not installed; sparse embeddings unavailable "
            f"(model={model!r}). Hybrid search degrades to dense-only."
        ) from exc
    embedding = _cached_model("sparse", SparseTextEmbedding, model)
    return [
        SparseEmbedding(indices=list(vector.indices), values=list(vector.values))
        for vector in embedding.embed(texts)
    ]


def to_qdrant_sparse(vector: SparseEmbedding):
    """Convierte a ``qdrant_client.models.SparseVector`` (import perezoso)."""
    from qdrant_client.models import SparseVector

    return SparseVector(indices=vector.indices, values=vector.values)


def hybrid_point_vector(
    dense: list[float],
    sparse: SparseEmbedding | None,
    sparse_name: str = DEFAULT_SPARSE_VECTOR_NAME,
) -> list[float] | dict:
    """Vector de punto Qdrant: lista densa (compat historica) o dict hibrido.

    Con sparse activo usa forma dict ``{"": denso, <sparse_name>: sparse}``
    sobre la misma coleccion (denso anonimo + sparse nombrado), sin recrear
    nada. Sin sparse devuelve la lista tal cual (byte-identico a antes).
    """
    if sparse is None:
        return dense
    return {DEFAULT_DENSE_VECTOR_NAME: dense, sparse_name: to_qdrant_sparse(sparse)}


@dataclass
class RankedId:
    """Un hit identificado por su point_id, con score crudo de su rama."""

    point_id: str
    score: float


@dataclass
class FusedHit:
    """Resultado de la fusion RRF con trazabilidad por rama."""

    point_id: str
    fused_score: float
    dense_score: float | None = None
    sparse_score: float | None = None
    dense_rank: int | None = None
    sparse_rank: int | None = None


def rrf_fuse(
    dense: list[RankedId],
    sparse: list[RankedId],
    *,
    k: int = DEFAULT_RRF_K,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
) -> list[FusedHit]:
    """Fusion Reciprocal Rank (rank 1-based): ``w / (k + rank)`` por rama.

    Pura y determinista: a igualdad de pesos y ranks empatados, desempata
    por point_id para un orden total estable. Los ids que solo aparecen en
    una rama conservan su contribucion parcial (score None en la otra).
    """
    fused: dict[str, FusedHit] = {}
    for rank, hit in enumerate(dense, start=1):
        entry = fused.setdefault(hit.point_id, FusedHit(point_id=hit.point_id, fused_score=0.0))
        entry.fused_score += dense_weight / (k + rank)
        entry.dense_score = hit.score
        entry.dense_rank = rank
    for rank, hit in enumerate(sparse, start=1):
        entry = fused.setdefault(hit.point_id, FusedHit(point_id=hit.point_id, fused_score=0.0))
        entry.fused_score += sparse_weight / (k + rank)
        entry.sparse_score = hit.score
        entry.sparse_rank = rank
    ordered = sorted(fused.values(), key=lambda h: (-h.fused_score, h.point_id))
    return ordered


def prefetch_limit(limit: int) -> int:
    """Sobremuestreo por rama antes de fusionar (minimo 30, x3 del limit)."""
    return max(int(limit) * PREFETCH_MULTIPLIER, PREFETCH_MINIMUM)


def tenant_filter(tenant_id: int, ticker: str | None = None):
    """Filtro Qdrant tenant (+ticker opcional). Mismo contrato que rag.py."""
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    conditions = []
    if ticker:
        conditions.append(FieldCondition(key="ticker", match=MatchValue(value=ticker)))
    conditions.append(FieldCondition(key="tenant_id", match=MatchValue(value=tenant_id)))
    return Filter(must=conditions) if conditions else None


def collection_has_sparse(client, collection_name: str, sparse_name: str) -> bool:
    """True si la coleccion ya expone el indice sparse (False ante error)."""
    try:
        info = client.get_collection(collection_name)
        sparse_vectors = (info.config.params.sparse_vectors or {}) if info.config and info.config.params else {}
        return sparse_name in sparse_vectors
    except Exception:
        return False


def ensure_sparse_vector(client, collection_name: str, sparse_name: str) -> bool:
    """Anade el indice sparse a una coleccion existente (no destructivo).

    Devuelve False si el servidor no lo soporta: el llamador degrada a
    denso-only. Nunca lanza.
    """
    try:
        from qdrant_client.models import SparseVectorParams

        client.update_collection(
            collection_name,
            sparse_vectors_config={sparse_name: SparseVectorParams()},
        )
        return True
    except Exception as exc:
        logger.warning("Could not enable sparse index %r: %s: %s", sparse_name, type(exc).__name__, exc)
        return False


def sparse_search_points(
    client,
    collection_name: str,
    query_sparse,
    *,
    sparse_name: str = DEFAULT_SPARSE_VECTOR_NAME,
    query_filter=None,
    limit: int = 30,
):
    """Busqueda sparse contra el indice nombrado (propaga errores al llamador)."""
    # query_points (search/NamedSparseVector se eliminaron en qdrant-client 1.16+).
    return client.query_points(
        collection_name=collection_name,
        query=query_sparse,
        using=sparse_name,
        query_filter=query_filter,
        limit=limit,
        with_payload=True,
    ).points


@dataclass
class HybridScores:
    """Trazabilidad de la fusion para el campo aditivo ``scores``."""

    dense: float | None = None
    sparse: float | None = None
    rrf: float = 0.0


@dataclass
class ScoredPayload:
    """Hit fusionado con payload Qdrant listo para mapear a dict de rag.py."""

    point_id: str
    payload: dict = field(default_factory=dict)
    scores: HybridScores = field(default_factory=HybridScores)


def warm_models(
    dense_model: str = DEFAULT_DENSE_MODEL, sparse_model: str | None = None
) -> bool:
    """Precarga los modelos para que la primera busqueda no pague la carga.

    Fail-open: nunca lanza; devuelve True si el denso quedo listo.
    """
    try:
        embed_dense(["warmup"], dense_model)
    except Exception as exc:  # noqa: BLE001 - el warmup jamas rompe el arranque
        logger.warning("embedder warmup skipped (%s: %s)", type(exc).__name__, exc)
        return False
    if sparse_model:
        try:
            embed_sparse(["warmup"], sparse_model)
        except Exception as exc:  # noqa: BLE001
            logger.warning("sparse warmup skipped (%s: %s)", type(exc).__name__, exc)
    return True
