"""Tests del seguimiento simulado vs real: emparejamiento acotado, semántica
de posición, guarda de divisa, cobertura, aislamiento de tenant y reglas
duras (sin dedupe por semejanza, sin P&L cruzado, huecos etiquetados)."""

from datetime import date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, Transaction
from app.models.paper_trading import PaperTrade
from app.services.sim_vs_real_service import (
    COHORT_REAL,
    COHORT_SIM_DEMO,
    COHORT_SIM_LLM,
    PAIRING_WINDOW_DAYS,
    TradeEvent,
    compare,
    demo_event_from_payload,
    llm_event_from_row,
    load_llm_events,
    load_real_events,
    real_event_from_row,
    real_source_label,
)


def ev(
    cohort, ticker, direction, day, price=None, currency="USD", source="t",
    sid=None, qty=None, effect=None,
):
    if effect is None:
        effect = {"buy": "open", "sell": "close"}[direction]
    return TradeEvent(
        cohort=cohort,
        ticker=ticker,
        direction=direction,
        position_effect=effect,
        day=day,
        price=Decimal(str(price)) if price is not None else None,
        currency=currency,
        source=source,
        stable_id=sid,
        quantity=Decimal(str(qty)) if qty is not None else None,
    )


# ---------------------------------------------------------------------------
# Normalización
# ---------------------------------------------------------------------------


def test_real_source_label_manual_y_prefijos():
    assert real_source_label(None) == "manual"
    assert real_source_label("") == "manual"
    assert real_source_label("ibkr:487001") == "importada:ibkr"
    assert real_source_label("degiro:ABC-1") == "importada:degiro"


def test_llm_event_solo_propuestas_ejecutadas_y_semantica():
    pending = PaperTrade(
        proposal_key="run:ASTS:long",
        ticker="asts",
        direction="long",
        horizon="short",
        thesis="t",
        conviction=Decimal("0.8"),
        proposed_entry=Decimal("100"),
        stop=Decimal("90"),
        target=Decimal("120"),
        quantity=Decimal("1"),
        inference_basis="b",
    )
    assert llm_event_from_row(pending) is None  # pendiente: no es operación

    pending.entry_at = datetime(2026, 1, 10, 15, 30)
    pending.entry_price = Decimal("101.50")
    pending.currency = None
    pending.proposal_currency = "USD"
    event = llm_event_from_row(pending)
    assert event is not None
    assert event.cohort == COHORT_SIM_LLM
    assert event.direction == "buy"
    assert event.position_effect == "open"  # largo = apertura larga
    assert event.currency == "USD"  # cae a la divisa declarada de propuesta

    short = PaperTrade(
        proposal_key="run:TSLA:short", ticker="TSLA", direction="short",
        horizon="short", thesis="t", conviction=Decimal("0.5"),
        proposed_entry=Decimal("200"), stop=Decimal("210"), target=Decimal("180"),
        quantity=Decimal("1"), inference_basis="b",
        entry_at=datetime(2026, 1, 10, 15, 30), entry_price=Decimal("200"),
    )
    assert llm_event_from_row(short).position_effect == "open_short"


def test_demo_event_rechazados_campos_y_efecto():
    assert demo_event_from_payload({"status": "rejected", "symbol": "ASTS", "side": "buy"}) is None
    # Sin openClose no se infiere efecto: la fila queda fuera.
    assert demo_event_from_payload(
        {"status": "filled", "symbol": "ASTS", "side": "buy", "executedAt": datetime(2026, 2, 1)}
    ) is None
    filled = demo_event_from_payload(
        {
            "status": "filled",
            "symbol": "asts ",
            "side": "buy",
            "openClose": "open",
            "fillPrice": 25.4,
            "quantity": 10,
            "currency": "EUR",
            "clientOrderId": "cli-1",
            "executedAt": datetime(2026, 2, 1, 10, 0),
        }
    )
    assert filled is not None
    assert filled.cohort == COHORT_SIM_DEMO
    assert filled.ticker == "ASTS"
    assert filled.position_effect == "open"
    assert filled.quantity == Decimal("10")


# ---------------------------------------------------------------------------
# Comparación: emparejamiento, ventana, ambigüedad, cobertura, divisas
# ---------------------------------------------------------------------------


