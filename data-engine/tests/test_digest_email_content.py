"""Plantilla HTML del resumen diario: tabla, colores, fecha y CTA."""

from __future__ import annotations

from types import SimpleNamespace

from app.services.email_delivery import digest_email_content
from app.services.notification_service import NotificationService


def _payload(**overrides):
    base = {
        "title": "Resumen diario de tu cartera al 2 dic 2026",
        "message": "7 de 7 posiciones con variación: KRKNF -7,50 %, BN +3,02 %. Variaciones del valor con cierres ajustados de yfinance al 2 dic 2026, no el P&L de tu posición.",
        "digest_items": [
            {"ticker": "KRKNF", "pct": -7.5, "status": "disponible"},
            {"ticker": "BN", "pct": 3.02, "status": "disponible"},
            {"ticker": "XRAY", "pct": None, "status": "sin datos"},
        ],
        "digest_date": "2026-12-02",
        "digest_generated_at": "2026-12-03T06:20:00+00:00",
        "digest_coverage": "completa",
        "app_url": "https://gerarai.example",
    }
    base.update(overrides)
    return base


def test_digest_html_has_table_colors_date_and_cta():
    content = digest_email_content(_payload())
    assert "KRKNF" in content.html and "-7,50 %" in content.html
    assert "BN" in content.html and "+3,02 %" in content.html
    assert "sin datos" in content.html
    # Paleta de la app (globals.css): rojo y teal de los tokens de estado.
    assert "#fca5a5" in content.html and "#5eead4" in content.html
    assert "#0a0a0b" in content.html and "#101010" in content.html
    assert "2 dic 2026" in content.html
    assert "Cobertura" in content.html and "completa" in content.html
    assert "https://gerarai.example/inicio" in content.html
    assert "Abrir mi cartera" in content.html
    assert "3 dic 2026, 07:20" in content.html  # Madrid en diciembre


def test_digest_without_items_falls_back_to_message():
    content = digest_email_content(_payload(digest_items=None, message="Mensaje con <dato> y salto\nnueva línea"))
    assert "Mensaje con &lt;dato&gt;" in content.html
    assert "nueva línea" in content.html
    assert "Resumen diario" in content.subject or "Resumen diario" in content.html


def test_digest_english_labels():
    content = digest_email_content(_payload(language="en", title="Daily summary", message="2 of 2 positions with a change."))
    assert "Daily summary" in content.html
    assert "Open my portfolio" in content.html
    assert "Coverage" in content.html


def test_notification_service_uses_digest_template():
    # nosemgrep: gerarai-orm-fake-simplenamespace -- el renderer del email solo lee atributos de la alerta; no hay consulta ni gate de tenant que ejecutar
    alert = SimpleNamespace(
        alert_type="daily_digest",
        metadata_={
            "digest_items": [{"ticker": "BN", "pct": 3.02, "status": "disponible"}],
            "digest_date": "2026-12-02",
            "digest_generated_at": "2026-12-03T06:20:00+00:00",
            "coverage": "completa",
            "language": "es",
        },
        title="Resumen diario",
        message="1 de 1 posiciones con variación.",
        company_id=None,
        severity="low",
    )
    payload = {
        "title": alert.title,
        "message": alert.message,
        "digest_items": alert.metadata_["digest_items"],
        "digest_date": alert.metadata_["digest_date"],
        "digest_generated_at": alert.metadata_["digest_generated_at"],
        "digest_coverage": "completa",
        "app_url": "https://gerarai.example",
    }
    content = NotificationService()._email_content(alert, payload)
    assert "BN" in content.html
    assert "Abrir mi cartera" in content.html
