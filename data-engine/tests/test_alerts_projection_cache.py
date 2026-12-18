"""Proyección abierta cacheada: singleflight + huella de pertenencia.

Producción 2026-12-15: ~38.000 alertas visibles triadas en Python en cada
carga de la bandeja prioritaria (11 s en vacío, 105 s bajo contención); la
campana ya cacheaba su conteo, pero no compartía el cálculo con la bandeja.
La copia en memoria solo se sirve si la huella (count/max/sum de id del
mismo statement) no ha cambiado: cualquier alta/ack/snooze fuerza recálculo
en la siguiente lectura, y las lecturas concurrentes comparten un cálculo.
"""
from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import alerts as routes
from app.api.routes.alerts import alert_inbox
from app.models.entities import Base, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        # Tenant único por test: las cachés en proceso son del módulo.
        session.info["tenant_id"] = f"tenant-cache-{uuid4().hex[:8]}"
        yield session


def _alert(db, key, *, severity="medium", status="open"):
    db.add(ResearchAlert(
        company_id=None, alert_type="price_above", severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-cache-{key}-{uuid4().hex[:6]}",
        channels=["in_app"], status=status,
        last_triggered_at=datetime.now(UTC),
        metadata_={"source_url": f"https://example.com/{key}"},
    ))


def _counting(monkeypatch):
    calls = []
    original = routes._compute_alert_projection

    def counting(db_, statement, now):
        calls.append(1)
        return original(db_, statement, now)

    monkeypatch.setattr(routes, "_compute_alert_projection", counting)
    return calls


