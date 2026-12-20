"""Degradación por pieza del monitor y caché de payloads degradados.

Re-test 20-dic-2026: 50 de 56 sin respuesta del monitor. Una pieza
secundaria caída (comparables para el puesto relativo, fechas de
resultados) tiraba el lote entero de 12 aunque el valor justo ya
estuviera calculado. Ahora degrada solo esa pieza, el lote se sirve
parcial honesto y el payload degradado NO se fija en caché como fresco.
"""
from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy.exc import SQLAlchemyError

from app.api.routes import watchlist as watchlist_route
from app.core import cache as cache_module
from app.core.database import SessionLocal, init_db
from app.core.local_date import local_today
from app.models import Company, MarketPrice, Tenant, ThesisVersion
from app.schemas.api import WatchlistMonitorOut


def test_cache_if_no_fija_payload_degradado(monkeypatch) -> None:
    store: dict[str, str] = {}

    class FakeRedis:
        def get(self, key):
            return store.get(key)

        def set(self, key, value, ex=None):
            store[key] = value

    monkeypatch.setattr(cache_module, "_redis_client", lambda: FakeRedis())
    calls = {"n": 0}

    @cache_module.cached(
        prefix="test:degraded",
        ttl=120,
        category="market_data",
        cache_if=lambda payload: not payload.get("_degraded"),
    )
    def payload(degraded: bool) -> dict:
        calls["n"] += 1
        return {"items": {}, "_degraded": degraded}

    assert payload(True)["_degraded"] is True
    assert payload(True)["_degraded"] is True
    assert calls["n"] == 2  # degradado: se sirve, no se cachea
    assert payload(False)["_degraded"] is False
    assert payload(False)["_degraded"] is False
    assert calls["n"] == 3  # sano: la segunda lectura es hit


def test_comparables_caidos_degradan_solo_el_puesto(monkeypatch) -> None:
    init_db()
    db = SessionLocal()
    try:
        tenant = db.query(Tenant).first()
        tenant_id = tenant.id if tenant else 1
        company = db.query(Company).filter(Company.ticker == "WMDEG1").first()
        if company is None:
            company = Company(
                ticker="WMDEG1", name="Monitor Degraded Co", exchange="NASDAQ",
                currency="USD", company_type="listed", valuation_model="dcf",
            )
            db.add(company)
            db.flush()
        today = local_today()
        db.query(MarketPrice).filter(MarketPrice.company_id == company.id).delete()
        db.add(MarketPrice(
            company_id=company.id, date=today - timedelta(days=1),
            open=100, high=105, low=95, close=100.0, adj_close=None,
        ))
        thesis = db.query(ThesisVersion).filter(
            ThesisVersion.company_id == company.id, ThesisVersion.version == 3,
        ).first()
        if thesis is None:
            db.add(ThesisVersion(
                tenant_id=tenant_id, company_id=company.id, version=3,
                status="published", thesis_markdown="t", executive_summary="s",
                expected_value=150.0,
                valuation_basis={
                    "value_currency": "USD",
                    "value_per_share_basis": "ordinary_share",
                },
            ))
        db.commit()
        db.info["tenant_id"] = tenant_id

        def _raise(_db):
            raise SQLAlchemyError("comparables caídos")

        monkeypatch.setattr(watchlist_route, "engine_peer_ratios", _raise)
        payload = watchlist_route._watchlist_monitor_payload(
            db, "WMDEG1", today.isoformat(),
        )
    finally:
        db.close()

    item = payload["items"]["WMDEG1"]
    # El lote se sirve: valor justo calculado, solo falta el puesto.
    assert item["fair_value"] is not None
    assert item["valuation_rank"] is None
    assert payload["_degraded"] is True
    # La marca interna no sale por la ruta (response_model la descarta).
    assert set(WatchlistMonitorOut(**payload).model_dump()) == {"items", "earnings_status"}