def test_emparejamiento_por_ticker_direccion_efecto_y_dia_mas_cercano():
    events = [
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 10), price=100, sid="d1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 12), price=110, sid="r1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 25), price=130, sid="r2"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert cohort["paired_ops"] == 1
    pair = cohort["pairs"][0]
    assert pair["real"]["stable_id"] == "r1"  # el más cercano
    assert pair["entry_price_delta_pct"] == pytest.approx(10.0)
    assert pair["days_delta"] == 2
    assert out["real_ops"] == 2  # la segunda compra queda, no se descarta


def test_ventana_de_emparejamiento_acotada():
    justo = [
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 1), price=100, sid="p1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 1) .replace(day=1 + PAIRING_WINDOW_DAYS), price=100, sid="r1"),
    ]
    out = compare(justo)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)
    assert cohort["paired_ops"] == 1

    fuera = [
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 1), price=100, sid="p1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 3, 15), price=100, sid="r1"),
    ]
    out = compare(fuera)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)
    assert cohort["paired_ops"] == 0
    assert cohort["unpaired"][0]["motivo"] == "fuera_de_ventana"


def test_ambiguedad_de_empate_expuesta():
    events = [
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 10), price=100, sid="d1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 9), price=101, sid="r1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 11), price=102, sid="r2"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert cohort["paired_ops"] == 1
    assert cohort["ambiguous_pairings"] == 1
    # Determinista: empate de distancia -> la fecha más temprana (r1).
    assert cohort["pairs"][0]["real"]["stable_id"] == "r1"


def test_short_simulado_sin_contraparte_semantica():
    events = [
        ev(COHORT_SIM_LLM, "TSLA", "sell", date(2026, 1, 9), price=200, sid="p1", effect="open_short"),
        ev(COHORT_REAL, "TSLA", "sell", date(2026, 1, 10), price=190, sid="r1"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)
    assert cohort["paired_ops"] == 0
    assert cohort["unpaired"][0]["motivo"] == "sin_contraparte_semantica"
    assert any("apertura de corto simulada" in a for a in out["assumptions"])


def test_guarda_de_divisa_en_delta_de_precio():
    # Divisa distinta: sin tipo de cambio fechado no hay comparación válida.
    events = [
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 9), price=100, currency="USD", sid="p1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, currency="EUR", sid="r1"),
    ]
    out = compare(events)
    pair = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)["pairs"][0]
    assert pair["entry_price_delta_pct"] is None
    assert pair["price_delta_status"] == "divisa_distinta"

    sin_divisa = [
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 9), price=100, currency=None, sid="p2"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r2"),
    ]
    out = compare(sin_divisa)
    pair = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)["pairs"][0]
    assert pair["price_delta_status"] == "sin_divisa"


def test_fills_identicos_se_conservan_sin_dedupe():
    events = [
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r2"),
    ]
    out = compare(events)
    assert out["real_ops"] == 2
    assert "no se deduplican" in out["real_unpaired_note"]


def test_cobertura_separa_solo_real_solo_simulado_emparejado():
    events = [
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100),
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 9), price=99, sid="p1"),
        ev(COHORT_REAL, "ITX.MC", "buy", date(2026, 1, 10), price=40, currency="EUR"),
        ev(COHORT_SIM_DEMO, "NVDA", "buy", date(2026, 1, 10), price=800),
    ]
    out = compare(events)
    cov = out["coverage"]
    assert (cov["instrumentos"], cov["emparejados"], cov["solo_real"], cov["solo_simulado"]) == (3, 1, 1, 1)


def test_sin_datos_de_precio_o_fecha_etiquetados_no_inventados():
    events = [
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 9), price=None, sid="p1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r1"),
    ]
    out = compare(events)
    pair = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)["pairs"][0]
    assert pair["price_delta_status"] == "sin_dato"
    assert pair["timing_status"] == "ok"


def test_cada_simulado_y_real_entra_como_mucho_en_un_par():
    events = [
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 10), price=100, sid="d1"),
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 11), price=101, sid="d2"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r1"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert cohort["paired_ops"] == 1
    assert len(cohort["unpaired"]) == 1


# ---------------------------------------------------------------------------
# Aislamiento de tenant en cargas ORM (sqlite en memoria)
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def _company(db, ticker):
    company = Company(
        ticker=ticker, name=ticker, exchange="X", sector="S", industry="I",
        company_type="operating", valuation_model="standard",
    )
    db.add(company)
    db.flush()
    return company


