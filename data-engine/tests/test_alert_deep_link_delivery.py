"""Entrega externa: enlace directo a la tesis, fuente y cita exacta.

El correo generico y Telegram salian sin enlace al aviso (y sin ticker en
alertas que no fueran noticias); el push abria siempre la bandeja generica.
Sin APP_URL no se inventa dominio y sin cita guardada no se fabrica texto.
"""

import json
from types import SimpleNamespace

from app.services import web_push
from app.services.email_delivery import generic_alert_content
from app.services.notification_service import NotificationService

LINK = "https://gerarai.example.test/research/AAPL?view=fuentes#thesis-alert-42"
SOURCE = "https://www.sec.gov/Archives/example.htm"
QUOTE = "Revenue decreased 4% year over year."


def _payload(**overrides):
    base = {
        "severity": "high",
        "type": "thesis_invalidation_filing",
        "title": "AAPL: criterio de tesis cruzado por un filing",
        "message": "El filing aporta revenue_growth = -0.04 (criterio < 0).",
        "ticker": "AAPL",
        "company_id": 7,
        "alert_id": 42,
        "deep_link": LINK,
        "source_url": SOURCE,
        "exact_quote": QUOTE,
    }
    base.update(overrides)
    return base


def test_deep_link_tesis_y_bandeja():
    link = NotificationService._deep_link
    assert link("https://gerarai.example.test/", "thesis_broken", "AAPL", 42) == LINK
    # Sin id de alerta: seccion de cambios, nunca la vista sin decision.
    assert link("https://gerarai.example.test", "thesis_broken", "AAPL") == \
        "https://gerarai.example.test/research/AAPL?view=fuentes#cambios"
    assert link("https://gerarai.example.test", "price_above", "AAPL") == \
        "https://gerarai.example.test/alerts"
    # Sin APP_URL o con credenciales embebidas no hay enlace inventado.
    assert link("", "thesis_broken", "AAPL") is None
    assert link("https://user:pass@gerarai.example.test", "thesis_broken", "AAPL") is None
    # Ticker compuesto: la ficha usa la primera clase (como en la app).
    assert link("https://g.example.test", "thesis_broken", "LEN, LEN.B") == \
        "https://g.example.test/research/LEN?view=fuentes#cambios"
    # Ticker invalido en alerta de tesis: bandeja, nunca URL rota.
    assert link("https://g.example.test", "thesis_broken", "../etc") == \
        "https://g.example.test/alerts"


def test_exact_quote_solo_si_esta_guardada():
    assert NotificationService._exact_quote({"exact_quote": f"  {QUOTE} "}) == QUOTE
    assert NotificationService._exact_quote({"quote": QUOTE}) == QUOTE
    assert NotificationService._exact_quote({}) is None
    assert NotificationService._exact_quote({"exact_quote": "   "}) is None
    assert NotificationService._exact_quote({"exact_quote": 123}) is None


def test_correo_generico_enlaza_tesis_fuente_y_cita():
    content = generic_alert_content(_payload())
    assert f"Ver tesis afectada: {LINK}" in content.text
    assert f"Fuente: {SOURCE}" in content.text
    assert f"Cita exacta: «{QUOTE}»" in content.text
    assert f'href="{LINK}"' in (content.html or "")
    assert QUOTE in (content.html or "")


def test_correo_sin_enlace_ni_cita_no_inventa():
    content = generic_alert_content(_payload(deep_link=None, source_url=None, exact_quote=None))
    assert "http" not in content.text
    assert "Cita exacta" not in content.text
    assert "Abre GerarAI" in content.text


def test_telegram_generico_enlaza_tesis_fuente_y_cita():
    text = NotificationService._telegram_text(_payload())
    assert f"Ver tesis afectada: {LINK}" in text
    assert f"Fuente: {SOURCE}" in text
    assert f"Cita exacta: «{QUOTE}»" in text


def test_push_de_tesis_abre_la_tesis_y_el_resto_la_bandeja():
    thesis = SimpleNamespace(id=1, title="AAPL: tesis", message="Criterio cruzado",
                             alert_type="thesis_invalidation_filing")
    assert json.loads(web_push.build_payload(thesis, "AAPL"))["url"] == \
        "/research/AAPL?view=fuentes#thesis-alert-1"
    price = SimpleNamespace(id=2, title="AAPL: precio", message="Sobre el umbral",
                            alert_type="price_above")
    assert json.loads(web_push.build_payload(price, "AAPL"))["url"] == "/alerts"
    assert json.loads(web_push.build_payload(thesis, None))["url"] == "/alerts"
