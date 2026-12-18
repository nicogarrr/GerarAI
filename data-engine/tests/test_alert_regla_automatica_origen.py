"""Origen de la regla: automática no es «regla explícita del usuario».

Re-test 2026-12-18 (producción 308a2adc, nota 4,2): Inicio decía 3 de
prioridad alta frente a campana 74 crítica/alta, 2.211 abiertos y 734
reglas, con críticas de opinión/listas ajenas. Inicio/campana/bandeja
ya comparten el conteo canónico en main; el hueco restante era el
triaje: ``user_rule`` era «tiene alert_rule_id», sin mirar el origen,
así que las reglas automáticas (la mayoría de las 734) heredaban las
exenciones de la regla explícita del usuario: su ruido baja/info
nunca caducaba del conteo abierto y una crítica automática sin lado
adverso confirmado no se capaba. Ahora manda el origen real de la
regla (``_rule_origin``, el mismo de la lista y la pausa en bloque),
con sello ``rule_source`` en la alerta por si la regla se borra. La
regla propia y la heredada sin origen conservan su protección, y
precio/tesis siguen protegidos por tipo.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import alert_inbox, open_alerts_count
from app.models.entities import AlertRule, Base, Company, ResearchAlert
from app.services.alert_backlog import is_archive_candidate
from app.services.alert_triage import TriageRow


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker):
    company = Company(
        ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
        company_type="holding", valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    return company


def _rule(db, company, *, source, rule_type="news", severity="low"):
    metadata = {"source": source} if source else {}
    rule = AlertRule(
        company_id=company.id, name=f"Regla {company.ticker} {rule_type}",
        rule_type=rule_type, condition={}, target={}, severity=severity,
        channels=["in_app"], active=True, metadata_=metadata,
    )
    db.add(rule)
    db.flush()
    return rule


def _alert(db, key, company, *, alert_type="tracked_news", severity="low",
           days_ago=0, metadata=None, headline=None):
    at = datetime.now(UTC) - timedelta(days=days_ago)
    meta = {"source_url": f"https://example.com/{key}"}
    if headline:
        meta["headline"] = headline
    meta.update(metadata or {})
    db.add(ResearchAlert(
        company_id=company.id, alert_type=alert_type, severity=severity,
        title=headline or f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}", channels=["in_app"],
        status="open", last_triggered_at=at, metadata_=meta,
    ))


def test_ruido_viejo_de_regla_automatica_caduca_y_el_propio_no(db):
    # Automática: noticia baja de hace 45 días, fuera del conteo abierto.
    auto = _company(db, "AUTO")
    auto_rule = _rule(db, auto, source="thesis_watch")
    _alert(db, "auto-vieja", auto, days_ago=45,
           metadata={"alert_rule_id": auto_rule.id},
           headline="AUTO anuncia un seminario para inversores")
    # Propia: la misma noticia vieja en baja sigue contando; la resuelve
    # el usuario, no la caducidad automática.
    mine = _company(db, "MINE")
    mine_rule = _rule(db, mine, source="user")
    _alert(db, "mia-vieja", mine, days_ago=45,
           metadata={"alert_rule_id": mine_rule.id},
           headline="MINE anuncia un seminario para inversores")
    # Heredada sin origen: no se degrada por adivinación.
    legacy = _company(db, "LEGA")
    legacy_rule = _rule(db, legacy, source=None)
    _alert(db, "heredada-vieja", legacy, days_ago=45,
           metadata={"alert_rule_id": legacy_rule.id},
           headline="LEGA anuncia un seminario para inversores")
    # Regla borrada con sello automático: también caduca.
    gone = _company(db, "GONE")
    _alert(db, "borrada-vieja", gone, days_ago=45,
           metadata={"alert_rule_id": 999999, "rule_source": "thesis_watch"},
           headline="GONE anuncia un seminario para inversores")
    db.commit()

    inbox = alert_inbox(db=db)
    count = open_alerts_count(db=db)
    # Campana, bandeja e Inicio leen este mismo conteo: un solo número.
    assert inbox.open_count.open == count.open == 2
    assert inbox.total == count.open
    assert count.low == 2
    assert count.critical == count.high == 0


def test_critica_automatica_exige_adverso_y_la_real_se_conserva(db):
    # Opinión de regla automática guardada como crítica: baja, nunca
    # encabeza la bandeja ni alimenta la campana.
    opin = _company(db, "OPIN")
    opin_rule = _rule(db, opin, source="news_watch", severity="critical")
    _alert(db, "opinion", opin, severity="critical",
           metadata={"alert_rule_id": opin_rule.id,
                     "impact_direction": "negative"},
           headline="Opinion: OPIN is overvalued after its earnings run")
    # Material sin lado adverso confirmado: alta como mucho.
    neut = _company(db, "NEUT")
    neut_rule = _rule(db, neut, source="news_watch", severity="critical")
    _alert(db, "sin-adverso", neut, severity="critical",
           metadata={"alert_rule_id": neut_rule.id},
           headline="NEUT anuncia un contrato plurianual con un cliente industrial")
    # Precio de regla propia: crítica real, se conserva.
    mine = _company(db, "MINE")
    mine_rule = _rule(db, mine, source="user", rule_type="price_below",
                      severity="critical")
    _alert(db, "precio-propio", mine, alert_type="price_below",
           severity="critical", metadata={"alert_rule_id": mine_rule.id},
           headline="MINE cruza tu precio de aviso a la baja")
    # Invalidación de tesis automática con hecho adverso duro: crítica.
    thes = _company(db, "THES")
    thes_rule = _rule(db, thes, source="thesis_watch",
                      rule_type="thesis_invalidation", severity="critical")
    _alert(db, "tesis-rota", thes, alert_type="thesis_invalidation",
           severity="critical",
           metadata={"alert_rule_id": thes_rule.id,
                     "impact_direction": "negative"},
           headline="THES cuts guidance and warns on profit")
    db.commit()

    count = open_alerts_count(db=db)
    # La opinión editorial automática queda fuera del conteo abierto
    # (ruido editorial heredado, #10474): ni baja ni campana.
    assert count.open == 3
    assert count.critical == 2  # precio propio + tesis adversa
    assert count.high == 1      # material sin adverso confirmado
    assert count.low == 0
    assert count.critical + count.high == 3  # lo que numera la campana


def test_regla_propia_nunca_se_archiva_en_bloque():
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    at = now - timedelta(days=45)
    base = dict(
        id=1, severity="low", status="open", alert_type="tracked_news",
        title="Noticia vieja en baja", company_id=1, ticker="AUTO",
        triggered_at=at, created_at=at, effective_severity="low",
    )
    assert is_archive_candidate(TriageRow(**base), now)
    assert not is_archive_candidate(TriageRow(**base, user_rule=True), now)
