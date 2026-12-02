"""Form 4/5 son públicos: el resumen los lee aunque la copia sea de otro tenant.

La ingesta persiste una copia por workspace. Un tenant nuevo veía «sin
insiders» en la ficha (``insider_summary``) mientras /insider ya mostraba los
mismos filings. El fallback es de solo lectura y no expone cartera, watchlist
ni alertas.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Tenant
from app.models.entities import InsiderFiling, InsiderTransaction
from app.services.insider_summary import insider_summary


def test_insider_summary_lee_filings_publicos_de_otro_tenant() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        mine = Tenant(external_id="summary-mine", name="Mine")
        other = Tenant(external_id="summary-other", name="Other")
        db.add_all([mine, other])
        db.flush()
        db.info["tenant_id"] = other.id
        filing = InsiderFiling(
            accession_number="0000000000-26-000001",
            form="4",
            issuer_cik="0000000001",
            issuer_ticker="UBER",
            filing_date=date(2026, 9, 12),
            parser_version="test",
        )
        db.add(filing)
        db.flush()
        db.add(
            InsiderTransaction(
                fingerprint="shared-form4-tx",
                filing_id=filing.id,
                accession_number=filing.accession_number,
                form="4",
                issuer_ticker="UBER",
                insider="Ana",
                role="Director",
                code="P",
                shares=Decimal("1000"),
                price=Decimal("70"),
                value=Decimal("70000"),
                tx_date=date(2026, 9, 10),
                is_derivative=False,
                rule_10b5_1=False,
            )
        )
        db.commit()
        db.info["tenant_id"] = mine.id

        out = insider_summary(db, "UBER", as_of=date(2026, 10, 27))

    assert out["status"] == "ok"
    assert out["coverage"]["filings"] == 1
    assert out["coverage"]["transactions"] == 1
    assert out["windows"][-1]["buys"]["trades"] == 1