def _real(db, company, tenant, action, day, price, external_id=None):
    row = Transaction(
        tenant_id=tenant,
        company_id=company.id,
        trade_date=day,
        action=action,
        quantity=Decimal("1"),
        price=Decimal(str(price)),
        currency="USD",
        external_id=external_id,
    )
    db.add(row)
    db.flush()
    return row


def _llm(db, tenant, ticker, entry_day, key):
    row = PaperTrade(
        tenant_id=tenant,
        proposal_key=key,
        ticker=ticker,
        direction="long",
        horizon="short",
        thesis="t",
        conviction=Decimal("0.5"),
        proposed_entry=Decimal("100"),
        stop=Decimal("90"),
        target=Decimal("110"),
        quantity=Decimal("1"),
        inference_basis="b",
        entry_at=datetime(entry_day.year, entry_day.month, entry_day.day, 12, 0),
        entry_price=Decimal("100"),
    )
    db.add(row)
    db.flush()
    return row


def test_load_real_events_no_cruza_tenants(db):
    asts = _company(db, "ASTS")
    _real(db, asts, 1, "buy", date(2026, 1, 10), 100, external_id="ibkr:1")
    _real(db, asts, 1, "withholding", date(2026, 1, 12), 5)  # pata de caja fuera
    db.info["tenant_id"] = 2  # el guard de escritura exige contexto del tenant dueño
    _real(db, asts, 2, "buy", date(2026, 1, 11), 200, external_id="ibkr:2")
    db.info["tenant_id"] = 1

    events = load_real_events(db)
    assert [e.stable_id for e in events] == ["ibkr:1"]
    assert events[0].position_effect == "open"

    db.info["tenant_id"] = 2
    events = load_real_events(db)
    assert [e.stable_id for e in events] == ["ibkr:2"]


def test_load_llm_events_no_cruza_tenants(db):
    _llm(db, 1, "ASTS", date(2026, 1, 10), "k-tenant-1")
    db.info["tenant_id"] = 2  # el guard de escritura exige contexto del tenant dueño
    _llm(db, 2, "ASTS", date(2026, 1, 11), "k-tenant-2")
    db.info["tenant_id"] = 1

    assert [e.stable_id for e in load_llm_events(db)] == ["k-tenant-1"]
    db.info["tenant_id"] = 2
    assert [e.stable_id for e in load_llm_events(db)] == ["k-tenant-2"]


# ---------------------------------------------------------------------------
# Confianza de las filas demo declaradas por el cliente
# ---------------------------------------------------------------------------


def test_filas_demo_solo_alimentan_su_cohorte():
    """Una fila demo declarada no puede contaminar las cohortes verificadas."""
    demo = demo_event_from_payload(
        {
            "status": "filled", "symbol": "ASTS", "side": "buy", "openClose": "open",
            "fillPrice": 1, "quantity": 1, "currency": "USD",
            "clientOrderId": "ibkr:1",  # intenta suplantar identidad de import
            "executedAt": datetime(2026, 1, 10, 10, 0),
        }
    )
    assert demo is not None
    assert demo.cohort == COHORT_SIM_DEMO  # jamás entra como real
    out = compare([demo, ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="ibkr:1")])
    assert out["real_ops"] == 1
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert "no verificada por el servidor" in cohort["cohort_label"]



# ---------------------------------------------------------------------------
# Wire defensivo de la cohorte demo (A1/A2 del HOLD independiente)
# ---------------------------------------------------------------------------


def _demo_payload(**kw):
    base = {
        "status": "filled",
        "kind": "accion",
        "symbol": "ASTS",
        "side": "buy",
        "openClose": "open",
        "fillPrice": 25.4,
        "quantity": 10,
        "currency": "EUR",
        "clientOrderId": "cli-1",
        "executedAt": datetime(2026, 2, 1, 10, 0),
    }
    base.update(kw)
    return base


def test_demo_wire_ms_epoch_convierte_a_dia_madrid():
    # 2026-02-01T00:30:00Z es 01:30 en Madrid: mismo día civil.
    ms = datetime(2026, 2, 1, 0, 30, tzinfo=__import__("datetime").timezone.utc).timestamp() * 1000
    event = demo_event_from_payload(_demo_payload(executedAt=int(ms)))
    assert event is not None
    assert event.day == date(2026, 2, 1)


