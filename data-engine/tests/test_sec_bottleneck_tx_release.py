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


# --- huecos del auditor: pasajes completos, tenant y corrida solapada --------

MULTI_HTML = (
    "<html><body><p>Chip shortages persist across suppliers.</p>"
    "<p>GPU shortages persist in data centers.</p>"
    "<p>Wafer shortages persist at foundries.</p></body></html>"
)


def _engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'sec.db'}")
    Base.metadata.create_all(engine)
    return engine


def _client(payload, html):
    class Client:
        def __init__(self):
            self.get = AsyncMock(side_effect=self._get)
            self.on_fetch = None

        async def _get(self, url, params=None, headers=None):
            if "search-index" in url:
                return FakeResponse(payload=payload)
            if self.on_fetch:
                self.on_fetch(url)
            return FakeResponse(text=html)

    return Client()


def test_pasajes_completos_contados_y_guardados_con_el_tenant(monkeypatch, tmp_path):
    from app.models import DocumentChunk

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    engine = _engine(tmp_path)
    payload = {"hits": {"total": {"value": 2}, "hits": [_hit(1), _hit(2)]}}
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="a"), Tenant(id=2, external_id="b")])
        db.commit()
        db.info["tenant_id"] = 2
        result = asyncio.run(sb.ingest_theme(db, 2, THEME, since=datetime(2026, 10, 1, tzinfo=UTC),
                                             client=_client(payload, MULTI_HTML)))
        db.commit()
        assert result == {"hits": 2, "skipped_existing": 0, "documents": 2, "passages": 6}
        docs = list(db.scalars(select(Document)))
        assert [d.tenant_id for d in docs] == [2, 2]
        for d in docs:
            chunks = list(db.scalars(select(DocumentChunk).where(DocumentChunk.document_id == d.id)
                                     .order_by(DocumentChunk.chunk_index)))
            assert [c.chunk_index for c in chunks] == [0, 1, 2]
            assert [c.text for c in chunks] == [
                "Chip shortages persist across suppliers.",
                "GPU shortages persist in data centers.",
                "Wafer shortages persist at foundries.",
            ]
    engine.dispose()


def test_otra_corrida_inserta_la_misma_url_durante_la_descarga_no_se_duplica(monkeypatch, tmp_path):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    engine = _engine(tmp_path)
    payload = {"hits": {"total": {"value": 2}, "hits": [_hit(1), _hit(2)]}}
    with Session(engine) as db:
        db.add(Tenant(id=1, external_id="a"))
        db.commit()
        db.info["tenant_id"] = 1
        client = _client(payload, FILING_HTML)
        inserted = []

        def rival(url):
            if inserted:
                return
            inserted.append(url)
            with Session(engine) as other:  # corrida solapada del mismo tenant
                other.info["tenant_id"] = 1
                other.add(Document(title="rival", source_type=sb.SOURCE_TYPE, source_url=url))
                other.commit()

        client.on_fetch = rival
        result = asyncio.run(sb.ingest_theme(db, 1, THEME, since=datetime(2026, 10, 1, tzinfo=UTC),
                                             client=client))
        db.commit()
        urls = list(db.scalars(select(Document.source_url)))
        assert len(urls) == len(set(urls)) == 2  # la del rival + la otra, sin duplicado
        assert result["skipped_existing"] == 1 and result["documents"] == 1
    engine.dispose()


def test_una_url_ya_guardada_por_otro_tenant_no_cuenta_como_existente(monkeypatch, tmp_path):
    monkeypatch.setattr(asyncio, "sleep", _no_sleep)
    engine = _engine(tmp_path)
    payload = {"hits": {"total": {"value": 1}, "hits": [_hit(1)]}}
    with Session(engine) as db:
        db.add_all([Tenant(id=1, external_id="a"), Tenant(id=2, external_id="b")])
        db.commit()
        url = sb._hit_document_url("0001234567", "0000950170-25-000001", "d1k.htm")
        db.info["tenant_id"] = 1
        db.add(Document(title="otro", source_type=sb.SOURCE_TYPE, source_url=url))
        db.commit()
        db.info["tenant_id"] = 2
        result = asyncio.run(sb.ingest_theme(db, 2, THEME, since=datetime(2026, 10, 1, tzinfo=UTC),
                                             client=_client(payload, FILING_HTML)))
        db.commit()
        assert result["documents"] == 1 and result["skipped_existing"] == 0
    engine.dispose()
