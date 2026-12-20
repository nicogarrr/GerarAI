"""Regresion re-test 20-dic-2026: «desde tu ultima visita» anunciaba 567
datos nuevos incluyendo periodos 2019/2020 (relleno historico ingerido
ahora) y los eventos de la ficha salian duplicados.

Regla general (cualquier empresa): un hecho solo es novedad si el mercado
lo conocio despues de la visita (``filed`` posterior), si su periodo es
reciente, o si revisa un periodo ya conocido. El mismo documento/cifra/
evento repetido cuenta una vez.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Document, FinancialFact, ThesisChange
from app.services.company_changes_service import changes_since
from app.services.timeline_collection import TimelineCollector

SINCE = datetime(2026, 12, 19, tzinfo=UTC)
NOW = datetime(2026, 12, 20, tzinfo=UTC)
INGESTED = NOW - timedelta(hours=1)


def _db() -> tuple[Session, Company]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(
        ticker="AAA", name="AAA", exchange="TEST", currency="USD", sector="x",
        industry="x", company_type="standard", valuation_model="standard_dcf",
    )
    db.add(company)
    db.flush()
    return db, company


def _fact(db, company, metric, period, value, *, filed=None, created_at=INGESTED):
    db.add(FinancialFact(
        company_id=company.id, metric=metric, value=Decimal(value), unit="USD",
        period=period, filed=filed, created_at=created_at,
    ))


def test_historical_backfill_is_not_new_data():
    db, company = _db()
    # Relleno historico ingerido hoy: periodos 2019/2020, filing antiguo o
    # sin fecha de filing. No es novedad desde la ultima visita.
    _fact(db, company, "revenue", "FY2019", "10", filed=date(2020, 2, 1))
    _fact(db, company, "revenue", "FY2020", "12")
    _fact(db, company, "net_income", "2019-12-31:FY", "1", filed=date(2020, 2, 1))
    # Novedad real: periodo reciente y reexpresion publicada tras la visita.
    _fact(db, company, "revenue", "Q3 2026", "30", filed=date(2026, 12, 20))
    _fact(db, company, "net_income", "FY2020", "2", filed=date(2026, 12, 20))
    # La misma cifra exacta por dos fuentes cuenta una vez.
    _fact(db, company, "revenue", "Q3 2026", "30", filed=date(2026, 12, 20))
    db.flush()
    out = changes_since(db, company.id, SINCE, now=NOW)
    assert out["hechos"]["total"] == 2
    assert {(m["metric"], m["n"]) for m in out["hechos"]["por_metrica"]} == {
        ("revenue", 1), ("net_income", 1),
    }
    # El cambio por metrica tampoco lo tapa el relleno ingerido despues.
    by_metric = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by_metric["revenue"]["nuevo"]["periodo"] == "Q3 2026"


def test_revision_of_known_old_period_counts_but_first_seen_old_does_not():
    db, company = _db()
    _fact(db, company, "revenue", "FY2020", "12",
          created_at=SINCE - timedelta(days=10))
    _fact(db, company, "revenue", "FY2020", "13")  # revision conocida
    _fact(db, company, "ebitda", "FY2020", "5")  # primera vez: relleno
    db.flush()
    out = changes_since(db, company.id, SINCE, now=NOW)
    assert out["hechos"]["total"] == 1
    assert out["hechos"]["por_metrica"] == [{"metric": "revenue", "n": 1}]


def test_duplicate_documents_and_thesis_changes_count_once():
    db, company = _db()
    for _ in range(2):
        db.add(Document(
            company_id=company.id, title="10-K anual", source_type="sec_filing",
            source_url="https://sec.example/10k", published_at=INGESTED,
            created_at=INGESTED,
        ))
        db.add(ThesisChange(
            company_id=company.id, summary="Sube el margen",
            impact_direction="positive", requires_review=True,
            created_at=INGESTED,
        ))
    db.flush()
    out = changes_since(db, company.id, SINCE, now=NOW)
    assert out["documentos"]["total"] == 1
    assert len(out["documentos"]["items"]) == 1
    assert len(out["cambios_tesis"]) == 1


def test_timeline_events_dedupe_by_identity_not_by_row():
    collector = TimelineCollector(500)
    collector.append(dict(id="news-1", date="2026-12-19", kind="news",
                          title="Resultados trimestrales", detail="Resumen A",
                          source="fuente-a"))
    collector.append(dict(id="news-2", date="2026-12-19", kind="news",
                          title="  resultados   trimestrales ", detail="Resumen B",
                          source="fuente-b"))
    # Dos operaciones insider del mismo directivo el mismo dia, importes
    # distintos: son dos eventos, no un duplicado.
    collector.append(dict(id="insider-1", date="2026-12-19", kind="insider",
                          title="Una directiva compra acciones",
                          detail="Operación de 10.000 $", source="SEC"))
    collector.append(dict(id="insider-2", date="2026-12-19", kind="insider",
                          title="Una directiva compra acciones",
                          detail="Operación de 25.000 $", source="SEC"))
    result = collector.result()
    assert result.total == 3
    assert [event["id"] for event in result] == ["news-1", "insider-2", "insider-1"] or \
        sorted(event["id"] for event in result) == ["insider-1", "insider-2", "news-1"]
