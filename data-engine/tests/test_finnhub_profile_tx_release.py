"""EV-5007: el backfill de perfiles Finnhub no llama a la red con una transaccion abierta."""

from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models.entities import Base
from app.services.finnhub_profile_backfill import FinnhubProfileBackfill
from tests.test_finnhub_profile_backfill import _Client, _company, _FakePacer, _Settings


class _SpyClient(_Client):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.in_tx: list[bool] = []

    def get(self, url, params=None):
        self.in_tx.append(self.db.in_transaction())
        return super().get(url, params)


def test_primer_get_sin_transaccion_abierta():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)() as db:
        _company(db, "AAA", exchange="NASDAQ")
        _company(db, "BBB", exchange="NASDAQ")
        client = _SpyClient(db)
        service = FinnhubProfileBackfill(settings=_Settings(), client=client, pacer=_FakePacer())
        result = service.backfill(db, today=date(2026, 10, 17))
        assert result["status"] == "ok"
        # 2 empresas x (quote + profile); el primer GET va sin transaccion.
        assert len(client.in_tx) == 4
        assert client.in_tx[0] is False
