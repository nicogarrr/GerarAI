"""Textos de las alertas de nivel por valoracion (es/en). Guard de copy."""

from __future__ import annotations

from app.services import valuation_alert_copy as copy


def _val(**overrides):
    val = {
        "symbol": "UBER",
        "company_name": "Uber Technologies Inc",
        "level": 3,
        "previous_level": 2,
        "margin": 0.40,
        "fair_value": 100.0,
        "fair_value_as_of": "2026-12-01",
        "fair_value_source": "tesis",
        "thesis_version": 3,
        "close": 60.0,
        "currency": "USD",
        "status": "confirmed",
        "signal_date": "2026-12-04",
        "params_version": "valuation-levels-v1",
        "sources": ["watchlist"],
    }
    val.update(overrides)
    return val


def test_title_labels_the_valuation_source_in_both_languages() -> None:
    assert copy.title(_val()) == "UBER entra en nivel 3 por valoración"
    assert copy.title(_val(), "en") == "UBER entered level 3 on valuation"


def test_message_shows_margin_fair_value_close_and_disclaimer() -> None:
    text = copy.message_text(_val())
    assert "Margen de seguridad: 40,0 %" in text
    assert "Valor justo: 100,00 USD (tesis v3)" in text
    assert "Cierre asentado: 60,00 USD" in text
    assert "Nivel anterior: 2" in text
    assert "Apoyo a la decisión, no asesoramiento financiero." in text
    assert "compra ahora" not in text.lower() and "debes comprar" not in text.lower()


def test_message_in_english_translates_labels_and_disclaimer() -> None:
    text = copy.message_text(_val(), "en")
    assert "Margin of safety: 40.0%" in text
    assert "Fair value: 100.00 USD (thesis v3)" in text
    assert "Settled close: 60.00 USD" in text
    assert "Decision support, not financial advice." in text


def test_provisional_note_only_when_provisional() -> None:
    assert "puede cambiar con el próximo cierre" in copy.message_text(_val(status="provisional"))
    assert "puede cambiar" not in copy.message_text(_val(status="confirmed"))
    assert "can change at the next close" in copy.message_text(_val(status="provisional"), "en")


def test_missing_metrics_are_not_painted() -> None:
    text = copy.message_text(_val(margin=None, fair_value=None, close=None, company_name=None))
    assert "Margen de seguridad" not in text
    assert "Valor justo" not in text
    assert "Cierre asentado" not in text
    assert "Uber Technologies" not in text


def test_email_content_carries_subject_text_and_html() -> None:
    content = copy.email_content(_val())
    assert content.subject == "UBER entra en nivel 3 por valoración · Uber Technologies Inc"
    assert "Margen de seguridad" in content.text
    assert content.html is not None and "<h1" in content.html and "UBER entra en nivel 3 por valoración" in content.html
    en = copy.email_content(_val(), "en")
    assert en.subject.startswith("UBER entered level 3 on valuation")
