"""Resultados BME/CNMV: identidad de evidencia, cita exacta, calendario honesto.

Fixture real: el HTML OIR ya capturado de la CNMV (cnmv_oir_results.html).
Los titulares de calendario son ejemplos con el formato oficial de la OIR
(categoría + titular del emisor), etiquetados como tales; ninguna fecha
se da por real.
"""

from datetime import UTC, datetime
from pathlib import Path

from app.services.cnmv_results_evidence import (
    calendar_entries,
    classify,
    dedup_evidence,
    evidence_identity,
    should_reopen,
    to_evidence,
)
from app.services.connectors.cnmv import parse_oir_results

FIXTURE = Path(__file__).parent / "fixtures" / "cnmv_oir_results.html"
NOW = datetime(2026, 9, 23, 12, 0, tzinfo=UTC)


def _filing(**over):
    base = {
        "entity_name": "VISCOFAN, S.A.",
        "nif": "A-31065501",
        "category": "Información financiera",
        "title": "Viscofan publica los resultados del tercer trimestre de 2026",
        "document_url": "https://www.cnmv.es/webservices/verdocumento/ver?t=ejemplo",
        "registration_number": "43001",
        "published_at": "2026-09-22T18:01:00+02:00",
    }
    return {**base, **over}


def test_real_fixture_becomes_citable_evidence():
    filings = parse_oir_results(FIXTURE.read_text(encoding="utf-8"))
    evidence = [to_evidence(f, now=NOW) for f in filings]
    assert all(e is not None for e in evidence)
    first = evidence[0]
    assert first["evidence_id"] == "cnmv:A31065501:42848"
    assert first["ticker"] == "VIS"  # emisor revisado en cnmv_mapping
    assert "recompra de 14 a 18 de septiembre" in first["cita_exacta"]
    assert first["document_url"].startswith("https://www.cnmv.es/")
    assert "CNMV" in first["attribution"]
    assert first["kind"] == "otro"  # recompra, no resultados
    assert first["stale"] is False


def test_classification_spanish_official_categories():
    assert classify(_filing()) == "resultados"
    assert classify(_filing(
        title="Calendario de publicación de resultados: 12 de febrero de 2027",
    )) == "calendario_resultados"
    assert classify(_filing(
        category="Programas de recompra de acciones, estabilización y autocartera",
        title="Operaciones de recompra de 14 a 18 de septiembre",
    )) == "otro"


def test_calendar_only_from_explicit_announced_date():
    entries = calendar_entries([
        _filing(title="La sociedad publicará los resultados anuales el 12 de febrero de 2027"),
        _filing(registration_number="43002",
                title="Calendario: presentación de resultados 27/02/2027"),
        _filing(registration_number="43003",
                title="Calendario de publicación de resultados del ejercicio"),  # sin fecha
        _filing(registration_number="43004"),  # resultados ya publicados, no calendario
    ], now=NOW)
    assert [(e["ticker"], e["event_date"]) for e in entries] == [
        ("VIS", "2027-02-12"), ("VIS", "2027-02-27"),
    ]
    assert all(e["confirmed"] is True and e["session"] is None for e in entries)
    assert all(e["source"] == "cnmv_oir" and e["cita_exacta"] for e in entries)


def test_unreviewed_issuer_never_guessed_and_no_calendar_entry():
    filing = _filing(nif="A-00000000", entity_name="EMISORA NO REVISADA, S.A.",
                     title="Publicará los resultados el 12 de febrero de 2027")
    evidence = to_evidence(filing, now=NOW)
    assert evidence["ticker"] is None and evidence["isin"] is None
    assert calendar_entries([filing], now=NOW) == []


def test_fail_closed_without_anchor_or_date():
    assert evidence_identity(_filing(registration_number=None,
                                     document_url="https://example.com/doc")) is None
    assert to_evidence(_filing(registration_number=None,
                               document_url="https://example.com/doc"), now=NOW) is None
    assert to_evidence(_filing(published_at="no-es-fecha"), now=NOW) is None
    assert to_evidence(_filing(title="  "), now=NOW) is None
    # Sin número de registro, la URL oficial CNMV sí ancla la identidad.
    anchored = evidence_identity(_filing(registration_number=None))
    assert anchored.startswith("cnmv:A31065501:url-")


def test_dedup_by_evidence_identity_not_similarity():
    a = to_evidence(_filing(), now=NOW)
    same = to_evidence(_filing(
        document_url="https://www.cnmv.es/webservices/verdocumento/ver?t=otro-enlace",
    ), now=NOW)
    other = to_evidence(_filing(registration_number="43099"), now=NOW)
    deduped = dedup_evidence([a, same, other])
    assert [e["evidence_id"] for e in deduped] == [
        "cnmv:A31065501:43001", "cnmv:A31065501:43099",
    ]
    assert deduped[0]["tambien_en"][0]["url"].endswith("otro-enlace")


def test_thesis_alert_reopens_only_with_new_evidence():
    evidence = to_evidence(_filing(), now=NOW)
    assert should_reopen([], evidence) is True
    assert should_reopen(["cnmv:A31065501:43001"], evidence) is False
    assert should_reopen(["cnmv:A31065501:99999"], evidence) is True
    assert should_reopen([], {}) is False


def test_freshness_is_visible_and_stale_flagged():
    old = to_evidence(_filing(), now=datetime(2026, 10, 1, tzinfo=UTC))
    assert old["stale"] is True and old["age_hours"] > 72