def test_demo_wire_iso_string_aceptada():
    event = demo_event_from_payload(_demo_payload(executedAt="2026-02-01T10:00:00+00:00"))
    assert event is not None
    assert event.day == date(2026, 2, 1)


def test_demo_wire_segundos_y_futuro_rechazados():
    segundos = int(datetime(2026, 2, 1, tzinfo=__import__("datetime").timezone.utc).timestamp())
    event = demo_event_from_payload(_demo_payload(executedAt=segundos))
    assert event is not None
    assert event.day is None  # segundos: escala no aceptada, fecha no reinterpretada
    futuro_ms = (datetime.now(__import__("datetime").timezone.utc).timestamp() + 3 * 86400) * 1000
    event = demo_event_from_payload(_demo_payload(executedAt=int(futuro_ms)))
    assert event is not None
    assert event.day is None


def test_demo_filas_no_comparables_excluidas():
    for kind in ("opcion", "fx", "split"):
        assert demo_event_from_payload(_demo_payload(kind=kind)) is None
    assert demo_event_from_payload(_demo_payload(kind="accion")) is not None


def test_demo_valores_malformados_no_lanzan():
    # Nada de esto puede lanzar: o descarta la fila o deja el campo en None.
    assert demo_event_from_payload(_demo_payload(symbol=123)) is None
    assert demo_event_from_payload(_demo_payload(symbol=["ASTS"])) is None
    event = demo_event_from_payload(_demo_payload(fillPrice=float("nan"), quantity=float("inf")))
    assert event is not None
    assert event.price is None
    assert event.quantity is None
    event = demo_event_from_payload(_demo_payload(fillPrice="abc", quantity="1e999"))
    assert event is not None
    assert event.price is None or event.price.is_finite()
    assert event.quantity is None or event.quantity.is_finite()
    assert demo_event_from_payload("no es dict") is None
    assert demo_event_from_payload(_demo_payload(side=5)) is None


def test_cronologia_manda_sobre_candidato_sin_fecha():
    # Una real fechada en ventana gana a una sin fecha aunque esta vaya antes.
    events = [
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 10), price=100, sid="d1"),
        TradeEvent(
            cohort=COHORT_REAL, ticker="ASTS", direction="buy", position_effect="open",
            day=None, price=Decimal("99"), currency="USD", source="manual", stable_id="r-sin-fecha",
        ),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 12), price=101, sid="r-fechada"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert cohort["paired_ops"] == 1
    assert cohort["pairs"][0]["real"]["stable_id"] == "r-fechada"
    assert cohort["pairs"][0]["timing_status"] == "ok"



def test_sim_sin_fecha_no_empareja_va_a_sin_cronologia():
    events = [
        TradeEvent(
            cohort=COHORT_SIM_DEMO, ticker="ASTS", direction="buy", position_effect="open",
            day=None, price=Decimal("100"), currency="USD", source="t", stable_id="d-sin-fecha",
        ),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r1"),
    ]
    out = compare(events)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_DEMO)
    assert cohort["paired_ops"] == 0
    assert cohort["sin_cronologia"][0]["motivo"] == "sin_cronologia"
    assert cohort["sin_cronologia"][0]["event"]["stable_id"] == "d-sin-fecha"


def test_real_compartida_entre_cohortes_expuesta():
    events = [
        ev(COHORT_SIM_DEMO, "ASTS", "buy", date(2026, 1, 10), price=100, sid="d1"),
        ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 11), price=101, sid="p1"),
        ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 10), price=100, sid="r1"),
    ]
    out = compare(events)
    compartida = out["real_compartida_entre_cohortes"]
    assert compartida["conteo"] == 1
    assert compartida["stable_ids"] == ["r1"]


def test_cota_complejidad_expuesta_sin_emparejar():
    events = [ev(COHORT_SIM_LLM, "ASTS", "buy", date(2026, 1, 1), price=1, sid=f"p{i}") for i in range(5)]
    events += [ev(COHORT_REAL, "ASTS", "buy", date(2026, 1, 1), price=1, sid="r1")]
    out = compare(events, max_ops_per_cohort=3)
    cohort = next(c for c in out["cohorts"] if c["cohort"] == COHORT_SIM_LLM)
    assert cohort["status"] == "excede_cota_complejidad"
    assert cohort["paired_ops"] == 0
