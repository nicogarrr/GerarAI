"""wordpiece_counter: conteo exacto con el tokenizer del modelo y caida explicita."""

from __future__ import annotations

from types import SimpleNamespace

from tokenizers import Tokenizer, models, pre_tokenizers, processors

from app.services.knowledge_rag.tokens import heuristic_counter, wordpiece_counter


def _tiny_tokenizer() -> Tokenizer:
    tok = Tokenizer(
        models.WordPiece(vocab={"[UNK]": 0, "hola": 1, "mundo": 2, "##s": 3, "[PAD]": 6}, unk_token="[UNK]")
    )
    tok.pre_tokenizer = pre_tokenizers.Whitespace()
    tok.post_processor = processors.TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 4), ("[SEP]", 5)]
    )
    tok.get_vocab()["[CLS]"], tok.get_vocab()["[SEP]"] = 4, 5
    return tok


def test_wordpiece_counter_counts_with_the_model_tokenizer(monkeypatch):
    fake_embedder = SimpleNamespace(model=SimpleNamespace(tokenizer=_tiny_tokenizer()))
    monkeypatch.setattr(
        "app.services.hybrid_retrieval._cached_model", lambda *args: fake_embedder
    )
    count = wordpiece_counter("modelo-de-prueba")
    assert count is not heuristic_counter
    # Exacto: sale del tokenizer del modelo, no de partir por espacios.
    assert count("hola mundo") == 4  # 2 wordpieces + [CLS] + [SEP]
    assert count("hola mundos") == 5  # "mundos" -> "mundo" + "##s"
    assert count("") == 2  # solo [CLS] y [SEP]


def test_wordpiece_counter_falls_back_to_heuristic_when_model_unavailable(monkeypatch):
    def boom(*args):
        raise RuntimeError("sin modelo")

    monkeypatch.setattr("app.services.hybrid_retrieval._cached_model", boom)
    assert wordpiece_counter("modelo-de-prueba") is heuristic_counter


def _limited_tokenizer() -> Tokenizer:
    """Tokenizer con truncado y relleno activos, como el de un embedder real."""
    tok = _tiny_tokenizer()
    tok.enable_truncation(max_length=4)
    tok.enable_padding(length=12, pad_id=6, pad_token="[PAD]")
    return tok


def test_wordpiece_counter_counts_long_text_without_truncating_or_padding(monkeypatch):
    tok = _limited_tokenizer()
    fake_embedder = SimpleNamespace(model=SimpleNamespace(tokenizer=tok))
    monkeypatch.setattr(
        "app.services.hybrid_retrieval._cached_model", lambda *args: fake_embedder
    )
    count = wordpiece_counter("modelo-de-prueba")
    # 5 palabras + [CLS] + [SEP] = 7: ni truncado a 4 ni rellenado a 12.
    assert count("hola mundo hola mundo hola") == 7


def test_wordpiece_counter_never_mutates_the_shared_tokenizer(monkeypatch):
    tok = _limited_tokenizer()
    fake_embedder = SimpleNamespace(model=SimpleNamespace(tokenizer=tok))
    monkeypatch.setattr(
        "app.services.hybrid_retrieval._cached_model", lambda *args: fake_embedder
    )
    count = wordpiece_counter("modelo-de-prueba")
    count("hola mundo hola mundo hola")
    # El tokenizer compartido del embedder conserva sus ajustes: sigue truncando.
    assert tok.truncation is not None and tok.truncation["max_length"] == 4
    assert tok.padding is not None
    # Conducta intacta en el compartido: texto corto se rellena a 12...
    assert len(tok.encode("hola mundo").ids) == 12
    # ...y texto largo se trunca a 4 y se rellena a 12 (sin truncado serian 22).
    largo = " ".join(["hola"] * 20)
    assert len(tok.encode(largo).ids) == 12
