"""Circuit breaker fastembed -> sentence-transformers en RAGIndex.

5-nov-2026 [medido piloto]: "fallback repetido fastembed sin modelo local ->
sentence-transformers". Sin freno, CADA lote reintentaba fastembed y logueaba
de nuevo; con freno, se intenta una vez por proceso y el resto va directo al
fallback. Determinista: contadores, sin reloj.
"""
from __future__ import annotations

import pytest

import app.services.hybrid_retrieval as hr
from app.services.rag import RAGIndex


class _Vectors(list):
    def tolist(self):
        return list(self)


class _FakeST:
    def __init__(self):
        self.calls = 0

    def encode(self, texts, normalize_embeddings=True):
        self.calls += 1
        return _Vectors([[0.1, 0.2] for _ in texts])


def _rag(monkeypatch):
    rag = RAGIndex.__new__(RAGIndex)
    monkeypatch.setattr(RAGIndex, "_fastembed_error", None, raising=False)
    return rag


def test_breaker_intenta_fastembed_una_sola_vez(monkeypatch):
    rag = _rag(monkeypatch)
    st = _FakeST()
    calls = {"n": 0}

    def failing_embed(texts, model=hr.DEFAULT_DENSE_MODEL, batch_size=5):
        calls["n"] += 1
        raise hr.FastembedUnavailable("sin modelo local")

    monkeypatch.setattr(hr, "embed_dense", failing_embed)
    monkeypatch.setattr(RAGIndex, "warm_fallback", classmethod(lambda cls: st))
    monkeypatch.setattr(
        RAGIndex, "_setting", lambda self, k, d=None: d, raising=False
    )

    out1 = rag._dense_vectors(["a", "b"])
    out2 = rag._dense_vectors(["c"])
    out3 = rag._dense_vectors(["d"])

    assert calls["n"] == 1, "fastembed se reintento por lote"
    assert st.calls == 3, "el fallback ST sirvio todos los lotes"
    assert RAGIndex._fastembed_error is not None
    assert len(out1) == 2 and len(out2) == 1 and len(out3) == 1


def test_backend_sentence_transformers_no_toca_fastembed(monkeypatch):
    rag = _rag(monkeypatch)
    st = _FakeST()

    def forbidden(*args, **kwargs):
        raise AssertionError("no debia llamarse")

    monkeypatch.setattr(hr, "embed_dense", forbidden)
    monkeypatch.setattr(RAGIndex, "warm_fallback", classmethod(lambda cls: st))
    monkeypatch.setattr(
        RAGIndex,
        "_setting",
        lambda self, k, d=None: "sentence-transformers" if k == "rag_embedding_backend" else d,
        raising=False,
    )

    rag._dense_vectors(["x"])
    assert st.calls == 1
    assert RAGIndex._fastembed_error is None


def test_cached_model_retries_baked_cache_when_configured_cache_is_empty(
    monkeypatch, tmp_path
):
    """A12: la cache de runtime vacia + HF offline no significa modelo
    ausente: la imagen lo hornea en /opt/hf/fastembed y el compose re-apunta
    FASTEMBED_CACHE_PATH al volumen persistente. El segundo intento carga
    desde la copia horneada, solo lectura local, y queda cacheado."""
    baked = tmp_path / "fastembed"
    # Layout REAL de fastembed (A22): pedir sentence-transformers/all-MiniLM-L6-v2
    # hornea el repo canonico Qdrant/...-onnx, no models--sentence-transformers--*.
    (baked / "models--Qdrant--all-MiniLM-L6-v2-onnx").mkdir(parents=True)
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(baked))
    hr.clear_model_cache()

    calls = {"primary": 0, "baked": 0}

    class _FakeDense:
        def __init__(self, model, cache_dir=None, local_files_only=False):
            if cache_dir is None:
                calls["primary"] += 1
                raise RuntimeError("Could not load model from any source")
            calls["baked"] += 1
            assert cache_dir == str(baked)
            assert local_files_only is True

        def embed(self, texts, batch_size=None):
            return [[0.1, 0.2] for _ in texts]

    out = hr._cached_model("dense", _FakeDense, hr.DEFAULT_DENSE_MODEL)
    assert isinstance(out, _FakeDense)
    assert calls == {"primary": 1, "baked": 1}
    # La instancia horneada queda cacheada: el segundo uso no reconstruye.
    assert hr._cached_model("dense", _FakeDense, hr.DEFAULT_DENSE_MODEL) is out
    assert calls == {"primary": 1, "baked": 1}


def test_cached_model_keeps_original_error_without_baked_copy(monkeypatch, tmp_path):
    """Sin copia horneada no hay segundo intento: el error original se
    cachea y se relanza igual que antes (una sola construccion)."""
    monkeypatch.setattr(hr, "BAKED_FASTEMBED_CACHE_DIR", str(tmp_path / "vacia"))
    hr.clear_model_cache()
    calls = {"n": 0}

    class _FakeDense:
        def __init__(self, model, cache_dir=None, local_files_only=False):
            calls["n"] += 1
            raise RuntimeError("Could not load model from any source")

    with pytest.raises(RuntimeError, match="Could not load model"):
        hr._cached_model("dense", _FakeDense, hr.DEFAULT_DENSE_MODEL)
    assert calls["n"] == 1


def test_cached_model_pasa_hilos_onnx_solo_al_denso_con_env(monkeypatch):
    """FASTEMBED_DENSE_THREADS: el carril de ingesta pide 2 hilos ONNX
    porque el defecto de fastembed es el suelo de la cuota cgroup (con
    techo 1,50 inferia con 1 hilo). Sin env no se pasa ``threads`` (las
    clases existentes no lo aceptan) y sparse/reranker lo ignoran."""
    seen = {}

    class _Fake:
        def __init__(self, model, **kwargs):
            seen[model] = kwargs

    monkeypatch.setenv("FASTEMBED_DENSE_THREADS", "2")
    hr.clear_model_cache()
    hr._cached_model("dense", _Fake, "modelo-denso")
    hr._cached_model("sparse", _Fake, "modelo-sparse")
    assert seen == {"modelo-denso": {"threads": 2}, "modelo-sparse": {}}

    monkeypatch.delenv("FASTEMBED_DENSE_THREADS")
    hr.clear_model_cache()
    hr._cached_model("dense", _Fake, "modelo-denso")
    assert seen["modelo-denso"] == {}

    monkeypatch.setenv("FASTEMBED_DENSE_THREADS", "no-es-numero")
    hr.clear_model_cache()
    hr._cached_model("dense", _Fake, "modelo-denso")
    assert seen["modelo-denso"] == {}
