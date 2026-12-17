"""Tickers relacionados de una noticia: evidencia explicita y cierres datados."""

from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, MarketPrice
from app.services import news_related_tickers as nrt
from app.services.news_related_tickers import (
    build_index,
    mentioned_companies,
    related_for_events,
)


@pytest.fixture(autouse=True)
def _reset_cache():
    nrt._INDEX_CACHE.update(at=0.0, value=None)
    yield
    nrt._INDEX_CACHE.update(at=0.0, value=None)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _co(db, ticker, name, currency="USD", exchange="NASDAQ"):
    company = Company(
        ticker=ticker, name=name, exchange=exchange, currency=currency,
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


def _px(db, company, day, close):
    db.add(MarketPrice(company_id=company.id, date=day, close=close, source="yfinance"))


TEXT = (
    "AST SpaceMobile letter of intent with Deutsche Telekom, Orange, Telefonica "
    "and Vodafone Group (NASDAQ: VOD) to explore a joint bid"
)


def test_mentions_use_full_names_and_exchange_tags_only(db):
    asts = _co(db, "ASTS", "AST SpaceMobile, Inc.")
    dt = _co(db, "DTE", "Deutsche Telekom AG", exchange="XETRA")
    orange = _co(db, "ORAN", "Orange SA", exchange="EPA")
    tef = _co(db, "TEF", "Telefónica, S.A.", exchange="BME")
    vod = _co(db, "VOD", "Vodafone Group Plc")
    by_name, by_ticker = build_index([asts, dt, orange, tef, vod])
    found = {c.ticker for c in mentioned_companies(TEXT, by_name, by_ticker)}
    assert found == {"ASTS", "DTE", "TEF", "VOD"}  # «Orange» es palabra corriente: no se vincula
    assert mentioned_companies("Alert on VOD and DTE shares", by_name, by_ticker) == []  # sigla suelta: no
    assert {c.ticker for c in mentioned_companies("Watch $DTE today", by_name, by_ticker)} == {"DTE"}


def test_ambiguous_name_is_dropped(db):
    a = _co(db, "AAA", "Northern Star Resources Ltd")
    b = _co(db, "BBB", "Northern Star Resources Inc")
    by_name, by_ticker = build_index([a, b])
    assert mentioned_companies("Northern Star Resources reports", by_name, by_ticker) == []


def test_related_has_dated_close_and_only_comparable_change(db):
    asts = _co(db, "ASTS", "AST SpaceMobile, Inc.")
    vod = _co(db, "VOD", "Vodafone Group Plc")
    dt = _co(db, "DTE", "Deutsche Telekom AG")
    for company, prev, last in ((asts, 40.0, 43.0), (vod, 16.0, 15.9), (dt, 30.0, 30.0)):
        _px(db, company, date(2026, 10, 15), prev)
        _px(db, company, date(2026, 10, 16), last)
    # DTE sin cierre del 16: su ultimo cierre es viejo, sin variacion publicada.
    db.query(MarketPrice).filter(MarketPrice.company_id == dt.id, MarketPrice.date == date(2026, 10, 16)).delete()
    db.flush()
    related = related_for_events(db, [(1, asts, TEXT)])[1]
    by_ticker = {r["ticker"]: r for r in related}
    assert related[0]["ticker"] == "ASTS" and related[0]["primary"] is True
    assert by_ticker["VOD"]["price"] == 15.9 and by_ticker["VOD"]["change_pct"] == pytest.approx(-0.62, abs=0.01)
    assert by_ticker["VOD"]["date"] == "2026-10-16" and by_ticker["VOD"]["primary"] is False
    assert by_ticker["DTE"]["price"] == 30.0 and by_ticker["DTE"]["date"] == "2026-10-15"
    assert by_ticker["DTE"]["change_pct"] is None  # cierre viejo: sin variacion inventada


def test_no_strip_when_nothing_else_is_mentioned(db):
    asts = _co(db, "ASTS", "AST SpaceMobile, Inc.")
    assert related_for_events(db, [(7, asts, "AST SpaceMobile launches BlueBird 6")]) == {}


def test_missing_prices_give_none_not_invented_values(db):
    asts = _co(db, "ASTS", "AST SpaceMobile, Inc.")
    _co(db, "VOD", "Vodafone Group Plc")
    related = related_for_events(db, [(3, asts, "AST SpaceMobile and Vodafone Group sign a deal")])[3]
    vod = next(r for r in related if r["ticker"] == "VOD")
    assert vod["price"] is None and vod["change_pct"] is None and vod["date"] is None



def test_single_word_name_needs_adjacent_legal_suffix(db):
    pgr = _co(db, "PGR", "Progressive Corp", exchange="NYSE")
    so = _co(db, "SO", "Southern Company", exchange="NYSE")
    by_name, by_ticker = build_index([pgr, so])
    assert mentioned_companies("Progressive policies on Southern Europe", by_name, by_ticker) == []
    found = {c.ticker for c in mentioned_companies("Progressive Corp and Southern Co. results", by_name, by_ticker)}
    assert found == {"PGR"}


def test_index_is_cached_with_ttl(db):
    _co(db, "AAA", "Alpha Beta Industries Inc")
    nrt._cached_index(db)
    _co(db, "BBB", "Gamma Delta Industries Inc")
    by_name, _ = nrt._cached_index(db)
    assert "gamma delta industries" not in by_name



def _px_unit(db, company, day, close, unit, adj=None):
    db.add(MarketPrice(
        company_id=company.id, date=day, close=close, adj_close=adj, quote_currency=unit, source="yfinance",
    ))


def test_quotes_show_pence_as_pounds_with_the_quote_currency(db):
    """TSCO.L cotiza en GBp: 255 peniques se publican como 2,55 GBP, no «255 GBP»."""
    tsco = _co(db, "TSCO.L", "Tesco PLC", currency="GBP", exchange="LSE")
    _px_unit(db, tsco, date(2026, 10, 15), 250.0, "GBp")
    _px_unit(db, tsco, date(2026, 10, 16), 255.0, "GBp")
    db.flush()
    quote = nrt.quotes_for(db, {tsco.id})[tsco.id]
    assert quote["price"] == pytest.approx(2.55)
    assert quote["currency"] == "GBP"
    assert quote["change_pct"] == pytest.approx(2.0)


def test_quote_change_between_pence_and_pounds_rows_is_a_real_move(db):
    """250 GBp ayer y 2,55 GBP hoy es +2 %, no -98,98 %."""
    tsco = _co(db, "TSCO.L", "Tesco PLC", currency="GBP", exchange="LSE")
    _px_unit(db, tsco, date(2026, 10, 15), 250.0, "GBp")
    _px_unit(db, tsco, date(2026, 10, 16), 2.55, "GBP")
    db.flush()
    assert nrt.quotes_for(db, {tsco.id})[tsco.id]["change_pct"] == pytest.approx(2.0)


def test_quote_change_across_a_split_uses_adjusted_closes(db):
    """Split 4:1 entre sesiones: 200 -> 52 es +4 % (ajustado 50 -> 52), no -74 %."""
    nvda = _co(db, "NVDA", "NVIDIA Corporation")
    _px_unit(db, nvda, date(2026, 10, 15), 200.0, "USD", adj=50.0)
    _px_unit(db, nvda, date(2026, 10, 16), 52.0, "USD", adj=52.0)
    db.flush()
    quote = nrt.quotes_for(db, {nvda.id})[nvda.id]
    assert quote["price"] == 52.0
    assert quote["change_pct"] == pytest.approx(4.0)


def test_verified_aliases_spanish_brands(db):
    repsol = _co(db, "REP", "Repsol, S.A.", exchange="BME", currency="EUR")
    aena = _co(db, "AENA", "Aena S.M.E., S.A.", exchange="BME", currency="EUR")
    tesla = _co(db, "TSLA", "Tesla, Inc.")
    by_name, by_ticker = build_index([repsol, aena, tesla])
    # Marca de una palabra sin otro significado corriente: se vincula sola.
    assert {c.ticker for c in mentioned_companies("Repsol sube un 2 % en bolsa", by_name, by_ticker)} == {"REP"}
    assert {c.ticker for c in mentioned_companies("Aena bate récord de pasajeros", by_name, by_ticker)} == {"AENA"}
    # Sin la empresa en companies, el alias no inventa el vinculo.
    assert mentioned_companies("Netflix presenta resultados", by_name, by_ticker) == []
    # Una sigla suelta que no es alias completo sigue sin vincular («rep»
    # no es «repsol»); la palabra-alias completa vincula por diseno.
    assert mentioned_companies("Alert on REP shares", by_name, by_ticker) == []
    # «tesla» la unidad/el inventor en un texto no financiero... se vincula:
    # es el precio de un alias de una palabra; el resto del pipeline (relevancia
    # de la empresa en el titular) filtra la noticia, la tira solo la ordena.
    assert {c.ticker for c in mentioned_companies("Tesla entrega 500.000 coches", by_name, by_ticker)} == {"TSLA"}


def test_verified_aliases_tabla_completa_fijada():
    # Reserva del auditor: la tabla entera queda fijada; quitar o cambiar
    # cualquier alias rompe este test. «sabadell» NO esta: es toponimo
    # (ciudad y club), mismo criterio que echo «santander».
    assert nrt.VERIFIED_ALIASES == {
        "telefonica": "TEF", "nvidia": "NVDA", "microsoft": "MSFT", "broadcom": "AVGO",
        "qualcomm": "QCOM", "palantir": "PLTR", "iberdrola": "IBE", "inditex": "ITX",
        "repsol": "REP", "bbva": "BBVA", "caixabank": "CABK", "aena": "AENA",
        "amadeus": "AMS", "cellnex": "CLNX", "ferrovial": "FER", "acciona": "ANA",
        "indra": "IDR", "grifols": "GRF", "naturgy": "NTGY", "endesa": "ELE",
        "mapfre": "MAP", "redeia": "RED", "spacex": "SPCX",
        "tesla": "TSLA", "netflix": "NFLX",
        "sacyr": "SCYR", "acerinox": "ACX", "vidrala": "VID", "atresmedia": "A3M",
        "ohla": "OHL",
        "enagas": "ENG", "viscofan": "VIS", "bankinter": "BKT", "fluidra": "FDR",
        "almirall": "ALM", "talgo": "TLGO", "deoleo": "OLE", "gestamp": "GEST",
        "elecnor": "ENO", "tubacex": "TUB", "alantra": "ALNT", "azkoyen": "AZK",
        "ercros": "ECR", "iberpapel": "IBG",
        "grenergy": "GRE", "pescanova": "PVA", "ecoener": "ENER",
    }
    assert "sabadell" not in nrt.VERIFIED_ALIASES


def test_verified_aliases_bme_ampliadas(db):
    # Nuevas marcas BME verificadas contra el mapa CNMV de la app.
    sacyr = _co(db, "SCYR", "Sacyr, S.A.", exchange="BME", currency="EUR")
    acerinox = _co(db, "ACX", "Acerinox, S.A.", exchange="BME", currency="EUR")
    prosegur = _co(db, "PSG", "Prosegur, Compañía de Seguridad, S.A.", exchange="BME", currency="EUR")
    by_name, by_ticker = build_index([sacyr, acerinox, prosegur])
    assert {c.ticker for c in mentioned_companies("Sacyr gana un contrato en Chile", by_name, by_ticker)} == {"SCYR"}
    assert {c.ticker for c in mentioned_companies("Acerinox eleva el dividendo", by_name, by_ticker)} == {"ACX"}
    # «prosegur» suelta NO es alias: no enlaza (matriz y filial comparten la palabra).
    assert mentioned_companies("Prosegur crece en efectivo", by_name, by_ticker) == []
    # Y las excluidas por sustantivo comun no vinculan aunque exista el alias inverso.
    assert mentioned_companies("El logista repartio el pedido a tiempo", by_name, by_ticker) == []


def test_prosegur_cash_enlaza_solo_a_cash(db):
    # Auditor #7385: «Prosegur Cash gana un 8 % mas» enlazaba a CASH y a PSG.
    psg = _co(db, "PSG", "Prosegur, Compañía de Seguridad, S.A.", exchange="BME", currency="EUR")
    cash = _co(db, "CASH", "Prosegur Cash, S.A.", exchange="BME", currency="EUR")
    by_name, by_ticker = build_index([psg, cash])
    found = mentioned_companies("Prosegur Cash gana un 8 % mas", by_name, by_ticker)
    assert {c.ticker for c in found} == {"CASH"}
    # «ence» suelta (p. ej. fragmento o palabra) no enlaza a ENC.
    enc = _co(db, "ENC", "Ence Energía y Celulosa, S.A.", exchange="BME", currency="EUR")
    by_name, by_ticker = build_index([enc])
    assert mentioned_companies("la ence de la noticia", by_name, by_ticker) == []


def test_verified_aliases_tanda3_vinculan_y_las_excluidas_no(db):
    cos = [
        _co(db, "ENG", "Enagas, S.A.", exchange="BME", currency="EUR"),
        _co(db, "BKT", "Bankinter, S.A.", exchange="BME", currency="EUR"),
        _co(db, "TLGO", "Talgo, S.A.", exchange="BME", currency="EUR"),
        _co(db, "EBRO", "Ebro Foods, S.A.", exchange="BME", currency="EUR"),
    ]
    by_name, by_ticker = build_index(cos)
    for head, tkr in (("Enagás cierra un acuerdo", "ENG"), ("Bankinter eleva su beneficio", "BKT"), ("Talgo recibe una oferta", "TLGO")):
        assert {c.ticker for c in mentioned_companies(head, by_name, by_ticker)} == {tkr}
    # Palabra comun/toponimo: «Ebro» (rio) suelto no vincula a EBRO.
    assert mentioned_companies("El Ebro baja con fuerza tras las lluvias", by_name, by_ticker) == []


# ---- Bordes de funciones puras (10-dic-2026) ----

def test_name_key_bordes():
    assert nrt._name_key(None) is None
    assert nrt._name_key("") is None
    assert nrt._name_key("Inc.") is None  # solo sufijo legal
    assert nrt._name_key("Orange S.A.") is None  # una palabra < 7 letras
    assert nrt._name_key("Telefonica") == "telefonica"  # una palabra >= 7
    assert nrt._name_key("Banco Pastor") == "banco pastor"


def test_positive_close_y_listed_bordes():
    assert nrt._positive_close(None) is None
    assert nrt._positive_close(0) is None
    assert nrt._positive_close(-3) is None
    assert nrt._positive_close("abc") is None
    assert nrt._listed(None, "USD", object()) is None
    assert nrt._listed(10, "USD", None) is None


def test_session_change_misma_unidad_y_bordes():
    # Misma unidad: variacion simple.
    assert nrt._session_change(None, (110, None, "USD"), (100, None, "USD")) == 10.0
    # Cierres ajustados presentes en ambas filas mandan (split 4:1).
    assert nrt._session_change(None, (100, 100, "USD"), (400, 100, "USD")) == 0.0
    # Cierre previo no positivo: sin variacion.
    assert nrt._session_change(None, (110, None, "USD"), (0, None, "USD")) is None
    assert nrt._session_change(None, (0, None, "USD"), (100, None, "USD")) is None
    # Unidades distintas y sin empresa para convertir: sin variacion.
    assert nrt._session_change(None, (110, None, "USD"), (100, None, "EUR")) is None


def test_name_key_multipalabra_con_clave_corta_no_vincula():
    # Dos palabras pero clave de 5 letras («xy zw»): demasiado generica.
    assert nrt._name_key("Xy Zw Inc.") is None
    # Dos palabras con clave >= 7: vincula.
    assert nrt._name_key("Xy Cdefg Inc.") == "xy cdefg"


def test_session_change_divisas_principales_distintas_da_none():
    from types import SimpleNamespace

    shel = SimpleNamespace(ticker="SHEL", currency="USD")
    # Mismo ticker, una sesion en USD y la otra en GBp: no se comparan (sin FX).
    mixed = nrt._session_change(shel, (110, None, "USD"), (10000, None, "GBp"))
    assert mixed is None
    # Control: ambas sesiones en la misma divisa si dan variacion.
    assert nrt._session_change(shel, (110, None, "USD"), (100, None, "USD")) == 10.0


def test_verified_aliases_tanda4_vinculan(db):
    cos = [
        _co(db, "GRE", "Grenergy Renovables, S.A.", exchange="BME", currency="EUR"),
        _co(db, "PVA", "Pescanova, S.A.", exchange="BME", currency="EUR"),
        _co(db, "ENER", "Ecoener, S.A.", exchange="BME", currency="EUR"),
    ]
    by_name, by_ticker = build_index(cos)
    for head, tkr in (("Grenergy gana un 12 %", "GRE"), ("Pescanova refinancia su deuda", "PVA"), ("Ecoener debuta en Bolsa", "ENER")):
        assert {c.ticker for c in mentioned_companies(head, by_name, by_ticker)} == {tkr}
    # Sin la empresa en el universo, el alias no vincula nada.
    by_name2, by_ticker2 = build_index([])
    assert mentioned_companies("Grenergy gana un 12 %", by_name2, by_ticker2) == []

def test_filial_cotizada_no_enlaza_a_la_matriz_por_alias(db):
    # «Acciona Energía» es ANE; el alias verificado «acciona» -> ANA no debe
    # convertir la mención de la filial en mención de la matriz (mismo falso
    # positivo que Prosegur Cash/PSG, pero por la vía del alias, que salta la
    # guarda del sufijo legal). La matriz sí enlaza si se la cita aparte.
    ana = _co(db, "ANA", "Acciona, S.A.", exchange="BME", currency="EUR")
    ane = _co(db, "ANE", "Acciona Energía, S.A.", exchange="BME", currency="EUR")
    by_name, by_ticker = build_index([ana, ane])
    found = mentioned_companies("Acciona Energía gana un 8 % más", by_name, by_ticker)
    assert {c.ticker for c in found} == {"ANE"}
    both = mentioned_companies(
        "Acciona Energía y Acciona firman un acuerdo", by_name, by_ticker)
    assert {c.ticker for c in both} == {"ANE", "ANA"}
