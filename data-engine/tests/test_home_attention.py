"""The inbox is grounded in unresolved thesis reviews, never price moves."""
from datetime import UTC, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, NewsEvent, Position, ResearchReview, ThesisChange, WatchItem
from app.services.home_attention_service import pending_thesis_changes


def test_attention_tenant_status_membership_and_deduplication():
    engine = create_engine("sqlite://")
    # NewsEvent va en el esquema aunque la fixture no lo siembre: el puente
    # review -> evento se resuelve ahora en una sola consulta con JOIN.
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as db:
        company = Company(id=1, ticker="ASTS", name="AST", exchange="NASDAQ", company_type="equity", valuation_model="dcf")
        other = Company(id=2, ticker="OTHER", name="Other", exchange="NASDAQ", company_type="equity", valuation_model="dcf")
        db.add_all([company, other, WatchItem(tenant_id=1, symbol="ASTS")])
        db.add_all([
            ThesisChange(id=i, tenant_id=tenant, company_id=cid, summary=f"Change {i}", created_at=datetime(2026, 10, i, tzinfo=UTC))
            for i, tenant, cid in [(1,1,1),(2,1,1),(3,1,2),(4,2,1),(5,1,1)]
        ])
        db.add_all([
            ResearchReview(tenant_id=tenant, company_id=cid, thesis_change_id=change, status=status, review_type="thesis", title="Review")
            for tenant, cid, change, status in [(1,1,1,"open"),(1,1,1,"in_progress"),(1,1,2,"resolved"),(1,2,3,"open"),(2,1,4,"open"),(2,1,5,"open")]
        ])
        db.flush()
        db.info["tenant_id"] = 1
        rows = pending_thesis_changes(db)
        assert [r["id"] for r in rows] == [1]  # no duplicates, resolved, unfollowed or cross-tenant
        assert rows[0]["symbol"] == "ASTS"
        db.add(Position(tenant_id=1, company_id=2, quantity=2))
        db.flush()
        assert [r["id"] for r in pending_thesis_changes(db)] == [3, 1]
        assert [r["id"] for r in pending_thesis_changes(db, limit=1)] == [3]
        for position in db.query(Position).all():
            position.quantity = 0
        db.flush()
        assert [r["id"] for r in pending_thesis_changes(db)] == [1]
    engine.dispose()


def test_attention_summary_uses_cached_headline_translation():
    """La tarjeta de Inicio no mezcla plantilla ES con titular crudo EN cuando
    el evento origen ya tiene traducción cacheada (auditoría 29-oct-2026)."""
    from app.models import NewsEvent
    from app.services.news_headline_translation import fingerprint

    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    headline = "META One Big Reason Meta Stock Could Be a Winner Through 2030"
    translated = "Una gran razón por la que Meta podría ser ganadora hasta 2030"
    with Session(engine) as db:
        db.add(Company(id=1, ticker="META", name="Meta", exchange="NASDAQ", company_type="equity", valuation_model="dcf"))
        db.add(WatchItem(tenant_id=1, symbol="META"))
        db.add(NewsEvent(
            id=1, tenant_id=1, company_id=1, title=headline, source="manual",
            metadata_={"headline_translation": {
                "fingerprint": fingerprint(headline), "status": "translated", "text": translated}},
        ))
        db.add(ThesisChange(
            id=10, tenant_id=1, company_id=1,
            summary=f"Noticia material que requiere revisión de la tesis: {headline}. Refuerza la tesis.",
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        ))
        db.add(ResearchReview(
            tenant_id=1, company_id=1, thesis_change_id=10, news_event_id=1,
            status="open", review_type="thesis", title="Review",
        ))
        db.flush()
        db.info["tenant_id"] = 1
        row = pending_thesis_changes(db)[0]
        assert translated in row["summary"]
        assert headline not in row["summary"]
    engine.dispose()


def test_attention_summary_untouched_without_translation_or_verbatim_match():
    """Sin traducción cacheada válida, o si el titular no aparece verbatim en
    el summary, el texto se devuelve tal cual: nunca se reescribe."""
    from app.models import NewsEvent
    from app.services.news_headline_translation import fingerprint

    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    headline = "AST SpaceMobile Announces Third Quarter 2026 Results Date"
    with Session(engine) as db:
        db.add(Company(id=1, ticker="ASTS", name="AST", exchange="NASDAQ", company_type="equity", valuation_model="dcf"))
        db.add(WatchItem(tenant_id=1, symbol="ASTS"))
        # Sin traducción cacheada.
        db.add(NewsEvent(id=1, tenant_id=1, company_id=1, title=headline, source="manual", metadata_={}))
        # Traducción cacheada, pero el summary del cambio no incrusta el titular.
        db.add(NewsEvent(
            id=2, tenant_id=1, company_id=1, title=headline, source="manual",
            metadata_={"headline_translation": {
                "fingerprint": fingerprint(headline), "status": "translated", "text": "AST anuncia la fecha de resultados"}},
        ))
        summary_plain = f"Noticia material que requiere revisión de la tesis: {headline}. Dato nuevo."
        summary_other = "La evidencia automática clasificó la afirmación como contradictoria."
        db.add(ThesisChange(id=10, tenant_id=1, company_id=1, summary=summary_plain, created_at=datetime(2026, 10, 1, tzinfo=UTC)))
        db.add(ThesisChange(id=11, tenant_id=1, company_id=1, summary=summary_other, created_at=datetime(2026, 10, 2, tzinfo=UTC)))
        db.add(ResearchReview(tenant_id=1, company_id=1, thesis_change_id=10, news_event_id=1, status="open", review_type="thesis", title="R1"))
        db.add(ResearchReview(tenant_id=1, company_id=1, thesis_change_id=11, news_event_id=2, status="open", review_type="thesis", title="R2"))
        db.flush()
        db.info["tenant_id"] = 1
        rows = {row["id"]: row["summary"] for row in pending_thesis_changes(db)}
        assert rows[10] == summary_plain
        assert rows[11] == summary_other
    engine.dispose()


