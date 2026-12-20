"""Ruido caducado: fuera de la proyección abierta, dentro del historial.

Re-test 2026-12-20 (producción 848cf3ac): 1.922 hechos abiertos, 47
crítica/alta y cálculo de bandeja lento. La caducidad solo actuaba al
contar: la proyección cargaba y triaba también el ruido informativo
baja/info de más de 30 días que el conteo iba a descartar, la copia
caducada de un hecho podía representarlo frente a su copia fresca
(stale_noise se calculaba tras agrupar) y familias informativas como
thesis_watch/regulatory nunca caducaban ni eran archivables. La poda
sigue siendo archivar con motivo (historial), nunca borrar; precio,
tesis y regla propia/heredada quedan protegidos.
"""

from datetime import UTC, datetime, timedelta

from app.services.alert_backlog import is_archive_candidate
from app.services.alert_triage import TriageRow, is_stale_noise, triage

NOW = datetime(2026, 12, 20, 22, 0, tzinfo=UTC)


def _row(row_id, *, days_ago=0, **overrides):
    at = NOW - timedelta(days=days_ago)
    base = dict(
        id=row_id, severity="low", status="open",
        alert_type="tracked_news", title=f"Aviso {row_id}",
        company_id=7, ticker="ACME",
        headline=f"La empresa anuncia un hecho concreto numero {row_id}",
        source_url=f"https://example.com/{row_id}",
        triggered_at=at, created_at=at,
    )
    base.update(overrides)
    return TriageRow(**base)


def test_copia_caducada_no_representa_al_hecho_fresco():
    url = "https://example.com/mismo-hecho"
    rows = triage([
        # Copia vieja en baja (caducada) y copia fresca en info del
        # mismo documento: manda la fresca aunque su severidad sea
        # menor; la caducada viaja como copia agrupada declarada.
        _row(1, days_ago=45, severity="low", source_url=url),
        _row(2, days_ago=1, severity="info", source_url=url),
    ], NOW)
    assert len(rows) == 1
    assert rows[0].id == 2
    assert rows[0].grouped_count == 1
    assert rows[0].stale_noise is False


def test_familias_informativas_que_nunca_caducaban():
    for alert_type in ("thesis_watch", "regulatory", "cnmv_oir"):
        row = _row(1, days_ago=45, alert_type=alert_type)
        row.effective_severity = "low"
        assert is_stale_noise(row, NOW), alert_type
        assert is_archive_candidate(row, NOW), alert_type
    # Reciente en baja sigue contando: caduca por edad, no por familia.
    fresh = _row(2, days_ago=5, alert_type="thesis_watch")
    fresh.effective_severity = "low"
    assert not is_stale_noise(fresh, NOW)
    assert not is_archive_candidate(fresh, NOW)


def test_tesis_y_precio_variantes_nunca_caducan_ni_se_archivan():
    for alert_type in ("thesis_invalidation_filing", "price_below"):
        row = _row(1, days_ago=90, alert_type=alert_type)
        row.effective_severity = "info"
        assert not is_stale_noise(row, NOW), alert_type
        assert not is_archive_candidate(row, NOW), alert_type


def test_proyeccion_abierta_no_carga_caducados_seguros_pero_historial_si():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes.alerts import (
        _visible_alerts,
        alert_inbox,
        open_alerts_count,
    )
    from app.models.entities import Base, ResearchAlert

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"

        def add(key, alert_type, severity, days_ago, metadata=None):
            at = now - timedelta(days=days_ago)
            alert = ResearchAlert(
                alert_type=alert_type, severity=severity, status="open",
                title=f"Aviso {key}", message="m", fingerprint=key,
                channels=["in_app"], created_at=at, last_triggered_at=at,
                metadata_=metadata or {},
            )
            db.add(alert)
            db.flush()
            return alert.id

        fresh = add("fresh", "tracked_news", "critical", 0, {
            "headline": "Acme cuts guidance and warns on profit",
            "source_url": "https://example.com/fresh",
        })
        stale = add("stale", "tracked_news", "low", 45, {
            "headline": "La empresa anuncia un seminario para inversores",
            "source_url": "https://example.com/stale",
        })
        # Con regla originaria sin resolver: origen heredado protegido,
        # el prefiltrado SQL no lo toca y decide el triaje.
        inherited = add("inherited", "tracked_news", "low", 45, {
            "alert_rule_id": 999,
            "headline": "Aviso viejo de una regla heredada sin origen",
            "source_url": "https://example.com/inherited",
        })
        # Precio viejo en baja: condición viva, nunca caduca solo.
        price = add("price", "price_below", "low", 45)
        db.commit()

        projected = {
            alert.id for alert in db.scalars(_visible_alerts(
                db, now, status="open", exclude_stale_noise=True)).all()
        }
        assert projected == {fresh, inherited, price}
        assert stale not in projected

        count = open_alerts_count(db=db)
        assert (count.open, count.critical, count.low) == (3, 1, 2)

        page = alert_inbox(db=db, limit=15, offset=0, priority_only=True)
        assert page.open_count == count
        assert [item.id for item in page.items] == [fresh]

        # El historial conserva lo caducado, marcado como tal.
        history = alert_inbox(db=db, limit=15, offset=0, priority_only=False)
        assert history.total == 4
        by_id = {item.id: item for item in history.items}
        assert by_id[stale].metadata.get("stale_noise") is True


def test_proyeccion_de_miles_de_hechos_es_cara_para_swr():
    from app.api.routes import alerts as routes

    # 1.922 hechos del re-test: copia fechada y refresco en fondo,
    # no re-triaje síncrono en la request con cada churn.
    assert routes._projection_expensive(
        (None, 0.0, [object()] * 1922, 0.1, 0))
    assert not routes._projection_expensive(
        (None, 0.0, [object()] * 10, 0.1, 0))