def test_second_load_serves_cache_without_retriaging(db, monkeypatch):
    for i in range(5):
        _alert(db, f"hit-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    first = alert_inbox(db=db)
    second = alert_inbox(db=db)
    assert first.open_count == second.open_count
    assert first.open_count.open == 5
    assert len(second.items) == 5
    assert len(calls) == 1


def test_membership_change_invalidates_via_fingerprint(db):
    _alert(db, "uno")
    _alert(db, "dos")
    db.commit()
    assert alert_inbox(db=db).open_count.open == 2
    # Ack directo en BD (sin pasar por la ruta): la huella lo ve igual.
    row = db.query(ResearchAlert).filter(
        ResearchAlert.title.like("Alerta uno%")).one()
    row.status = "acknowledged"
    db.commit()
    assert alert_inbox(db=db).open_count.open == 1
    _alert(db, "tres")
    db.commit()
    assert alert_inbox(db=db).open_count.open == 2


def test_concurrent_cold_loads_compute_once(monkeypatch, tmp_path):
    # Una sola BD compartida entre hilos (SQLite en memoria es por conexión).
    engine = create_engine(
        f"sqlite:///{tmp_path}/alerts-cache.db",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(engine)
    tenant = f"tenant-cache-{uuid4().hex[:8]}"
    db = Session(engine)
    db.info["tenant_id"] = tenant
    for i in range(3):
        _alert(db, f"cold-{i}", severity="high")
    db.commit()
    calls = []
    original = routes._compute_alert_projection
    gate = threading.Event()

    def slow(db_, statement, now):
        calls.append(1)
        gate.wait(timeout=5)
        return original(db_, statement, now)

    monkeypatch.setattr(routes, "_compute_alert_projection", slow)
    results = []

    def load():
        with Session(engine) as session:
            session.info["tenant_id"] = tenant
            results.append(alert_inbox(db=session).open_count.open)

    threads = [threading.Thread(target=load) for _ in range(6)]
    for thread in threads:
        thread.start()
    # Dar tiempo a que las seis cargas lleguen a la proyección en frío.
    threading.Event().wait(0.5)
    gate.set()
    for thread in threads:
        thread.join(timeout=10)
    assert results == [3] * 6
    assert len(calls) == 1


def test_other_tenant_never_reads_cached_projection(db, monkeypatch):
    _alert(db, "propia")
    db.commit()
    calls = _counting(monkeypatch)
    assert alert_inbox(db=db).open_count.open == 1
    # Otro tenant sobre el mismo bind: otra clave, recalcula con su scope;
    # nunca hereda la copia del primero.
    db.info["tenant_id"] = f"tenant-otro-{uuid4().hex[:8]}"
    alert_inbox(db=db)
    assert len(calls) == 2


def _expensive(monkeypatch):
    """Toda proyección cuenta como cara: el SWR fechado se activa.

    La cadencia mínima de refresco se anula para que estos tests
    observen el refresco inmediato; la cadencia y la ventana de
    frescura tienen su propio test con las constantes reales.
    """
    monkeypatch.setattr(routes, "_PROJECTION_SWR_MIN_COMPUTE_S", -1.0)
    monkeypatch.setattr(routes, "_PROJECTION_REFRESH_MIN_S", 0.0)
    spawned = []
    monkeypatch.setattr(routes, "_projection_spawn", spawned.append)
    return spawned


def _age_projection(db, seconds):
    """Envejece la copia cacheada de este tenant sin tocar su huella."""
    with routes._projection_guard:
        for key, entry in list(routes._projection_cache.items()):
            if key[1] == db.info["tenant_id"]:
                routes._projection_cache[key] = (
                    entry[0], entry[1] - seconds, entry[2], entry[3], entry[4],
                )


def test_expensive_projection_serves_dated_copy_under_churn(db, monkeypatch):
    for i in range(3):
        _alert(db, f"swr-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    spawned = _expensive(monkeypatch)

    first = alert_inbox(db=db)
    assert first.stale is False and first.as_of is not None
    assert first.open_count.open == 3

    # Churn de worker: con la huella exacta esta lectura re-triaba las
    # 51.685 abiertas en la request (~11-15 s en producción).
    _alert(db, "swr-nueva", severity="high")
    db.commit()
    second = alert_inbox(db=db)
    # La copia tiene segundos: se sirve vigente aunque la huella se
    # haya movido por churn (antes stale=True permanente en /alerts,
    # «actualizando…» sin fin) y el refresco va en fondo.
    assert second.stale is False
    assert second.as_of == first.as_of
    assert second.open_count.open == 3
    assert len(calls) == 1
    assert len(spawned) == 1

    spawned[0]()
    third = alert_inbox(db=db)
    assert third.stale is False
    assert third.open_count.open == 4
    assert third.as_of >= first.as_of
    assert len(calls) == 2


def test_expensive_backlog_projection_refreshes_in_background(db, monkeypatch):
    """El alcance "backlog" también se refresca: no queda congelado.

    Regresión: el refresco en fondo solo conocía "open" y volvía sin
    recalcular, pero la rama SWR servía la copia cara de "backlog" en
    cada lectura. Con >5.000 representantes (o >1,5 s de triaje) el
    resumen de backlog quedaba fijado en la primera proyección hasta
    reiniciar el proceso, aunque la huella cambiara.
    """
    from app.api.routes.alerts import alert_backlog_summary

    for i in range(3):
        _alert(db, f"backlog-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    spawned = _expensive(monkeypatch)

    first = alert_backlog_summary(db=db)
    assert first["open_facts"] == 3

    _alert(db, "backlog-nueva", severity="high")
    db.commit()
    second = alert_backlog_summary(db=db)
    # Copia fechada inmediata, sin re-triar en la request...
    assert second["open_facts"] == 3
    assert len(calls) == 1
    assert len(spawned) == 1

    # ...y el refresco en fondo sí recalcula el alcance backlog.
    spawned[0]()
    third = alert_backlog_summary(db=db)
    assert third["open_facts"] == 4
    assert len(calls) == 2


def test_user_action_reflected_in_dated_copy_without_retriage(db, monkeypatch):
    from app.api.routes.alerts import action_alert
    from app.schemas import ResearchAlertAction

    for i in range(3):
        _alert(db, f"ack-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    _expensive(monkeypatch)

    first = alert_inbox(db=db)
    target = first.items[0].id
    action_alert(target, ResearchAlertAction(action="acknowledge"), db=db)

    second = alert_inbox(db=db)
    # La reconocida no resucita en la copia y nadie pagó otro triaje.
    # La copia es joven y ya refleja la acción: vigente, con su fecha.
    assert second.open_count.open == 2
    assert target not in [item.id for item in second.items]
    assert second.stale is False
    assert second.as_of == first.as_of
    assert len(calls) == 1


@pytest.mark.parametrize("action", ["acknowledge", "resolve", "snooze"])
def test_action_on_another_copy_removes_cached_representative(db, monkeypatch, action):
    from datetime import timedelta

    from app.schemas import ResearchAlertAction

    _alert(db, "otro", severity="high")
    _alert(db, "hecho", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    spawned = _expensive(monkeypatch)

    first = alert_inbox(db=db)
    assert first.open_count.high == 2

    # Inicio (muestra fresca) ya enseña una copia más reciente del hecho,
    # mientras la bandeja cara aún tiene el representante anterior.
    _alert(db, "hecho", severity="high")
    db.commit()
    latest = routes.list_alerts(status="open", limit=2, db=db)
    target = latest[0].id
    assert target not in {item.id for item in first.items}
    assert latest[0].metadata["grouped_count"] == 1
    until = datetime.now(UTC) + timedelta(days=1) if action == "snooze" else None
    routes.action_alert(
        target, ResearchAlertAction(action=action, snoozed_until=until), db=db,
    )

    page = alert_inbox(db=db)
    assert not page.stale and page.as_of == first.as_of
    assert [item.id for item in page.items] == [latest[1].id]
    assert page.open_count.high == page.total == 1
    assert routes.open_alerts_count(db=db) == page.open_count
    assert len(calls) == len(spawned) == 1
    spawned[0]()
    fresh = alert_inbox(db=db)
    assert not fresh.stale
    assert fresh.open_count == page.open_count


def test_failed_projection_refresh_keeps_dated_copy_and_backs_off(db, monkeypatch):
    _alert(db, "fallo", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    spawned = _expensive(monkeypatch)

    def broken_session(_bind):
        raise RuntimeError("motor caído")

    monkeypatch.setattr(routes, "_alerts_refresh_session", broken_session)
    first = alert_inbox(db=db)
    _alert(db, "fallo-nueva", severity="high")
    db.commit()
    # Copia joven: vigente mientras el refresco en fondo lo intenta.
    assert alert_inbox(db=db).stale is False
    spawned[0]()
    again = alert_inbox(db=db)
    assert again.as_of == first.as_of
    assert again.open_count.open == 1
    assert len(spawned) == 1
    assert len(calls) == 1
    # Si el refresco sigue fallando y la copia supera la ventana de
    # frescura, se declara fechada (stale) y el backoff impide
    # relanzar el triaje en cada lectura.
    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=routes._PROJECTION_FRESH_S + 60)

    # Advance the reader's wall clock, not the timestamp of the cached copy.
    # Leave the monotonic retry clock alone: no retry has yet become due.
    monkeypatch.setattr(routes, "datetime", Later)
    aged = alert_inbox(db=db)
    assert aged.stale is True
    assert aged.as_of == first.as_of
    assert len(spawned) == 1


def test_projection_of_thousands_of_facts_counts_as_expensive():
    """~2.211 hechos abiertos: copia SWR, no re-triaje en la request.

    Inicio lee el resumen con presupuesto auxiliar de 2 s; una
    proyección de miles de hechos que en caliente triaba en <1,5 s se
    quedaba «barata», cada churn la re-triaba en la request y bajo
    contención Inicio recibía backlog=null («sin alertas» con la
    bandeja llena). Entrada: (huella, ts, representantes, compute_s,
    generación).
    """
    representatives = [object()] * 2211
    assert routes._projection_expensive((None, 0.0, representatives, 0.1, 0))
    assert routes._projection_expensive((None, 0.0, [object()], 0.6, 0))
    assert not routes._projection_expensive((None, 0.0, [object()], 0.1, 0))


def test_cheap_projection_stays_exact_and_dated(db):
    _alert(db, "barata", severity="high")
    db.commit()
    page = alert_inbox(db=db)
    assert page.stale is False
    assert page.as_of is not None


def test_store_projection_rejects_stale_generation_atomically():
    """Una accion del usuario durante el refresco no resucita en la copia.

    La generacion se comprueba y la copia se guarda bajo el mismo guard;
    con la generacion movida, _store_projection no escribe nada.
    """
    key = (object(), f"tenant-gen-{uuid4().hex[:8]}", "open")
    assert routes._store_projection(key, ("fp",), 1.0, ["vieja"], 2.0, 0)
    with routes._projection_guard:
        routes._projection_generations[key] = 1
    assert not routes._store_projection(key, ("fp2",), 2.0, ["resucitada"], 2.0, 0)
    assert routes._projection_cache[key][2] == ["vieja"]
    assert routes._store_projection(key, ("fp2",), 2.0, ["nueva"], 2.0, 1)
    assert routes._projection_cache[key][2] == ["nueva"]


def test_fresh_window_and_refresh_cadence_under_constant_churn(db, monkeypatch):
    """Churn constante no deja la bandeja «actualizando…» para siempre.

    Con las constantes reales: una copia joven con la huella movida se
    sirve vigente y NO relanza el triaje entero en cada lectura; al
    superar la cadencia mínima se refresca en fondo una vez y la
    copia nueva ya incluye el churn.
    """
    for i in range(3):
        _alert(db, f"cadencia-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    monkeypatch.setattr(routes, "_PROJECTION_SWR_MIN_COMPUTE_S", -1.0)
    spawned = []
    monkeypatch.setattr(routes, "_projection_spawn", spawned.append)

    first = alert_inbox(db=db)
    assert first.stale is False and first.open_count.open == 3

    _alert(db, "cadencia-nueva", severity="high")
    db.commit()
    young = alert_inbox(db=db)
    assert young.stale is False
    assert young.open_count.open == 3
    assert spawned == []

    # Pasada la cadencia mínima (pero dentro de la ventana de
    # frescura) la siguiente lectura refresca en fondo una sola vez.
    _age_projection(db, routes._PROJECTION_REFRESH_MIN_S + 1)
    due = alert_inbox(db=db)
    assert due.stale is False
    assert len(spawned) == 1
    spawned[0]()
    fresh = alert_inbox(db=db)
    assert fresh.stale is False
    assert fresh.open_count.open == 4
    assert len(calls) == 2


def test_user_action_reflected_in_backlog_copy_without_retriage(db, monkeypatch):
    """El resumen de backlog no resucita lo ya reconocido/descartado.

    La acción solo actualizaba la copia «open»: la campana y la bandeja
    bajaban al instante, pero el resumen de backlog (Inicio y panel
    «Qué cambió», sin fecha declarada) seguía contando el hecho como
    abierto y por revisar hasta que la cadencia de refresco convergía.
    """
    from app.api.routes.alerts import action_alert, alert_backlog_summary
    from app.schemas import ResearchAlertAction

    for i in range(3):
        _alert(db, f"backlog-ack-{i}", severity="high")
    db.commit()
    calls = _counting(monkeypatch)
    _expensive(monkeypatch)

    first = alert_backlog_summary(db=db)
    assert first["open_facts"] == 3
    assert first["action_required"] == 3
    assert first["acknowledged_facts"] == 0
    ids = [item.id for item in alert_inbox(db=db).items]
    assert len(calls) == 2

    action_alert(ids[0], ResearchAlertAction(action="acknowledge"), db=db)
    second = alert_backlog_summary(db=db)
    assert second["open_facts"] == 2
    assert second["action_required"] == 2
    assert second["acknowledged_facts"] == 1
    assert second["by_severity"]["high"] == 2

    action_alert(ids[1], ResearchAlertAction(action="resolve"), db=db)
    third = alert_backlog_summary(db=db)
    assert third["open_facts"] == 1
    assert third["action_required"] == 1
    assert third["acknowledged_facts"] == 1
    # Todo salió de las copias quirúrgicas, sin pagar otro triaje.
    assert len(calls) == 2


def test_bulk_archive_reflected_in_copies_without_retriage(db, monkeypatch):
    """Archivar en bloque también baja bandeja y resumen al instante.

    La poda solo invalidaba la caché de la campana: las copias caras de
    bandeja y backlog seguían contando los archivados como abiertos
    (y como candidatos a archivar otra vez) hasta el refresco.
    """
    from app.api.routes.alerts import (
        ArchiveBacklogIn,
        alert_backlog_summary,
        archive_alert_backlog,
    )

    old = datetime.now(UTC) - timedelta(days=45)
    for i in range(3):
        db.add(ResearchAlert(
            company_id=None, alert_type="news", severity="low",
            title=f"Noticia antigua verificable número {i} del sector",
            message="m", fingerprint=f"fp-archive-{i}-{uuid4().hex[:6]}",
            channels=["in_app"], status="open",
            last_triggered_at=old, created_at=old,
            metadata_={"source_url": f"https://example.com/vieja-{i}"},
        ))
    db.commit()
    calls = _counting(monkeypatch)
    _expensive(monkeypatch)

    first = alert_backlog_summary(db=db)
    # Viejas en baja: caducadas fuera del conteo abierto, archivales.
    assert first["open_facts"] == 0
    assert first["stale_facts"] == 3
    assert first["archive_candidates"] == 3
    assert alert_inbox(db=db).open_count.open == 0
    assert len(calls) == 2

    result = archive_alert_backlog(ArchiveBacklogIn(dry_run=False), db=db)
    assert result["archived"] == 3

    second = alert_backlog_summary(db=db)
    assert second["open_facts"] == 0
    assert second["stale_facts"] == 0
    assert second["archive_candidates"] == 0
    assert alert_inbox(db=db).open_count.open == 0
    assert len(calls) == 2
