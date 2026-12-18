"""GET /api/alerts/open-count: campana con severidad discriminada."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine, event, insert
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes import alerts as routes
from app.api.routes.alerts import alert_inbox, list_alerts, open_alerts_count
from app.models.entities import Base, Company, NewsEvent, ResearchAlert


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _alert(db, key, *, severity="medium", status="open", alert_type="price_above",
           snoozed_until=None, metadata=None, company_id=None):
    db.add(ResearchAlert(
        company_id=company_id, alert_type=alert_type, severity=severity,
        title=f"Alerta {key} con titular concreto y verificable",
        message="m", fingerprint=f"fp-{key}",
        channels=["in_app"], status=status, snoozed_until=snoozed_until,
        last_triggered_at=datetime.now(UTC),
        # Crítica/alta solo cuentan como tales con fuente verificable
        # (triaje 2026-12-14); el resto de severidades no la necesita.
        metadata_=metadata or {"source_url": f"https://example.com/{key}"},
    ))


def test_open_count_discrimina_severidad_y_excluye_ruido(db):
    now = datetime.now(UTC)
    _alert(db, "crit", severity="critical")
    _alert(db, "alta", severity="high")
    _alert(db, "media1", severity="medium")
    _alert(db, "media2", severity="medium")
    _alert(db, "rara", severity="desconocida")  # cuenta en info, no crítica
    _alert(db, "caducada", severity="low", status="snoozed",
           snoozed_until=now - timedelta(hours=1))
    # No cuentan: resuelta, reconocida, snooze activo/indefinido, interna.
    _alert(db, "resuelta", severity="critical", status="resolved")
    _alert(db, "reconocida", severity="critical", status="acknowledged")
    _alert(db, "silenciada", severity="critical", status="snoozed",
           snoozed_until=now + timedelta(hours=2))
    _alert(db, "indefinida", severity="critical", status="snoozed")
    _alert(db, "ops", severity="critical", alert_type="queue_stuck")
    _alert(db, "ops2", severity="critical",
           metadata={"audience": "internal_ops"})
    db.commit()

    result = open_alerts_count(db=db)

    assert result.open == 6
    assert result.critical == 1
    assert result.high == 1
    assert result.medium == 2
    assert result.low == 1
    assert result.info == 1


def test_open_count_sin_alertas_es_cero(db):
    result = open_alerts_count(db=db)
    assert result.open == 0
    assert result.critical == 0


def test_open_count_no_hereda_cache_de_otra_bd_con_mismo_tenant(db):
    # La caché de la campana iba solo por tenant: con el mismo
    # «tenant-test» y una BD efimera por test, el conteo fresco del
    # test anterior (open=6) se servia al siguiente con la BD vacia
    # (gate 2026-12-17: 21 fallos). La clave incluye el bind, como
    # la de la proyección, y cada BD cuenta lo suyo sin pisarse.
    _alert(db, "una", severity="high")
    db.commit()
    assert open_alerts_count(db=db).open == 1

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as other:
        other.info["tenant_id"] = "tenant-test"
        assert open_alerts_count(db=other).open == 0

    assert open_alerts_count(db=db).open == 1


@pytest.mark.parametrize("layer", ["bell", "projection"])
def test_background_refresh_stays_on_request_bind_and_tenant(db, monkeypatch, layer):
    tenant = db.info["tenant_id"]
    global_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(global_engine)
    global_sessions = sessionmaker(bind=global_engine)
    with global_sessions(info={"tenant_id": tenant}) as other:
        for i in range(31):
            _alert(other, f"global-{i}")
        other.commit()

    # Unrelated tenant on the same alternate engine must not enter the count.
    with Session(db.get_bind(), info={"tenant_id": "tenant-other"}) as unrelated:
        _alert(unrelated, "unrelated")
        unrelated.commit()
    for i in range(2):
        _alert(db, f"alternate-{i}")
    db.commit()

    monkeypatch.setattr(routes, "SessionLocal", global_sessions)
    pending = []
    clock = [0.0]
    if layer == "bell":
        monkeypatch.setattr(routes, "_OPEN_COUNT_CACHE", routes._SingleFlightTTLCache(
            ttl_s=120.0, clock=lambda: clock[0], spawn=pending.append,
        ))
        read = lambda session: open_alerts_count(db=session).open
    else:
        monkeypatch.setattr(routes, "_projection_spawn", pending.append)
        monkeypatch.setattr(routes, "_PROJECTION_SWR_MIN_COMPUTE_S", -1.0)
        read = lambda session: alert_inbox(db=session).open_count.open

    assert read(db) == 2
    with global_sessions(info={"tenant_id": tenant}) as other:
        assert read(other) == 31
    assert not pending
    _alert(db, "alternate-new")
    db.commit()
    clock[0] += 120.0
    if layer == "projection":
        key = (db.get_bind(), tenant, "open")
        with routes._projection_guard:
            fingerprint, ts, rows, duration, generation = routes._projection_cache[key]
            routes._projection_cache[key] = (fingerprint, ts - 121.0, rows, duration, generation)
    assert [read(db), read(db)] == [2, 2]
    assert len(pending) == 1
    pending.pop()()
    assert read(db) == 3
    assert not pending
    with global_sessions(info={"tenant_id": tenant}) as other:
        assert read(other) == 31
    global_engine.dispose()


def _feed(db, status=None):
    return list_alerts(db=db, ticker=None, status=status, include_snoozed=True, limit=30)


def test_sec_document_query_distinguishes_facts_without_counting_tracking_twice(db):
    base = "https://www.sec.gov/ix?"
    for key, query in [
        ("a", "doc=/Archives/a.htm"),
        ("b", "doc=/Archives/b.htm"),
        ("a-copy", "utm_campaign=filing&doc=%2FArchives%2Fa.htm#summary"),
    ]:
        _alert(db, key, severity="critical", metadata={"source_url": base + query})
    db.commit()

    assert open_alerts_count(db=db).critical == 2
    feed = _feed(db)
    assert len(feed) == 2
    assert any("b.htm" in row.source_url for row in feed)


@pytest.mark.parametrize("state", ["open", "snoozed"])
def test_resolved_copy_cannot_replace_the_open_fact_or_change_badge(db, state):
    source = {"source_url": "https://example.com/event"}
    _alert(db, "active", severity="high", status=state, metadata=source,
           snoozed_until=datetime.now(UTC) - timedelta(minutes=2) if state == "snoozed" else None)
    _alert(db, "closed", severity="critical", status="resolved", metadata=source)
    db.commit()

    assert open_alerts_count(db=db).high == 1
    assert [(row.status, row.severity) for row in _feed(db)] == [("open", "high")]
    assert [row.status for row in _feed(db, "resolved")] == ["resolved"]
    assert db.query(ResearchAlert).filter_by(fingerprint="fp-active").one().status == state


@pytest.mark.parametrize("kind", ["tracked_news", "news_material_update", "news", "news_alert"])
def test_generic_rule_title_is_not_news_evidence_for_badge_or_feed(db, kind):
    _alert(db, "unverified", severity="critical", alert_type=kind)
    _alert(db, "verified", severity="critical", alert_type=kind,
           metadata={"source_url": "https://example.com/report",
                     "event_headline": "Company cuts quarterly guidance"})
    db.commit()

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.critical, counts.high, counts.medium) == (2, 1, 0, 1)
    verified, unverified = _feed(db)
    assert verified.event_headline == "Company cuts quarterly guidance"
    assert unverified.severity == "medium"
    assert unverified.metadata["severity_original"] == "critical"


def test_legacy_embedded_news_headline_is_preserved(db):
    _alert(db, "legacy", severity="critical", alert_type="tracked_news")
    db.flush()
    db.query(ResearchAlert).one().title = "Noticia sobre NVDA: NVIDIA recorta su previsión anual"
    db.commit()
    assert open_alerts_count(db=db).critical == 1
    assert _feed(db)[0].severity == "critical"


def test_paging_and_count_apply_after_dedup_even_across_scan_batches(db):
    # 1.005 copias recientes expulsaban la alerta más antigua del corte
    # de 30 * 20 filas crudas del listado. Ninguna debe ocupar dos huecos.
    for i in range(32):
        _alert(db, f"fact-{i}", severity="high")
    for i in range(1005):
        _alert(db, f"copy-{i}", severity="critical",
               metadata={"source_url": "https://example.com/one-report"})
    _alert(db, "without-headline", severity="critical", alert_type="news")
    _alert(db, "dismissed", severity="critical", status="resolved")
    _alert(db, "ack", severity="critical", status="acknowledged")
    _alert(db, "ops", severity="critical", alert_type="queue_stuck")
    db.commit()

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.critical, counts.high, counts.medium) == (34, 1, 32, 1)
    assert len(_feed(db)) == 30
    first = alert_inbox(db=db, limit=30, offset=0)
    last = alert_inbox(db=db, limit=30, offset=30)
    all_facts = alert_inbox(db=db, limit=50, offset=0, priority_only=False)
    assert first.open_count == last.open_count == all_facts.open_count == counts
    # En prioridad total = hechos abiertos (34); el historial exacto (36)
    # solo se calcula al pedirlo, no en cada carga de la bandeja.
    assert first.total == last.total == 34
    assert all_facts.total == 36
    assert first.priority_only and last.priority_only and not all_facts.priority_only
    assert (len(first.items), len(last.items), len(all_facts.items)) == (30, 3, 36)
    assert first.items[0].metadata["grouped_count"] == 1004
    pending = first.items + last.items
    assert len({item.id for item in pending}) == 33
    assert all(item.status == "open" and item.severity in {"critical", "high"} for item in pending)
    assert [item.id for item in pending] == [item.id for item in all_facts.items[:33]]
    assert not db.new and not db.dirty and not db.deleted


def test_expired_snoozes_are_visible_with_the_open_filter_only(db):
    now = datetime.now(UTC)
    _alert(db, "expired", severity="high", status="snoozed", snoozed_until=now - timedelta(minutes=1))
    _alert(db, "future", severity="high", status="snoozed", snoozed_until=now + timedelta(minutes=5))
    _alert(db, "indefinite", severity="high", status="snoozed")
    _alert(db, "dismissed", severity="critical", status="resolved",
           metadata={"source_url": "https://example.com/expired"})
    db.commit()

    assert [row.status for row in _feed(db, "open")] == ["open"]
    assert [row.status for row in _feed(db, "snoozed")] == ["snoozed", "snoozed"]
    page = alert_inbox(db=db)
    assert page.open_count == open_alerts_count(db=db)
    assert (page.open_count.high, page.total, len(page.items)) == (1, 1, 1)
    assert page.items[0].status == "open"


def test_overshoot_after_acknowledgement_returns_a_real_page_without_hiding_history(db):
    for i in range(3):
        _alert(db, f"pending-{i}", severity="high")
    db.commit()
    before = alert_inbox(db=db, offset=2, limit=2)
    assert (before.open_count.high, before.offset, len(before.items)) == (3, 2, 1)
    db.get(ResearchAlert, before.items[0].id).status = "acknowledged"
    db.commit()
    after = alert_inbox(db=db, offset=2, limit=2)
    assert (after.open_count.high, after.offset, len(after.items)) == (2, 0, 2)
    for item in after.items:
        db.get(ResearchAlert, item.id).status = "resolved"
    db.commit()
    empty = alert_inbox(db=db, offset=2, limit=2)
    assert empty.priority_only and empty.offset == 0
    assert empty.items == [] and empty.total == 0  # 0 abiertas; historial al pedirlo
    history = alert_inbox(db=db, offset=0, limit=5, priority_only=False)
    assert not history.priority_only
    assert history.open_count == empty.open_count == open_alerts_count(db=db)
    assert history.open_count.open == 0
    assert len(history.items) == history.total == 3


def test_priority_expiry_never_promotes_history_or_changes_stored_status(db, monkeypatch):
    from app.api.routes import alerts as routes

    _alert(db, "last", severity="high")
    for i in range(16):
        _alert(db, f"tracking-{i}", severity="medium")
    db.commit()
    assert len(alert_inbox(db=db).items) == 1

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(days=15)

    monkeypatch.setattr(routes, "datetime", Later)
    empty = alert_inbox(db=db, offset=15)
    assert empty.priority_only and empty.offset == 0
    assert empty.items == [] and empty.total == 17
    assert empty.open_count == open_alerts_count(db=db)
    assert empty.open_count.open == empty.open_count.medium == 17
    history = alert_inbox(db=db, offset=15, priority_only=False)
    assert history.offset == 15 and len(history.items) == 2
    assert history.total == 17 and history.open_count == empty.open_count
    assert len(_feed(db)) == 17  # Inicio conserva su muestra.
    assert not db.new and not db.dirty and not db.deleted
    assert db.query(ResearchAlert).filter_by(status="open").count() == 17
    assert db.query(ResearchAlert).filter_by(fingerprint="fp-last").one().severity == "high"


def test_home_sample_and_exact_projection_reuse_relations_without_crossing_tenants(db, monkeypatch):
    from app.api.routes import alerts as routes

    now = datetime.now(UTC)
    company = Company(
        ticker="FIX", name="Ficticia", exchange="NASDAQ", currency="USD",
        company_type="holding", valuation_model="unassigned",
    )
    db.add(company)
    db.flush()
    # 2.100 hechos DISTINTOS de la misma empresa. Compartir
    # news_event_id (o titular-día) ya no son hechos distintos: la
    # identidad de noticia es multi-clave (evento, titular-día y URL,
    # ver alert_triage.dedup_keys) y varias reglas sobre el mismo
    # evento se pliegan en un representante aunque cada copia guarde
    # su source_url. El fixture anterior enlazaba las 2.100 filas al
    # mismo evento y titular esperando 2.100 representantes: la
    # muestra devolvía 1, que es el dedup correcto. Cada hecho trae
    # ahora su evento, titular y URL; la empresa es la relación
    # compartida y los eventos se cargan en un solo IN por lote
    # (sin N+1), que es lo que este test vigila.
    # La dirección va declarada adversa a propósito: sin declararla,
    # NewsEvent nace «neutral» (default del modelo) y el triaje capa
    # toda noticia neutra a medium antes del tope por empresa
    # (alert_triage._direction_cap: neutra como mucho medium, solo
    # el lado adverso no capa). Con el default, las 2.100 filas
    # «high» salían 0 high / 2.100 medium y el tope de tres
    # accionables por empresa que este test vigila ni se ejercía.
    events = [
        NewsEvent(
            company_id=company.id, title=f"Ficticia publica su informe {i}",
            source="SEC", url=f"https://example.test/filing-{i}",
            date=now, metadata_={}, impact_direction="negative",
        )
        for i in range(2100)
    ]
    db.add_all(events)
    db.flush()
    db.execute(insert(ResearchAlert), [
        {
            "tenant_id": "tenant-test", "company_id": company.id, "alert_type": "tracked_news",
            "severity": "high", "status": "open",
            "title": f"Ficticia publica su informe {i}", "message": "m",
            "fingerprint": f"fact-{i}", "channels": ["in_app"], "last_triggered_at": now,
            "metadata_": {"news_event_id": events[i].id,
                          "source_url": f"https://example.test/{i}"},
        }
        for i in range(2100)
    ])
    db.commit()

    db.info["tenant_id"] = "tenant-other"
    _alert(db, "another-account", severity="critical")
    db.commit()
    db.info["tenant_id"] = "tenant-test"

    statements, sizes = [], []
    original = routes._triage_rows

    def record(batch, *args):
        sizes.append(len(batch))
        return original(batch, *args)

    monkeypatch.setattr(routes, "_triage_rows", record)
    event.listen(db.bind, "before_cursor_execute", lambda *args: statements.append(args[2]))

    sample = list_alerts(db=db, limit=3)
    assert len(sample) == 3
    assert sizes == [200]
    # Peso en cartera (ranking previo al corte), muestra, empresa,
    # noticias (un IN), peso para ordenar la página y entregas.
    assert len(statements) == 6

    statements.clear()
    badge = open_alerts_count(db=db)
    # Triaje: máximo tres accionables por empresa; el resto de hechos
    # sigue abierto como medium (no se oculta ni se resuelve).
    assert badge.open == 2100
    assert (badge.high, badge.medium) == (3, 2097)
    # Huella de la proyección, proyección, empresa y noticias (un IN).
    assert len(statements) == 4

    statements.clear()
    # Tras el tope, la segunda página de prioritarias vuelve a la única disponible.
    priority = alert_inbox(db=db, offset=15, limit=15)
    assert priority.open_count == badge
    assert priority.priority_only and priority.offset == 0
    assert priority.total == 2100 and len(priority.items) == 3
    assert all(item.severity == "high" for item in priority.items)
    # Huella (copia de la campana), peso, hidratación de la página,
    # empresa, noticias de la página y entregas.
    assert len(statements) == 6

    statements.clear()
    # En el historial sí se puede páginar, sin perder los hechos reclasificados.
    page = alert_inbox(db=db, offset=15, limit=15, priority_only=False)
    assert page.open_count == badge
    assert not page.priority_only and page.offset == 15
    assert page.total == 2100
    assert len(page.items) == 15
    assert all(item.severity == "medium" for item in page.items)
    # Proyeccion exacta (filas, empresa y noticias en un IN), peso,
    # hidratación de la página, noticias de la página (la caché de
    # relaciónes se acota a 2.000 y no retiene los 2.100 eventos) y
    # entregas. La empresa sí se reutiliza de la proyección.
    assert len(statements) == 7


def test_home_sample_ranks_actual_alerts_ahead_of_automatic_opportunities(db, monkeypatch):
    from app.api.routes import alerts as routes

    now = datetime.now(UTC)
    # Los dos pendientes son anteriores al lote y tienen la misma prioridad
    # guardada o menor. Uno es una regla explícita; otro, un silencio vencido.
    _alert(db, "explicit", severity="critical", alert_type="valuation_level",
           metadata={"alert_rule_id": 45, "source_url": "https://example.test/explicit"})
    _alert(db, "expired-first", severity="high", status="snoozed", alert_type="thesis_watch",
           snoozed_until=now - timedelta(minutes=1))
    batch_time = datetime.now(UTC)
    db.execute(insert(ResearchAlert), [
        {
            "tenant_id": "tenant-test",
            "alert_type": ("dca_level", "valuation_level", "screen_new_matches", "DAILY_DIGEST")[i % 4],
            "severity": "critical", "status": "open", "title": f"Oportunidad automática {i}",
            "message": "m", "fingerprint": f"auto-{i}", "channels": ["in_app"],
            "last_triggered_at": batch_time,
            "metadata_": {"source_url": f"https://example.test/auto/{i}"},
        }
        for i in range(2001)
    ])
    db.commit()

    counts = open_alerts_count(db=db)
    # El DAILY_DIGEST del lote se pliega a su edición vigente (500 -> 1,
    # estado periódico): el total ya no es el historial de envíos.
    assert (counts.open, counts.critical, counts.high, counts.medium) == (1504, 1, 1, 1502)
    expected = alert_inbox(db=db, limit=3)
    assert [item.alert_type for item in expected.items] == ["valuation_level", "thesis_watch"]

    batches = []
    original = routes._triage_rows

    def record(batch, *args):
        batches.append(len(batch))
        return original(batch, *args)

    monkeypatch.setattr(routes, "_triage_rows", record)
    preview = list_alerts(db=db, limit=3)
    assert [item.id for item in preview[:2]] == [item.id for item in expected.items]
    assert [item.severity for item in preview] == ["critical", "high", "medium"]
    assert preview[1].status == "open"
    assert batches == [200]
    assert db.query(ResearchAlert).filter_by(status="snoozed").count() == 1
    assert not db.new and not db.dirty and not db.deleted


def _price_alert(db, key, *, kind="price_above", title="FIX: price_above > 150,00",
                 company_id=None, **metadata):
    db.add(ResearchAlert(
        company_id=company_id, alert_type=kind, severity="high", status="open",
        title=title, message="m", fingerprint=f"price-{key}", channels=["in_app"],
        last_triggered_at=datetime.now(UTC), metadata_=metadata,
    ))


@pytest.mark.parametrize("with_url", [False, True])
def test_price_rules_keep_direction_and_group_only_copies_of_one_observation(db, with_url):
    common = {"kind": "price_change_percent", "latest_date": "2026-12-14", "basis": "close"}
    source = {"source_url": "https://example.test/quote/FIX"} if with_url else {}
    for key, rule, op, value, prices in [
        ("up", 1, ">", 5, [20, 19]),
        ("copy", 1, ">", 5, [20, 19]),
        ("down", 2, "<", -5, [21, 20]),
        ("next", 1, ">", 5, [22, 21]),
    ]:
        _price_alert(db, key, kind="price_change", title=f"FIX: price_change {op} {value},0000",
                     alert_rule_id=rule, condition={"operator": op, "value": value},
                     observation={**common, "price_ids": prices}, **source)
    db.commit()

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.high) == (3, 3)
    page = alert_inbox(db=db)
    assert page.open_count == counts and page.total == len(page.items) == 3
    assert {row.id for row in page.items} == {row.id for row in _feed(db)}
    assert {tuple(row.metadata["observation"]["price_ids"]): row.metadata.get("grouped_count", 0)
            for row in page.items} == {(20, 19): 1, (21, 20): 0, (22, 21): 0}
    assert db.query(ResearchAlert).count() == 4
    assert not db.new and not db.dirty and not db.deleted


def test_price_rule_key_keeps_edits_source_and_tenant_scope(db):
    companies = [Company(ticker=t, name=t, exchange="NASDAQ", currency="USD",
                         company_type="holding", valuation_model="unassigned") for t in ("FIX", "OTH")]
    db.add_all(companies)
    db.flush()
    a, b = [company.id for company in companies]

    def emit(key, company=a, rule=1, op=">", value="150.001", source="market_price_id"):
        ticker = "FIX" if company == a else "OTH"
        _price_alert(db, key, company_id=company, title=f"{ticker}: price_above {op} ≈150,00",
                     alert_rule_id=rule, condition={"operator": op, "value": value},
                     observation={"kind": "market_price", source: 10, "date": "2026-12-14"})

    emit("first")
    emit("inclusive", op=">=")
    emit("rounded", value="150.002")
    emit("separate-rule", rule=2)
    emit("position", source="position_id")
    emit("company", company=b)
    db.commit()
    db.info["tenant_id"] = "tenant-other"
    emit("foreign")
    db.commit()
    assert open_alerts_count(db=db).open == 1
    db.info["tenant_id"] = "tenant-test"

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.high, counts.medium) == (6, 4, 2)
    history = alert_inbox(db=db, priority_only=False)
    assert history.total == len(history.items) == 6
    assert all("grouped_count" not in row.metadata for row in history.items)
    assert len(_feed(db)) == 6


@pytest.mark.parametrize("rule_id,price_id", [(None, 5), (True, 5), (3, None), (3, [5])])
def test_price_rule_missing_identity_never_guesses_from_title_or_quote_url(db, rule_id, price_id):
    for key in ("first", "second"):
        rule = {"alert_rule_id": rule_id} if rule_id is not None else {}
        _price_alert(db, key, **rule, source_url="https://example.test/quote/FIX",
                     condition={"operator": ">", "value": 150},
                     observation={"kind": "market_price", "market_price_id": price_id, "date": "2026-12-14"})
    db.commit()
    assert open_alerts_count(db=db).open == len(_feed(db)) == 2


def test_legacy_price_rows_without_source_cannot_match_by_normalized_title(db):
    _price_alert(db, "strict", title="FIX: price_below < 150,00", kind="price_below")
    _price_alert(db, "inclusive", title="FIX: price_below <= 150,00", kind="price_below")
    db.commit()
    assert open_alerts_count(db=db).open == len(_feed(db)) == 2


def test_home_sample_generic_criticals_do_not_evict_actionable_with_source(db):
    # 250 críticas genéricas de noticia sin titular/fuente llenaban el
    # recorte de la muestra de Inicio y expulsaban la alta con evidencia
    # que sí encabeza la bandeja: Inicio enseñaba genéricas sin titular.
    now = datetime.now(UTC)
    db.execute(insert(ResearchAlert), [
        {
            "tenant_id": "tenant-test", "alert_type": "tracked_news",
            "severity": "critical", "status": "open",
            "title": "Revisión necesaria: cambio de tesis", "message": "m",
            "fingerprint": f"generic-{i}", "channels": ["in_app"],
            "last_triggered_at": now, "metadata_": {},
        }
        for i in range(250)
    ])
    _alert(db, "con-fuente", severity="high", alert_type="tracked_news",
           metadata={"source_url": "https://example.test/noticia",
                     "headline": "La empresa publica resultados mejores de lo previsto"})
    db.commit()

    preview = list_alerts(db=db, limit=3)
    assert preview[0].severity == "high"
    assert preview[0].source_url == "https://example.test/noticia"
    # La bandeja prioritaria y la muestra coinciden en la primera fila.
    assert alert_inbox(db=db, limit=3).items[0].id == preview[0].id


def test_home_sample_thesis_high_without_headline_does_not_evict_or_count(db):
    # 250 invalidaciones de tesis «altas» sin titular (con enlace, que
    # no acredita el hecho) llenaban el recorte de Inicio y contaban
    # por revisar, mientras Inicio las enseñaba sin titular y no
    # accionables. Ni cuentan alta ni expulsan a la accionable real.
    now = datetime.now(UTC)
    db.execute(insert(ResearchAlert), [
        {
            "tenant_id": "tenant-test", "alert_type": "thesis_invalidation",
            "severity": "high", "status": "open",
            "title": "Invalidación de tesis por cambio material", "message": "m",
            "fingerprint": f"tesis-sin-titular-{i}", "channels": ["in_app"],
            "last_triggered_at": now,
            "metadata_": {"source_url": "https://example.test/fuente"},
        }
        for i in range(250)
    ])
    _alert(db, "con-titular", severity="high", alert_type="tracked_news",
           metadata={"source_url": "https://example.test/noticia",
                     "headline": "La empresa publica resultados mejores de lo previsto"})
    db.commit()

    preview = list_alerts(db=db, limit=3)
    inbox = alert_inbox(db=db, limit=3)
    assert preview[0].id == inbox.items[0].id
    assert preview[0].severity == "high"
    assert inbox.open_count.high == 1
    assert inbox.open_count.critical == 0


def test_inbox_search_filters_whole_inbox_without_shrinking_badge(db):
    # Buscar un ticker filtraba solo la página ya cargada: un aviso
    # del valor en otra página no aparecía y el «sin coincidencias»
    # era falso. La búsqueda en servidor recorre toda la bandeja
    # antes de páginar, sin encoger total ni campana globales.
    companies = [Company(ticker=t, name=t, exchange="NASDAQ", currency="USD",
                         company_type="holding", valuation_model="unassigned")
                 for t in ("AAPL", "NVDA")]
    db.add_all(companies)
    db.flush()
    aapl, nvda = [company.id for company in companies]
    # Orden vigente de la bandeja: severidad, peso en cartera y
    # recencia (id descendente como desempate). Sin posiciones, a
    # igual severidad manda lo más reciente: NVDA se crea ANTES que
    # las AAPL para que su accionable viva de verdad fuera de la
    # primera página. Creándolo después encabezaba la página
    # ([NVDA, AAPL]) y la búsqueda ya no probaba que recorre toda
    # la bandeja, solo la página cargada.
    _alert(db, "nvda-alta", severity="high", company_id=nvda)
    _alert(db, "nvda-media", severity="medium", company_id=nvda)
    _alert(db, "nvda-reconocida", severity="high", status="acknowledged",
           company_id=nvda)
    for i in range(3):
        _alert(db, f"aapl-{i}", severity="high", company_id=aapl)
    db.commit()

    # Primera página sin buscar: solo AAPL (el NVDA accionable vive
    # fuera de ella con limit=2).
    first = alert_inbox(db=db, limit=2, offset=0)
    assert [item.ticker for item in first.items] == ["AAPL", "AAPL"]
    assert first.query is None and first.filtered_total is None

    found = alert_inbox(db=db, limit=2, offset=0, q="nvd")
    assert found.query == "NVD"
    assert found.filtered_total == 1
    assert [item.ticker for item in found.items] == ["NVDA"]
    # Globales intactos: 5 abiertas (3 AAPL + alta y media NVDA).
    assert found.open_count == first.open_count
    assert found.total == first.total == 5

    history = alert_inbox(db=db, limit=15, offset=0, priority_only=False, q="NVDA")
    assert history.filtered_total == 3
    assert {item.ticker for item in history.items} == {"NVDA"}
    assert history.open_count == first.open_count

    none = alert_inbox(db=db, limit=15, offset=0, q="ZZZZ")
    assert none.filtered_total == 0 and none.items == []
    assert none.open_count == first.open_count


def test_inbox_stale_projection_backfills_page_and_totals_cohere(db, monkeypatch):
    # Bandeja KO: totales de la copia SWR fechada y filas hidratadas de la
    # BD viva. Si un representante se resolvio tras la copia, la página
    # llegaba corta frente a su total y el cliente rechazaba la bandeja
    # entera. Ahora se rellena con el siguiente y los totales descuentan
    # el desaparecido: página, total y campana cuadran en la misma lectura.
    import app.api.routes.alerts as alerts_routes

    company = Company(ticker="GENX", name="GENX", exchange="NASDAQ",
                      currency="USD", company_type="holding",
                      valuation_model="unassigned")
    db.add(company)
    db.flush()
    for i in range(3):
        _alert(db, f"genx-{i}", severity="high", company_id=company.id)
    db.commit()

    real_projection = alerts_routes._compute_alert_projection

    resolved_once = []

    def stale_projection(session, statement, now, *, cache_scope=None):
        representatives, companies, events = real_projection(session, statement, now)
        if not resolved_once:
            # Tras la copia, la primera accionable se resuelve en la BD viva.
            # La que encabeza la bandeja (misma severidad, la más reciente).
            first = max(representatives, key=lambda row: row.id)
            row = session.get(ResearchAlert, first.id)
            row.status = "resolved"
            session.commit()
            resolved_once.append(first.id)
        return representatives, companies, events, {"as_of": now, "stale": True}

    monkeypatch.setattr(alerts_routes, "_alert_projection_meta", stale_projection)

    page = alert_inbox(db=db, limit=2, offset=0)
    assert len(page.items) == 2
    assert page.total == 2
    assert page.open_count.open == 2
    assert page.open_count.high == 2
    assert page.stale is True

    # El buscador sigue la misma lectura: total filtrado coherente.
    db.get(ResearchAlert, resolved_once[0]).status = "open"
    db.commit()
    resolved_once.clear()
    found = alert_inbox(db=db, limit=2, offset=0, q="GENX")
    assert len(found.items) == 2
    assert found.filtered_total == 2
    assert found.total == 2
    assert found.open_count.open == 2


@pytest.mark.parametrize("query", [None, "GENX"])
@pytest.mark.parametrize("count,missing,requested_offset,expected_offset", [
    (3, 1, 2, 0),      # The only row on the old last page disappears.
    (5, 3, 4, 0),      # Backfill finds two more missing rows and must rewind again.
    (3, 3, 2, 0),      # Nothing remains after every page is inspected.
    (5, 1, 4, 2),      # Rewind only as far as the nearest still valid page.
])
def test_inbox_stale_last_page_rewinds_with_consistent_counts(
    db, monkeypatch, query, count, missing, requested_offset, expected_offset,
):
    import app.api.routes.alerts as routes

    company_ids = set()
    for i in range(count):
        company = Company(ticker=f"GENX{i}", name=f"Fixture GENX{i}", exchange="NASDAQ",
                          currency="USD", company_type="holding", valuation_model="unassigned")
        db.add(company)
        db.flush()
        company_ids.add(company.id)
        _alert(db, f"tail-{i}", severity="high", company_id=company.id)
    if query:
        # The global badge must keep unrelated alerts even when the search is empty.
        other = Company(ticker="OTHER", name="Other fixture", exchange="NASDAQ",
                        currency="USD", company_type="holding", valuation_model="unassigned")
        db.add(other)
        db.flush()
        _alert(db, "other-company", severity="high", company_id=other.id)
    db.commit()
    surviving_ids = []

    def stale_projection(session, statement, now, *, cache_scope=None):
        representatives, companies, events = routes._compute_alert_projection(session, statement, now)
        matching = routes._ordered_inbox(
            [row for row in representatives if row.company_id in company_ids], now, None,
        )
        assert len(matching) == count and all(row.effective_severity == "high" for row in matching)
        surviving_ids.extend(row.id for row in matching[:-missing])
        # A different writer resolved these after the served copy was built.
        for representative in matching[-missing:]:
            session.get(ResearchAlert, representative.id).status = "resolved"
        session.commit()
        return representatives, companies, events, {"as_of": now, "stale": True}

    monkeypatch.setattr(routes, "_alert_projection_meta", stale_projection)
    page = alert_inbox(db=db, limit=2, offset=requested_offset, q=query)
    assert page.query == query
    assert page.offset == expected_offset
    assert page.limit == 2
    assert [item.id for item in page.items] == surviving_ids[expected_offset:expected_offset + 2]
    assert page.total == page.open_count.open == page.open_count.high == count - missing + bool(query)
    assert page.filtered_total == (count - missing if query else None)
    assert page.stale and page.as_of is not None
