"""Screener conectado a valoracion, tesis y nivel DCA.

Tres nombres nuevos usables en cualquier criterio del motor de screener:
- `margen_seguridad`: margen del motor de valoracion persistido (decimal, 0.25 = 25 %).
- `tiene_tesis` / `tesis_publicada`: 1 o 0.
- `nivel_dca`: nivel del motor DCA (4..1 compra, -1/-2 recorte). Si la tabla
  del motor DCA no existe todavia (rama sin mergear) o el ticker no tiene
  nivel, es un dato AUSENTE: la empresa no casa y el nombre aparece en
  `metrics_without_data`, nunca como un 0 inventado.
"""

from datetime import date
from decimal import Decimal

import pytest
import sqlalchemy as sa
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.core.database import Base
from app.models import Company, DcaSignalState, ThesisVersion, ValuationModel, ValuationOutput
from app.services import screener_context_metrics as scm
from app.services.screener_context_metrics import CONTEXT_METRICS, context_observations
from app.services.screener_service import ScreenerService


def _company(db: Session, ticker: str) -> Company:
    company = Company(
        ticker=ticker, name=f"{ticker} Co", exchange="TEST", currency="USD",
        sector="Test", industry="Test", company_type="standard",
        valuation_model="standard_dcf", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _valuation(db: Session, company: Company, *, version: int, status: str, mos, convention="discount_to_value_v1") -> None:
    model = ValuationModel(company_id=company.id, model_type="standard_dcf", version=version,
                           status=status, calculation_trace={})
    db.add(model)
    db.flush()
    db.add(ValuationOutput(valuation_model_id=model.id, scenario="base", value_per_share=Decimal("100"),
                           output_payload={"margin_of_safety": mos, "status": status, "trace": {"margin_of_safety_convention": convention}}))
    db.commit()


def _thesis(db: Session, company: Company, status: str, version: int = 1) -> None:
    db.add(ThesisVersion(company_id=company.id, version=version, status=status,
                         thesis_markdown="# T", executive_summary="R", rating="watch"))
    db.commit()


DCA_DDL = """
CREATE TABLE dca_signal_states (
    id INTEGER PRIMARY KEY, tenant_id INTEGER, symbol VARCHAR(20) NOT NULL,
    company_id INTEGER, level INTEGER NOT NULL, status VARCHAR(20) NOT NULL,
    period VARCHAR(7) NOT NULL, signal_date DATE NOT NULL
)
"""


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def _dca(db: Session, symbol: str, level: int, company_id=None) -> None:
    db.add(_real_dca_row(tenant=db.info.get("tenant_id"), symbol=symbol, level=level,
                         company_id=company_id, day=date(2026, 10, 26)))
    db.commit()


def test_margin_of_safety_comes_from_latest_engine_valuation(db):
    pool = _company(db, "POOL")
    _valuation(db, pool, version=1, status="final", mos=0.05)
    _valuation(db, pool, version=2, status="final", mos=0.31)
    obs = context_observations(db, {"margen_seguridad"})
    assert obs[pool.id]["margen_seguridad"].value == Decimal("0.31")
    assert "motor de valoración v2" in obs[pool.id]["margen_seguridad"].source


def test_insufficient_latest_valuation_is_missing_not_stale(db):
    uber = _company(db, "UBER")
    _valuation(db, uber, version=1, status="final", mos=0.4)
    _valuation(db, uber, version=2, status="insufficient_data", mos=None)
    obs = context_observations(db, {"margen_seguridad"})
    assert "margen_seguridad" not in obs.get(uber.id, {})


def test_quema_latest_valuation_is_missing_not_stale(db):
    """quema_de_caja es un veredicto con margen None: no alimenta el margen
    de seguridad aunque una corrida final anterior tuviera cifra."""
    uber = _company(db, "UBERQ")
    _valuation(db, uber, version=1, status="final", mos=0.4)
    _valuation(db, uber, version=2, status="quema_de_caja", mos=None)
    scm._margin_cache.clear()
    obs = context_observations(db, {"margen_seguridad"})
    assert "margen_seguridad" not in obs.get(uber.id, {})


def test_any_margin_of_safety_ignores_quema_de_caja(db):
    """El flag «hay margen en el universo» no lo levanta una quema_de_caja."""
    quema = _company(db, "QUEM1")
    _valuation(db, quema, version=1, status="quema_de_caja", mos=None)
    assert not scm._any_margin_of_safety(db)
    final_co = _company(db, "FINL1")
    _valuation(db, final_co, version=1, status="final", mos=0.3)
    assert scm._any_margin_of_safety(db)


def test_thesis_flags_are_one_or_zero(db):
    a, b, c = _company(db, "AAA"), _company(db, "BBB"), _company(db, "CCC")
    _thesis(db, a, "published")
    _thesis(db, b, "draft")
    _thesis(db, c, "insufficient_data")
    obs = context_observations(db, {"tiene_tesis", "tesis_publicada"})
    assert obs[a.id]["tiene_tesis"].value == 1 and obs[a.id]["tesis_publicada"].value == 1
    assert obs[b.id]["tiene_tesis"].value == 1 and obs[b.id]["tesis_publicada"].value == 0
    # Una tesis sin datos suficientes no cuenta como tesis.
    assert obs[c.id]["tiene_tesis"].value == 0


def test_dca_level_degrades_cleanly_without_the_dca_table(db):
    pool = _company(db, "POOL")
    obs = context_observations(db, {"nivel_dca"})
    assert "nivel_dca" not in obs.get(pool.id, {})
    result = ScreenerService().run(db, criteria=[{"left": "nivel_dca", "operator": ">=", "right": "3"}])
    assert result["match_count"] == 0
    assert result["metrics_without_data"] == ["nivel_dca"]


def test_dca_level_read_by_company_id_or_symbol(db):
    pool, uber, aapl = _company(db, "POOL"), _company(db, "UBER"), _company(db, "AAPL")
    _dca(db, "POOL", 4, company_id=pool.id)
    _dca(db, "UBER", 3)  # sin company_id: se casa por ticker
    obs = context_observations(db, {"nivel_dca"})
    assert obs[pool.id]["nivel_dca"].value == 4
    assert obs[uber.id]["nivel_dca"].value == 3
    assert obs[pool.id]["nivel_dca"].period == "2026-10"
    assert "nivel_dca" not in obs.get(aapl.id, {})


def test_screener_combines_the_three_filters(db):
    pool, uber, aapl = _company(db, "POOL"), _company(db, "UBER"), _company(db, "AAPL")
    for company, mos, level in ((pool, 0.30, 4), (uber, 0.25, 2), (aapl, -0.10, 1)):
        _valuation(db, company, version=1, status="final", mos=mos)
        _thesis(db, company, "published")
        _dca(db, company.ticker, level, company_id=company.id)
    result = ScreenerService().run(db, criteria=[
        {"left": "margen_seguridad", "operator": ">", "right": "0.2"},
        {"left": "tiene_tesis", "operator": "==", "right": "1"},
        {"left": "nivel_dca", "operator": ">=", "right": "3"},
    ])
    matched = [row["ticker"] for row in result["results"] if row["matched"]]
    assert matched == ["POOL"]
    assert result["metrics_without_data"] == []


def test_metric_coverage_lists_context_metrics_with_data(db):
    pool = _company(db, "POOL")
    _thesis(db, pool, "draft")
    coverage = ScreenerService().metric_coverage(db)
    assert "tiene_tesis" in coverage
    assert "nivel_dca" not in coverage  # sin tabla DCA, no se ofrece
    assert set(CONTEXT_METRICS) >= {"margen_seguridad", "tiene_tesis", "tesis_publicada", "nivel_dca"}


def _real_dca_row(*, tenant, symbol, level, company_id=None, status="forming",
                  period="2026-10", day=None, close="100"):
    """Fila del modelo real (#2310): la tabla ya la crea Base.metadata."""
    from datetime import date as _d
    from decimal import Decimal as _D

    from app.models.entities import DcaSignalState

    return DcaSignalState(
        tenant_id=tenant, symbol=symbol, company_id=company_id, level=level, status=status,
        period=period, signal_date=day or _d(2026, 10, 24), close=_D(close), currency="USD",
        metrics={}, level_prices={}, sources=[], params_version="nico-v1", data_source="test",
    )


def _drop_dca_table(db) -> None:
    """Simula «motor DCA no desplegado»: sin la tabla real."""
    from app.models.entities import DcaSignalState

    DcaSignalState.__table__.drop(db.get_bind())


@pytest.mark.parametrize("convention", [None, "valuation-engines-v2", "future_formula"])
def test_unknown_margin_cannot_pass_screener_as_current(db, convention):
    company = _company(db, "UNKNOWN")
    _valuation(db, company, version=1, status="final", mos=0.3)
    _valuation(db, company, version=2, status="final", mos=0.8, convention=convention)
    assert company.id not in context_observations(db, {"margen_seguridad"})
    # History remains untouched, and no fallback to the older verified version.
    latest = db.scalar(sa.select(ValuationOutput).order_by(ValuationOutput.id.desc()))
    assert latest.output_payload["margin_of_safety"] == 0.8


def test_any_dca_level_equivale_al_escaneo_completo(db):
    """La sonda de existencia acepta/rechaza igual que _dca_levels (booleano)."""
    db.info["tenant_id"] = 1
    assert scm._any_dca_level(db) is False

    pool = _company(db, "POOL")
    companies = lambda: list(db.scalars(select(Company)).all())

    # Match por company_id.
    _dca(db, "POOL", 3, company_id=pool.id)
    assert bool(scm._dca_levels(db, companies())) == scm._any_dca_level(db) == True
    for row in db.scalars(select(DcaSignalState)).all():
        db.delete(row)
    db.commit()

    # Match solo por symbol (company_id NULL).
    _dca(db, "POOL", 4)
    assert bool(scm._dca_levels(db, companies())) == scm._any_dca_level(db) == True
    for row in db.scalars(select(DcaSignalState)).all():
        db.delete(row)
    db.commit()

    # Symbol sin empresa registrada: no cuenta.
    _dca(db, "NADIE", 4)
    assert bool(scm._dca_levels(db, companies())) == scm._any_dca_level(db) == False
    for row in db.scalars(select(DcaSignalState)).all():
        db.delete(row)
    db.commit()

    # Fila de otro tenant: aislada. El guard ORM rechaza escrituras
    # cross-tenant; se planta como propia y se mueve por Core (patron del
    # piloto en test_cold_endpoints_skip_scan).
    db.add(_real_dca_row(tenant=1, symbol="POOL", level=3, company_id=pool.id))
    db.commit()
    db.connection().execute(
        sa.text("UPDATE dca_signal_states SET tenant_id=2 WHERE symbol='POOL'")
    )
    db.commit()
    assert bool(scm._dca_levels(db, companies())) == scm._any_dca_level(db) == False


def test_context_metrics_with_data_ofrece_nivel_dca_con_sonda(db):
    db.info["tenant_id"] = 1
    pool = _company(db, "POOL")
    assert "nivel_dca" not in scm.context_metrics_with_data(db)
    _dca(db, "POOL", 3, company_id=pool.id)
    assert "nivel_dca" in scm.context_metrics_with_data(db)


def test_any_dca_level_companies_son_globales_en_ambas_rutas(db):
    """Company no es TenantOwned (entities.py:279): una fila DCA del tenant
    que casa con una empresa global cuenta en las dos rutas. El aislamiento
    lo da el tenant_id de la FILA DCA (caso cubierto en el test de
    equivalencia), no el de la empresa."""
    db.info["tenant_id"] = 1
    pool = _company(db, "POOL")
    _dca(db, "POOL", 3)  # solo por symbol, empresa global
    companies = list(db.scalars(select(Company)).all())
    assert bool(scm._dca_levels(db, companies)) is True
    assert scm._any_dca_level(db) is True



def test_margin_of_safety_query_count_is_constant(db):
    """_margin_of_safety no hace una consulta por empresa: el barrido es O(1).

    Antes: 1 SELECT de modelos + 1 SELECT de outputs POR empresa con modelo.
    Ahora: 2 consultas en total (modelos + outputs agrupados en una IN).
    Medido con conteo de sentencias (regla del repo: nunca wall-clock).
    """
    from sqlalchemy import event

    def _seed(count: int, prefix: str) -> None:
        for i in range(count):
            company = _company(db, f"{prefix}{i}")
            _valuation(db, company, version=1, status="final", mos=0.10 + i / 100)

    def _count(fn) -> int:
        statements = 0

        def _before(*_args):
            nonlocal statements
            statements += 1

        event.listen(db.get_bind(), "before_cursor_execute", _before)
        try:
            fn()
        finally:
            event.remove(db.get_bind(), "before_cursor_execute", _before)
        return statements

    _seed(3, "QA")
    scm._margin_cache.clear()
    n_small = _count(lambda: context_observations(db, [scm.MARGIN_OF_SAFETY]))
    _seed(17, "QB")
    scm._margin_cache.clear()
    n_big = _count(lambda: context_observations(db, [scm.MARGIN_OF_SAFETY]))
    assert n_big == n_small, f"crece con las empresas: 3 -> {n_small}, 20 -> {n_big}"
    # Y el valor sigue siendo el del modelo mas reciente de cada empresa.
    scm._margin_cache.clear()
    result = context_observations(db, [scm.MARGIN_OF_SAFETY])
    assert len(result) == 20


def test_margin_of_safety_duplicate_base_newest_wins_and_warns(db, caplog):
    """Dos 'base' en el mismo modelo: duplicado de datos, no una eleccion de la query.

    Regla (decision de Nico, 8-nov-2026): gana la valoracion mas reciente
    (created_at DESC, id DESC) y el duplicado deja un aviso en el log. El
    contraejemplo lo midio el auditor sobre la primera version del parche:
    margenes 0.9 (vieja) y 0.1 (nueva); debe salir 0.1.
    """
    import logging
    from datetime import UTC, datetime

    pool = _company(db, "POOL")
    model = ValuationModel(company_id=pool.id, model_type="standard_dcf", version=1,
                           status="final", calculation_trace={})
    db.add(model)
    db.flush()
    for created, mos in ((datetime(2026, 10, 1, tzinfo=UTC), "0.9"),
                         (datetime(2026, 11, 1, tzinfo=UTC), "0.1")):
        db.add(ValuationOutput(
            valuation_model_id=model.id, scenario="base",
            value_per_share=Decimal("100"), created_at=created,
            output_payload={"margin_of_safety": mos, "status": "final",
                            "trace": {"margin_of_safety_convention": "discount_to_value_v1"}},
        ))
    db.commit()
    with caplog.at_level(logging.WARNING, logger="app.services.screener_context_metrics"):
        obs = context_observations(db, {"margen_seguridad"})
    assert obs[pool.id]["margen_seguridad"].value == Decimal("0.1")
    assert any("duplicado" in record.message for record in caplog.records)


def test_margin_of_safety_cached_serves_second_call_without_requery(db, monkeypatch):
    """La lectura de margenes hidrata tesis y valoraciones de TODO el universo
    (~95 s en prod): la segunda corrida dentro del TTL sirve la cache y no
    reconsulta."""
    company = _company(db, "CACHE1")
    _valuation(db, company, version=1, status="ok", mos="0.30")
    calls = {"n": 0}
    real = scm._margin_of_safety
    def counting(db_session):
        calls["n"] += 1
        return real(db_session)
    monkeypatch.setattr(scm, "_margin_of_safety", counting)
    first = scm._margin_of_safety_cached(db)
    second = scm._margin_of_safety_cached(db)
    assert calls["n"] == 1
    assert first == second


def test_margin_of_safety_cache_expires_and_recomputes(db, monkeypatch):
    import time as _time
    company = _company(db, "CACHE2")
    _valuation(db, company, version=1, status="ok", mos="0.30")
    calls = {"n": 0}
    real = scm._margin_of_safety
    def counting(db_session):
        calls["n"] += 1
        return real(db_session)
    monkeypatch.setattr(scm, "_margin_of_safety", counting)
    scm._margin_of_safety_cached(db)
    real_monotonic = scm.time.monotonic
    monkeypatch.setattr(_time, "monotonic", lambda: real_monotonic() + 1000)
    scm._margin_of_safety_cached(db)
    assert calls["n"] == 2


def test_margin_cache_isolated_per_tenant(db, monkeypatch):
    """La cache esta clavada por tenant_id: ningun tenant ve margenes de otro."""
    company = _company(db, "TENANT1")
    _valuation(db, company, version=1, status="ok", mos="0.30")
    calls = {"n": 0}
    real = scm._margin_of_safety
    def counting(db_session):
        calls["n"] += 1
        return real(db_session)
    monkeypatch.setattr(scm, "_margin_of_safety", counting)
    db.info["tenant_id"] = 1
    first = scm._margin_of_safety_cached(db)
    assert calls["n"] == 1
    db.info["tenant_id"] = 2
    scm._margin_of_safety_cached(db)
    assert calls["n"] == 2  # otro tenant: no hereda la cache del 1
    db.info["tenant_id"] = 1
    third = scm._margin_of_safety_cached(db)
    assert calls["n"] == 2  # el tenant 1 sigue servido por SU cache
    assert first == third


def test_margin_cache_single_flight(db, monkeypatch):
    """En frio, N llamadas concurrentes lanzan UN solo recalculo."""
    import threading as _threading
    calls = {"n": 0}
    started = _threading.Event()
    def slow(db_session):
        calls["n"] += 1
        started.set()
        _threading.Event().wait(0.2)
        return {1: {"value": 0.3}}
    monkeypatch.setattr(scm, "_margin_of_safety", slow)
    results = []
    def worker():
        results.append(scm._margin_of_safety_cached(db))
    threads = [_threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert calls["n"] == 1
    assert len(results) == 4


def _price(db: Session, company: Company, day: date, close, currency: str = "USD") -> None:
    from app.models import MarketPrice

    db.add(MarketPrice(company_id=company.id, date=day, open=close or 0, high=close or 0,
                       low=close or 0, close=close, quote_currency=currency, source="test"))
    db.commit()


def test_margin_price_read_picks_latest_positive_close(db, monkeypatch):
    """La lectura de cierres elige la MISMA fila que la antigua ventana rn=1.

    Regresion del context_read de margen_seguridad (14,9 s y 1,4 GB de spill
    en prod 7-dic): la ventana row_number sobre todo market_prices se
    sustituye por una sonda LIMIT 1 por empresa. El UNIQUE (company_id, date)
    hace el desempate por id inalcanzable, asi que el orden date DESC basta.
    Casos clavados: cierre NULL o 0 en las ultimas sesiones no gana a la
    ultima sesion con cierre positivo, y entre sesiones gana la mas reciente.
    """
    a = _company(db, "MRA")
    b = _company(db, "MRB")
    # A: la ultima sesion tiene close NULL y la anterior 0 -> gana la de 100.
    _price(db, a, date(2026, 12, 1), Decimal("100"))
    _price(db, a, date(2026, 12, 2), Decimal("0"))
    _price(db, a, date(2026, 12, 3), None)
    # B: la ultima sesion es positiva -> gana la mas reciente (50, no 80).
    _price(db, b, date(2026, 12, 1), Decimal("80"))
    _price(db, b, date(2026, 12, 3), Decimal("50"))

    def fake_readings(_db, _companies):
        return {
            a.id: {"value": Decimal("200"), "currency": "USD", "publishable": True,
                   "as_of": "2026-12-03", "label": "tesis publicada", "source": "tesis"},
            b.id: {"value": Decimal("200"), "currency": "USD", "publishable": True,
                   "as_of": "2026-12-03", "label": "tesis publicada", "source": "tesis"},
        }

    monkeypatch.setattr(scm, "resolve_fair_values", fake_readings)
    scm._margin_cache.clear()
    obs = scm._margin_of_safety(db)
    assert obs[a.id].value == Decimal("0.5")  # (200 - 100) / 200
    assert "cierre 2026-12-01" in obs[a.id].source
    assert obs[b.id].value == Decimal("0.75")  # (200 - 50) / 200
    assert "cierre 2026-12-03" in obs[b.id].source


def test_margin_outside_plausibility_band_is_missing_not_ranked(db, monkeypatch):
    """A22: la banda 0,2x-5x de niveles (#8180) tambien manda en el screener.

    Un valor justo a 26x el precio (PRM en prod: 322 frente a 12, margen
    96 %) coronaba cualquier ranking por margen_seguridad; y uno a 0,1x
    (margen -900 %) hundia el extremo contrario. Fuera de banda el dato
    falta (la empresa no casa), nunca se recorta al borde. Los bordes
    exactos 5x (mos 0,8) y 0,2x (mos -4) siguen dentro.
    """
    fuera_alto = _company(db, "BNDHI")
    fuera_bajo = _company(db, "BNDLO")
    borde_alto = _company(db, "BNDEH")
    borde_bajo = _company(db, "BNDEL")
    for company in (fuera_alto, fuera_bajo, borde_alto, borde_bajo):
        _price(db, company, date(2026, 12, 3), Decimal("12"))
    readings = {
        fuera_alto.id: "322",   # 26,8x
        fuera_bajo.id: "1.2",   # 0,1x
        borde_alto.id: "60",    # 5x exacto
        borde_bajo.id: "2.4",   # 0,2x exacto
    }
    monkeypatch.setattr(scm, "resolve_fair_values", lambda _db, _c: {
        cid: {"value": Decimal(v), "currency": "USD", "publishable": True,
              "as_of": "2026-12-03", "label": "motor", "source": "motor"}
        for cid, v in readings.items()
    })
    scm._margin_cache.clear()
    obs = scm._margin_of_safety(db)
    assert fuera_alto.id not in obs
    assert fuera_bajo.id not in obs
    assert obs[borde_alto.id].value == Decimal("0.8")
    assert obs[borde_bajo.id].value == Decimal("-4")


def test_fallback_margin_outside_band_is_missing(db):
    """Sin cierre en BD manda el margen persistido: la misma banda en
    terminos de margen (mos en [-4, 0,8]) y la sonda de existencia."""
    fuera = _company(db, "FBOUT")
    _valuation(db, fuera, version=1, status="final", mos=0.963)
    scm._margin_cache.clear()
    obs = context_observations(db, {"margen_seguridad"})
    assert "margen_seguridad" not in obs.get(fuera.id, {})
    assert not scm._any_margin_of_safety(db)
    dentro = _company(db, "FBIN")
    _valuation(db, dentro, version=1, status="final", mos=0.8)
    scm._margin_cache.clear()
    obs = context_observations(db, {"margen_seguridad"})
    assert obs[dentro.id]["margen_seguridad"].value == Decimal("0.8")
    assert scm._any_margin_of_safety(db)
