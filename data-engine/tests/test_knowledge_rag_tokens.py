"""wordpiece_counter: conteo exacto con el tokenizer del modelo y caida explicita."""

from __future__ import annotations

from types import SimpleNamespace

from tokenizers import Tokenizer, models, pre_tokenizers, processors

from app.services.knowledge_rag.tokens import heuristic_counter, wordpiece_counter


def _tiny_tokenizer() -> Tokenizer:
    tok = Tokenizer(
        models.WordPiece(vocab={"[UNK]": 0, "hola": 1, "mundo": 2, "##s": 3}, unk_token="[UNK]")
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
