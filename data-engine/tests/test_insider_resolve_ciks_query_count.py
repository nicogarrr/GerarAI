"""Resolución de CIKs del monitor de insiders: una query, no una por ticker.

Antes, ``resolve_ciks`` buscaba la Company de CADA ticker de la watchlist con
una query (60 sentencias con 60 tickers en cada pasada del monitor y del
13D/G). Ahora todas las empresas salen de una sola query con IN. Este test
fija el coste plano y la paridad con el bucle anterior: CIK propio gana,
emisor extranjero sin CIK se salta (no resuelve homónimos de EDGAR), sin CIK
doméstico cae a la red y se persiste, y un ticker sin empresa no escribe
nada. La resolución de red va stubada para aislar el recuento.
"""

from __future__ import annotations

import uuid

from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

import app.services.insider_monitor as insider_monitor
from app.models import Company, Tenant
from app.models.entities import Base


def _session(n_tickers: int):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, expire_on_commit=False)()
    tenant = Tenant(external_id=f"im-{uuid.uuid4().hex[:8]}", name="T", status="active")
    db.add(tenant)
    db.flush()
    db.info["tenant_id"] = tenant.id
    for i in range(n_tickers):
        ticker = f"IM{i:04d}"
        db.add(
            Company(
                ticker=ticker, name=ticker, exchange="NASDAQ", currency="USD",
                cik=f"000{i:06d}"[:10], sector="T", industry="T",
                company_type="standard", valuation_model="standard_dcf",
            )
        )
    db.commit()
    return engine, db


def _count_and_run(n_tickers: int) -> tuple[int, dict]:
    engine, db = _session(n_tickers)
    statements: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    resolved = insider_monitor.resolve_ciks(db, [f"IM{i:04d}" for i in range(n_tickers)], client=None)
    db.close()
    return len(statements), resolved


def test_resolve_ciks_no_escala_por_ticker():
    pocas, r3 = _count_and_run(3)
    muchas, r60 = _count_and_run(60)
    assert muchas == pocas == 1, (pocas, muchas)
    assert len(r3) == 3 and len(r60) == 60
    assert r3["IM0000"] == f"000{0:06d}"[:10]


