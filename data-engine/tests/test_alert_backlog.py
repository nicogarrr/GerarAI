"""Backlog de alertas: severidad editorial, resumen y poda segura.

Auditoría 2026-12-15: 4.661 hechos, 741 reglas (738 automáticas) y 70
crítica/alta con noticias positivas o neutras como «Crítica». Sin
dirección declarada, el titular inequívoco capa la severidad; el
resumen dice si requiere acción y la poda solo archiva baja/info
vieja de familia informativa, nunca una crítica real.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.services.alert_backlog import backlog_summary, is_archive_candidate
from app.services.alert_triage import TriageRow, effective_severity, triage

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)


def _row(row_id: int, headline: str, **kw) -> TriageRow:
    # Empresa distinta por fila: el cupo accionable por empresa (máx. 3)
    # no debe enmascarar la severidad editorial que se está probando.
    base = dict(
        id=row_id, severity="critical", status="open",
        alert_type="tracked_news", title=f"Noticia: {headline}",
        company_id=100 + row_id, ticker=f"T{row_id}", headline=headline,
        source_url=f"https://example.com/{row_id}",
        event_date=NOW - timedelta(hours=3),
        triggered_at=NOW - timedelta(hours=2),
        created_at=NOW - timedelta(hours=2),
    )
    base.update(kw)
    return TriageRow(**base)


def test_positiva_sin_direccion_declarada_no_es_critica():
    rows = triage([
        _row(1, "Brookfield beats estimates and raises guidance"),
        _row(2, "Brookfield sube el dividendo y anuncia recompra de acciones"),
        _row(3, "Analyst upgrades Brookfield, price target raised"),
        # Adversa material: sigue crítica.
        _row(4, "Brookfield misses estimates and cuts guidance"),
        # Mixta: alta hasta confirmar el lado adverso.
        _row(5, "Brookfield beats estimates but cuts guidance"),
        # Neutra: media.
        _row(6, "Brookfield earnings in line with estimates"),
        _row(7, "Brookfield mantiene las previsiones para 2026"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "high"
    assert by_id[2] == "high"
    assert by_id[3] == "high"
    assert by_id[4] == "critical"
    assert by_id[5] == "high"
    assert by_id[6] == "medium"
    assert by_id[7] == "medium"


def test_direccion_declarada_manda_sobre_el_titular():
    rows = triage([
        _row(1, "Brookfield beats estimates", impact_direction="negative"),
        _row(2, "Brookfield cuts guidance", impact_direction="positive"),
    ], NOW)
    by_id = {row.id: row.effective_severity for row in rows}
    assert by_id[1] == "critical"
    assert by_id[2] == "high"


def test_court_relief_and_roundup_are_not_urgent_critical_risks():
    rows = [
        _row(1, "Walmart's Myntra wins court relief", impact_direction="negative"),
        _row(2, "Meta sued over privacy as Coca-Cola faces a suit", impact_direction="negative"),
        _row(3, "Company X is sued by the regulator for accounting fraud", impact_direction="negative"),
    ]
    assert [effective_severity(row, NOW) for row in rows] == ["medium", "high", "critical"]


def _old(row_id: int, days: int, **kw) -> TriageRow:
    at = NOW - timedelta(days=days)
    headline = kw.pop("headline", "Brookfield Corporation update")
    return _row(
        row_id, headline,
        event_date=at, triggered_at=at, created_at=at, **kw,
    )


def test_poda_solo_baja_info_vieja_informativa():
    rows = triage([
        _old(1, 45),                                   # info por edad: archivable
        _old(2, 10),                                   # reciente: no
        _old(3, 45, alert_type="price_below"),         # precio: nunca en bloque
        _old(4, 45, alert_type="thesis_invalidation"),  # tesis: nunca en bloque
        _old(5, 45, status="resolved"),                # ya resuelta
        _old(6, 45, alert_type="valuation_level", severity="high"),
    ], NOW)
    candidates = {row.id for row in rows if is_archive_candidate(row, NOW)}
    assert candidates == {1, 6}
    # La crítica reciente jamás es candidata.
    fresh = triage([_row(9, "Brookfield cuts guidance and warns on profit")], NOW)
    assert fresh[0].effective_severity == "critical"
    assert not is_archive_candidate(fresh[0], NOW)


def test_resumen_que_cambio_y_si_requiere_accion():
    rows = triage([
        _row(1, "Brookfield cuts guidance and warns on profit"),
        _row(2, "Brookfield beats estimates and raises guidance"),
        _old(3, 60),
        _old(4, 60, headline="Brookfield Corporation update",
             source_url="https://example.com/3"),
    ], NOW)
    summary = backlog_summary(rows, NOW)
    assert summary["requires_action"] is True
    assert summary["action_required"] == 2  # crítica + alta
    assert summary["by_severity"]["critical"] == 1
    assert summary["by_severity"]["high"] == 1
    assert summary["archive_candidates"] >= 1
    # Lo viejo baja/info ya no cuenta como abierto (caducado declarado
    # aparte): el abierto más viejo es el de hoy, no el de hace 60 días.
    # Las dos filas viejas comparten titular y URL pero son de empresas
    # distintas (T3/T4): la dedup exige misma empresa, así que son dos
    # hechos caducados, no un hecho con una copia agrupada.
    assert summary["grouped_copies"] == 0
    assert summary["stale_facts"] == 2
    assert summary["oldest_open_days"] == 0
    assert summary["open_facts"] == len(rows) - 2


def test_resumen_sin_accion_cuando_todo_es_viejo():
    rows = triage([_old(1, 60), _old(2, 90, ticker="UNH", company_id=8)], NOW)
    summary = backlog_summary(rows, NOW)
    assert summary["requires_action"] is False
    assert summary["action_required"] == 0


def test_archivo_avanza_tras_las_conservadas_mas_viejas():
    """Las conservadas (precio) no bloquean la ventana de escaneo.

    Antes un solo ``limit`` sobre las más viejas hacía que >limit
    filas nunca archivadas en bloque taparan para siempre a las
    candidatas posteriores: pulsar archivar no drenaba el backlog.
    """
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from app.api.routes.alerts import ArchiveBacklogIn, archive_alert_backlog
    from app.models.entities import Base, ResearchAlert

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"
        for index in range(1005):
            at = now - timedelta(days=90, minutes=index)
            db.add(ResearchAlert(
                alert_type="price_below", severity="high", status="open",
                title=f"Precio bajo el nivel {index}", message="m",
                fingerprint=f"kept-{index}", channels=["in_app"],
                created_at=at, last_triggered_at=at, metadata_={},
            ))
        for index in range(3):
            at = now - timedelta(days=45, minutes=index)
            db.add(ResearchAlert(
                alert_type="tracked_news", severity="critical", status="open",
                title=f"Noticia antigua numero {index} de la empresa",
                message="m", fingerprint=f"old-{index}",
                channels=["in_app"], created_at=at, last_triggered_at=at,
                metadata_={"source_url": f"https://example.com/{index}"},
            ))
        db.commit()

        dry = archive_alert_backlog(
            ArchiveBacklogIn(dry_run=True, limit=2), db=db,
        )
        assert dry["candidates"] == 2
        assert dry["archived"] == 0
        assert dry["scanned"] > 1000

        result = archive_alert_backlog(
            ArchiveBacklogIn(dry_run=False, limit=2), db=db,
        )
        assert result["archived"] == 2
        statuses = db.scalars(
            select(ResearchAlert.status).where(
                ResearchAlert.fingerprint.like("old-%"),
            )
        ).all()
        assert sorted(statuses) == ["open", "resolved", "resolved"]
        kept = db.scalars(
            select(ResearchAlert.status).where(
                ResearchAlert.fingerprint.like("kept-%"),
            )
        ).all()
        assert set(kept) == {"open"}


def test_resumen_desglose_suma_el_total_abierto_sin_reconocidas():
    rows = triage([
        _row(1, "Brookfield cuts guidance and warns on profit"),
        _row(2, "Brookfield beats estimates", status="acknowledged"),
        _old(3, 60),
    ], NOW)
    summary = backlog_summary(rows, NOW)
    # El desglose suma open_facts (lo que cuenta la campana); la
    # reconocida y lo caducado viajan aparte y no inflan severidades.
    assert sum(summary["by_severity"].values()) == summary["open_facts"] == 1
    assert summary["acknowledged_facts"] == 1
    assert summary["stale_facts"] == 1
    assert summary["action_required"] == (
        summary["by_severity"]["critical"] + summary["by_severity"]["high"]
    )


def test_expired_snooze_is_visible_but_not_a_bulk_archive_candidate():
    rows = triage([
        _old(1, 45, status="snoozed", snoozed_until=NOW - timedelta(hours=1)),
        _old(2, 45, status="acknowledged"),
    ], NOW)
    summary = backlog_summary(rows, NOW)
    assert summary["open_facts"] == 1
    assert summary["acknowledged_facts"] == 1
    assert summary["archive_candidates"] == 1
    assert {row.id for row in rows if is_archive_candidate(row, NOW)} == {2}


def test_old_event_does_not_pre_age_a_new_alert_for_archive():
    row = _row(1, "Old announcement in a new alert", severity="info",
               event_date=NOW - timedelta(days=60), triggered_at=None)
    row.effective_severity = "info"
    assert not is_archive_candidate(row, NOW)


def test_resumen_ve_reconocidas_coherente_con_la_poda():
    """La poda archiva open/acknowledged: el resumen debe alimentarse de
    ambas (antes solo status="open" y la rama acknowledged no ejercía)."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.api.routes.alerts import alert_backlog_summary
    from app.models.entities import Base, ResearchAlert

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    at = now - timedelta(days=45)
    with Session(engine) as db:
        db.info["tenant_id"] = "tenant-test"
        for status, fp, title in (
            ("open", "o1", "Noticia abierta vieja"),
            ("acknowledged", "a1", "Noticia reconocida vieja"),
            ("resolved", "r1", "Noticia resuelta vieja"),
        ):
            db.add(ResearchAlert(
                alert_type="tracked_news", severity="info", status=status,
                title=title, message="m", fingerprint=fp, channels=["in_app"],
                created_at=at, last_triggered_at=at, metadata_={},
            ))
        db.commit()
        summary = alert_backlog_summary(db)
    # La abierta vieja en info está caducada: fuera del conteo abierto,
    # declarada aparte y aún archivable junto a la reconocida.
    assert summary["open_facts"] == 0
    assert summary["stale_facts"] == 1
    assert summary["acknowledged_facts"] == 1
    assert summary["archive_candidates"] == 2  # open + acknowledged; nunca resolved
