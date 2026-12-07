"""EV-5007: ingest_theme no descarga filings con una transaccion abierta."""
import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models import Document, Tenant
from app.services import sec_bottleneck_filings as sb
from tests.test_sec_bottleneck_bordes import THEME, _hit, _no_sleep
from tests.test_sec_bottleneck_filings import FILING_HTML, FakeResponse


def test_ninguna_descarga_con_transaccion_abierta_y_todo_se_guarda(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    payload = {"hits": {"total": {"value": 3}, "hits": [_hit(n) for n in (1, 2, 3)]}}
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="a"))
        db.commit()
        db.info["tenant_id"] = 1
        en_tx: list[bool] = []

        class Client:
            def __init__(self):
                self.get = AsyncMock(side_effect=self._get)

            async def _get(self, url, params=None, headers=None):
                if "search-index" in url:
                    return FakeResponse(payload=payload)
                en_tx.append(db.in_transaction())
                return FakeResponse(text=FILING_HTML)

        result = asyncio.run(sb.ingest_theme(db, 1, THEME, since=datetime(2026, 10, 1, tzinfo=UTC), client=Client()))
        assert result == {"hits": 3, "skipped_existing": 0, "documents": 3, "passages": 3}
        assert en_tx == [False, False, False]
        db.commit()
        assert db.scalar(select(func.count()).select_from(Document)) == 3
    engine.dispose()