def _translated_setup(db, *, event_tenant: int, translated: str):
    from app.models import NewsEvent
    from app.services.news_headline_translation import fingerprint

    headline = "Meta Stock Could Be a Winner Through 2030"
    db.add(Company(id=1, ticker="META", name="Meta", exchange="NASDAQ", company_type="equity", valuation_model="dcf"))
    db.add(WatchItem(tenant_id=1, symbol="META"))
    db.add(NewsEvent(
        id=1, tenant_id=event_tenant, company_id=1, title=headline, source="manual",
        metadata_={"headline_translation": {"fingerprint": fingerprint(headline), "status": "translated", "text": translated}},
    ))
    db.add(ThesisChange(id=10, tenant_id=1, company_id=1, created_at=datetime(2026, 10, 1, tzinfo=UTC),
                        summary=f"Noticia material que requiere revisión de la tesis: {headline}. Refuerza la tesis."))
    db.add(ResearchReview(tenant_id=1, company_id=1, thesis_change_id=10, news_event_id=1,
                          status="open", review_type="thesis", title="Review"))
    db.flush()
    db.info["tenant_id"] = 1


def _engine():
    from app.models import NewsEvent

    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    return engine


def test_attention_never_reads_another_tenants_news_event():
    """Auditoría #2955: el NewsEvent origen se lee con filtro de tenant."""
    engine = _engine()
    with Session(engine) as db:
        _translated_setup(db, event_tenant=2, translated="Traducción de otro tenant")
        summary = pending_thesis_changes(db)[0]["summary"]
        assert "otro tenant" not in summary
    engine.dispose()


def test_attention_translation_with_final_period_does_not_double_it():
    engine = _engine()
    with Session(engine) as db:
        _translated_setup(db, event_tenant=1, translated="Meta podría ganar hasta 2030.")
        summary = pending_thesis_changes(db)[0]["summary"]
        assert "hasta 2030. Refuerza" in summary and ".." not in summary
    engine.dispose()


def _seed_many(db, rows):
    """rows: (change_id, company_id, score, day[, impact_direction])."""
    db.add_all([
        Company(id=1, ticker="ASTS", name="AST", exchange="NASDAQ", company_type="equity", valuation_model="dcf"),
        Company(id=2, ticker="NVDA", name="Nvidia", exchange="NASDAQ", company_type="equity", valuation_model="dcf"),
        WatchItem(tenant_id=1, symbol="ASTS"),
        WatchItem(tenant_id=1, symbol="NVDA"),
    ])
    for row in rows:
        cid, company, score, day = row[:4]
        direction = row[4] if len(row) > 4 else "neutral"
        db.add(ThesisChange(id=cid, tenant_id=1, company_id=company, summary=f"C{cid}",
                            materiality_score=score, impact_direction=direction,
                            created_at=datetime(2026, 10, day, tzinfo=UTC)))
        db.add(ResearchReview(tenant_id=1, company_id=company, thesis_change_id=cid,
                              status="open", review_type="thesis", title="R"))
    db.flush()
    db.info["tenant_id"] = 1


