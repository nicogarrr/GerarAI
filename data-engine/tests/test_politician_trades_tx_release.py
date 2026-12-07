"""EV-5007: ingest_year no hace red (party map, PDFs) con la transaccion de lectura abierta."""
import json
from pathlib import Path

from app.core.database import SessionLocal, engine, init_db
from app.models.entities import Document
from app.services import politician_trades
from app.services.connectors import house_ptr

FIX = Path(__file__).parent / "fixtures" / "house_ptr"


def _index():
    rows = house_ptr.parse_index_xml((FIX / "2026FD_sample.xml").read_bytes())
    for row in rows:
        row["source_url"] = house_ptr.PTR_URL.format(year=row["year"], doc_id=row["doc_id"])
    return rows


def test_red_sin_transaccion_abierta(monkeypatch):
    init_db()
    db = SessionLocal()
    try:
        db.query(Document).filter(Document.source_type == politician_trades.SOURCE_TYPE).delete()
        db.commit()
        seen = {"party": [], "pdf": []}
        parties = politician_trades.house_party_map(json.loads((FIX / "legislators_sample.json").read_text()))

        def party():
            seen["party"].append(engine.pool.checkedout())
            return parties

        def pdf(row):
            seen["pdf"].append(engine.pool.checkedout())
            return (FIX / f"{row['doc_id']}.pdf").read_bytes()

        monkeypatch.setattr(politician_trades, "fetch_party_map", party)
        stats = politician_trades.ingest_year(db, 2026, index_rows=_index(), pdf_fetcher=pdf)
        assert stats["new"] == 5
        # conexion del pool en uso = BEGIN real abierto en el servidor (add() solo abre una
        # transaccion logica sin SQL, que no cuenta para idle-in-transaction)
        assert seen["party"] == [0]
        assert seen["pdf"] == [0] * 4
        assert db.query(Document).filter(Document.source_type == politician_trades.SOURCE_TYPE).count() == 5
    finally:
        db.query(Document).filter(Document.source_type == politician_trades.SOURCE_TYPE).delete()
        db.commit()
        db.close()
