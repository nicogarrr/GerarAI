"""Frescura y conteos insider/cuellos (auditoría 2026-12-15).

- Cluster fechado por su última compra, no por el inicio de la ventana.
- Feed: frescura del motor (operación y filing) y conteos de señales antes
  de capar; la misma compra CEO no cuenta en grandes compras y en CEO/CFO.
- Cuellos: cada evidencia sale con su fecha.
- Detail de señal en formato es-ES.
"""
from datetime import UTC, date, datetime

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.routes.bottlenecks import list_bottlenecks
from app.core.database import Base
from app.models import NewsEvent, Tenant
from app.services import insider_feed, insider_service
from app.services.bottleneck_service import refresh_signals
from tests.test_insider_feed import _persist
from tests.test_insider_monitor import _cleanup, _db


def _buy(insider, cik, title, day, value=100.0, shares=100.0):
    return {
        "ticker": "ACME",
        "insider": insider,
        "insider_cik": cik,
        "role": f"officer ({title})" if title else "director",
        "officer_title": title,
        "type": "P",
        "acquired_disposed": "A",
        "shares": shares,
        "price": value / shares,
        "value": value,
        "date": f"2026-12-{day:02d}",
        "accession_number": f"acc-{cik}",
        "form": "4",
    }


def test_cluster_se_fecha_por_la_ultima_compra():
    txs = [_buy("A", "1", None, 1), _buy("B", "2", None, 5), _buy("C", "3", None, 10)]
    cluster = [s for s in insider_service.detect_signals(txs) if s["signal"] == "cluster_buy"][0]
    assert cluster["window_start"] == "2026-12-01"
    assert cluster["window_end"] == "2026-12-10"
    assert cluster["date"] == "2026-12-10"
    assert "30 días" in cluster["detail"]


def test_detail_gran_compra_en_formato_es():
    txs = [_buy("DOE JANE", "1", "Chief Executive Officer", 10, value=1_025_400.0, shares=21_250.0)]
    big = [s for s in insider_service.detect_signals(txs) if s["signal"] == "big_buy"][0]
    assert "1.025.400 $" in big["detail"]
    assert "21.250 acc." in big["detail"]
    assert ",025" not in big["detail"]


def test_feed_frescura_y_conteos_del_motor():
    db = _db()
    try:
        _cleanup(db)
        _persist(db)
        feed = insider_feed.build_feed(db, days=3650, side="sell", today=date(2024, 3, 20))
        # Aunque el filtro sea «ventas», la frescura es de toda la ventana.
        assert feed["as_of"] == "2024-03-20"
        assert feed["latest_transaction_date"] is not None
        assert feed["latest_filing_date"] is not None
        assert feed["latest_filing_date"] >= feed["latest_transaction_date"]
        totals = feed["totals"]
        assert totals["clusters_count"] == len(feed["clusters"])
        assert totals["big_buys_count"] == len(feed["big_buys"])
        # Sin duplicar: ninguna compra de CEO/CFO repite una gran compra.
        big = {(s["ticker"], s["insider"], s["date"]) for s in feed["big_buys"]}
        assert not big & {(s["ticker"], s["insider"], s["date"]) for s in feed["c_suite_buys"]}
        assert totals["c_suite_buys_count"] == len(feed["c_suite_buys"])
    finally:
        db.rollback()
        _cleanup(db)
        db.close()


def test_evidencias_de_cuellos_salen_fechadas():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="a"))
        db.commit()
        db.info["tenant_id"] = 1
        for i, text in enumerate(["Chip shortages persist", "Escasez de chips este trimestre"]):
            db.add(NewsEvent(
                title=text, url=f"https://real{i}.example/n",
                date=datetime(2026, 10, 3 + i, tzinfo=UTC),
            ))
        db.commit()
        refresh_signals(db)
        db.commit()
        signal = list_bottlenecks(db).signals[0]
        assert signal.status == "detectado"
        assert signal.evidence
        assert all(item.date is not None for item in signal.evidence)
        assert {item.date.day for item in signal.evidence} <= {3, 4}
    engine.dispose()