def test_attention_per_company_one_item_with_count_and_severity_order():
    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as db:
        # ASTS: 3 cambios (el mas severo es el 2, no el mas reciente); NVDA: 1 de 9
        # negativo (critical solo lo es con direccion negativa).
        _seed_many(db, [(1, 1, 7, 1), (2, 1, 8, 2), (3, 1, 6, 3), (4, 2, 9, 1, "negative")])
        rows = pending_thesis_changes(db, per_company=True)
        assert [r["id"] for r in rows] == [4, 2]  # severidad desc; uno por empresa
        assert [(r["symbol"], r["count"], r["score"], r["severity"]) for r in rows] == [
            ("NVDA", 1, 9, "critical"), ("ASTS", 3, 8, "high")]
        # A igualdad de severidad gana el mas reciente.
        db.query(ThesisChange).filter(ThesisChange.id == 3).update({"materiality_score": 8})
        db.flush()
        assert [r["id"] for r in pending_thesis_changes(db, per_company=True) if r["symbol"] == "ASTS"] == [3]
        # El orden sigue el score, no la etiqueta: un 9 positivo encabeza y
        # la tarjeta lo etiqueta «high» (no «critical»), como la bandeja.
        db.query(ThesisChange).filter(ThesisChange.id == 4).update({"impact_direction": "positive"})
        db.flush()
        rows = pending_thesis_changes(db, per_company=True)
        assert [(r["symbol"], r["score"], r["severity"]) for r in rows] == [
            ("NVDA", 9, "high"), ("ASTS", 8, "high")]
        # Sin per_company se mantiene el comportamiento antiguo (todos los cambios).
        assert len(pending_thesis_changes(db)) == 4
        assert pending_thesis_changes(db)[0]["count"] == 1
        assert len(pending_thesis_changes(db, per_company=True, limit=1)) == 1
    engine.dispose()


def test_severity_label_thresholds():
    from app.services.home_attention_service import severity_label

    # Sin direccion negativa (o sin direccion) 9-10 es high, nunca critical.
    assert [severity_label(s) for s in (None, 6, 7, 8, 9, 10)] == ["medium", "medium", "medium", "high", "high", "high"]
    assert [severity_label(s, "negative") for s in (8, 9, 10)] == ["high", "critical", "critical"]
    assert [severity_label(9, d) for d in ("positive", "mixed", "neutral")] == ["high", "high", "high"]


def test_severity_label_matches_review_priority_rule():
    """La tarjeta de Inicio y la bandeja de revision etiquetan igual el mismo cambio.

    La prioridad de ResearchReview/ResearchAlert (ReviewAlertService._severity)
    es critical solo con materialidad >=9 y direccion negativa; la tarjeta
    recalculaba sin la direccion y un 9-10 positivo salia «critical» en Inicio
    y «high» en la bandeja y el aviso (medido en main)."""
    from app.services.home_attention_service import severity_label
    from app.services.review_alert_service import _severity

    for score in (5, 6, 7, 8, 9, 10):
        for direction in ("negative", "positive", "mixed", "neutral"):
            review_priority = _severity(score, direction == "negative")
            card = severity_label(score, direction)
            # La tarjeta no usa «low» (suelo medium): se exige igualdad en
            # todo el rango que puede llegar a la bandeja de revision.
            if review_priority != "low":
                assert card == review_priority, (score, direction, review_priority, card)


def test_attention_per_company_tie_on_severity_orders_companies_by_recency():
    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as db:
        # Misma severidad (8) en ambas empresas: NVDA (dia 5) antes que ASTS (dia 2),
        # aunque el id de ASTS sea mayor.
        _seed_many(db, [(1, 2, 8, 5), (2, 1, 8, 2)])
        assert [r["symbol"] for r in pending_thesis_changes(db, per_company=True)] == ["NVDA", "ASTS"]
        # Y a igual severidad y fecha, desempata el id mayor primero.
        db.query(ThesisChange).filter(ThesisChange.id == 2).update({"created_at": datetime(2026, 10, 5, tzinfo=UTC)})
        db.flush()
        assert [r["id"] for r in pending_thesis_changes(db, per_company=True)] == [2, 1]
    engine.dispose()


def test_attention_per_company_flood_does_not_hide_other_companies():
    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    with Session(engine) as db:
        # ASTS inunda con 605 cambios recientes; NVDA tiene 1 antiguo (dia 1) y mas severo.
        rows = [(i, 1, 6 + i % 2, 2 + i % 20) for i in range(1, 606)] + [(1000, 2, 9, 1)]
        _seed_many(db, rows)
        # Sin agrupar, el corte de 100 solo veria ASTS (el comportamiento que motivo el PR).
        assert {r["symbol"] for r in pending_thesis_changes(db)} == {"ASTS"}
        grouped = pending_thesis_changes(db, per_company=True)
        assert [(r["symbol"], r["count"]) for r in grouped] == [("NVDA", 1), ("ASTS", 605)]
    engine.dispose()


def test_attention_per_company_count_is_bounded_by_the_scan_limit(monkeypatch):
    import app.services.home_attention_service as svc

    engine = create_engine("sqlite://")
    tables = [Company.__table__, Position.__table__, ResearchReview.__table__, ThesisChange.__table__, WatchItem.__table__, NewsEvent.__table__]
    Base.metadata.create_all(engine, tables=tables)
    monkeypatch.setattr(svc, "_COLLAPSE_SCAN_LIMIT", 10)
    with Session(engine) as db:
        _seed_many(db, [(i, 1, 7, 1 + i % 25) for i in range(1, 31)])
        # Limite documentado: el contador solo ve las filas leidas.
        assert pending_thesis_changes(db, per_company=True)[0]["count"] == 10
    engine.dispose()