def test_resolve_ciks_paridad_extranjero_red_y_fantasma(monkeypatch):
    engine, db = _session(0)
    db.add(
        Company(
            ticker="FRGN", name="F", exchange="BME", currency="EUR", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.add(
        Company(
            ticker="NOC", name="N", exchange="NASDAQ", currency="USD", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.commit()
    monkeypatch.setattr(
        insider_monitor, "_cik_for_ticker",
        lambda ticker, client=None: {"NOC": "0009999999", "GHOST": "0008888888"}.get(ticker),
    )
    resolved = insider_monitor.resolve_ciks(db, ["FRGN", "NOC", "GHOST"], client=None)
    # El extranjero sin CIK no resuelve por homónimo; el doméstico sí y se
    # persiste en la ficha; el fantasma resuelve pero no escribe nada.
    assert resolved == {"NOC": "0009999999", "GHOST": "0008888888"}
    assert db.query(Company).filter_by(ticker="NOC").one().cik == "0009999999"
    assert db.query(Company).filter_by(ticker="FRGN").one().cik is None
    db.close()


def test_resolve_ciks_sin_bolsa_exige_nombre_compatible(monkeypatch):
    """Bolsa vacía: el CIK solo se escribe si la razón social SEC casa.

    PRIM sin bolsa declarada resolvería al CIK de Perimeter por ticker pelado
    y ese CIK quedaría en la ficha, donde la ingesta SEC y la tesis lo darían
    por bueno (misma clase de bug que AI/C3.ai en review_theses).
    """
    engine, db = _session(0)
    db.add(
        Company(
            ticker="PRM", name="PRIM, S.A.", exchange="", currency="EUR", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.add(
        Company(
            ticker="PERI", name="Perimeter Solutions, S.A.", exchange="", currency="USD", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.commit()
    monkeypatch.setattr(
        insider_monitor, "_cik_for_ticker_named",
        lambda ticker, name, client=None: "0001880319" if ticker == "PERI" else None,
    )
    monkeypatch.setattr(
        insider_monitor, "_cik_for_ticker",
        lambda ticker, client=None: "0001880319",
    )
    resolved = insider_monitor.resolve_ciks(db, ["PRM", "PERI"], client=None)
    assert resolved == {"PERI": "0001880319"}
    assert db.query(Company).filter_by(ticker="PRM").one().cik is None
    assert db.query(Company).filter_by(ticker="PERI").one().cik == "0001880319"
    db.close()


def test_cik_for_ticker_named_exige_titulo_y_nombre_compatible(monkeypatch):
    """La guarda compartida: sin título SEC o con nombre incompatible, no hay CIK."""
    import app.services.insider_service as insider_service

    monkeypatch.setattr(insider_service, "_cik_for_ticker", lambda ticker, client=None: "0001880319")
    monkeypatch.setattr(
        insider_service, "_CIK_TITLE_CACHE", {"0001880319": "Perimeter Solutions, Inc."}
    )
    assert insider_service._cik_for_ticker_named("PRM", "PRIM, S.A.") is None
    assert insider_service._cik_for_ticker_named("PRM", "Perimeter Solutions SA") == "0001880319"
    monkeypatch.setattr(insider_service, "_CIK_TITLE_CACHE", {})
    assert insider_service._cik_for_ticker_named("PRM", "Perimeter Solutions SA") is None
    monkeypatch.setattr(insider_service, "_cik_for_ticker", lambda ticker, client=None: None)
    assert insider_service._cik_for_ticker_named("PRM", "Perimeter Solutions SA") is None


def test_load_cik_map_rellena_titulos_y_resuelve_con_nombre(monkeypatch):
    """Regresión #6446 (auditor 2): _CIK_TITLE_CACHE debe ir en el `global` de
    _load_cik_map; sin eso la asignación creaba una local, el caché de títulos
    quedaba vacío y TODA ficha sin bolsa perdía su CIK (fail closed total,
    también Apple/Toyota legítimas). Aquí se carga de verdad por _load_cik_map
    con cliente falso, sin monkeypatch del caché de títulos."""
    import app.services.insider_service as insider_service

    class _Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {
                "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
                "1": {"cik_str": 1880319, "ticker": "PRM", "title": "Perimeter Solutions, Inc."},
            }

    class _Client:
        def get(self, url, headers=None):
            return _Resp()

    monkeypatch.setattr(insider_service, "_CIK_MAP_CACHE", None)
    monkeypatch.setattr(insider_service, "_CIK_MAP_LOADED_AT", 0.0)
    monkeypatch.setattr(insider_service, "_CIK_TITLE_CACHE", {})
    assert insider_service._cik_for_ticker_named("AAPL", "Apple Inc.", client=_Client()) == "0000320193"
    assert insider_service._CIK_TITLE_CACHE.get("0000320193") == "Apple Inc."
    assert insider_service._cik_for_ticker_named("PRM", "PRIM, S.A.", client=_Client()) is None


def test_resolve_ciks_pasa_el_nombre_de_la_ficha(monkeypatch):
    """Reserva auditor 2 (#6446): la resolución con nombre recibe company.name;
    pasar "" u otro valor debe romper este test."""
    engine, db = _session(0)
    db.add(
        Company(
            ticker="PRM", name="PRIM, S.A.", exchange="", currency="EUR", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.commit()
    seen: dict[str, str] = {}

    def _named(ticker, name, client=None):
        seen[ticker] = name
        return None

    monkeypatch.setattr(insider_monitor, "_cik_for_ticker_named", _named)
    resolved = insider_monitor.resolve_ciks(db, ["PRM"], client=None)
    assert resolved == {}
    assert seen == {"PRM": "PRIM, S.A."}
    db.close()


def test_resolve_ciks_bolsa_en_blanco_cuenta_como_vacia(monkeypatch):
    """Reserva auditor 2 (#6446): exchange «   » (solo espacios) cuenta como
    bolsa vacía: resolución con nombre, nunca por ticker pelado."""
    engine, db = _session(0)
    db.add(
        Company(
            ticker="PRM", name="PRIM, S.A.", exchange="   ", currency="EUR", cik=None,
            sector="T", industry="T", company_type="standard", valuation_model="standard_dcf",
        )
    )
    db.commit()
    monkeypatch.setattr(insider_monitor, "_cik_for_ticker_named", lambda t, n, client=None: None)
    monkeypatch.setattr(
        insider_monitor, "_cik_for_ticker", lambda ticker, client=None: "0001880319"
    )
    resolved = insider_monitor.resolve_ciks(db, ["PRM"], client=None)
    assert resolved == {}
    assert db.query(Company).filter_by(ticker="PRM").one().cik is None
    db.close()
