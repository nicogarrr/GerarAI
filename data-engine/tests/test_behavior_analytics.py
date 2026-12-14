"""Tests de patrones de comportamiento: FIFO interno, umbrales de muestra,
etiquetado de huecos, aislamiento de tenant y lenguaje no diagnóstico."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, DecisionJournalEntry
from app.services.behavior_analytics_service import (
    JournalDecision,
    analyze,
    chase_pattern,
    disposition_pattern,
    follow_through_pattern,
    load_journal_decisions,
    repurchase_pattern,
    rhythm_pattern,
)
from app.services.sim_vs_real_service import COHORT_REAL, COHORT_SIM_DEMO, TradeEvent


def real(ticker, direction, day, price, qty="1", sid=None, currency="USD"):
    return TradeEvent(
        cohort=COHORT_REAL,
        ticker=ticker,
        direction=direction,
        position_effect="open" if direction == "buy" else "close",
        day=day,
        price=Decimal(str(price)) if price is not None else None,
        currency=currency,
        source="manual",
        stable_id=sid,
        quantity=Decimal(str(qty)),
    )


# ---------------------------------------------------------------------------
# Efecto disposición (FIFO interno)
# ---------------------------------------------------------------------------


def _disposition_events():
    events = []
    # 3 ganadoras mantenidas 10 días; 3 perdedoras mantenidas 100 días.
    for i in range(3):
        events.append(real("WIN", "buy", date(2026, 1, 1 + i), 100))
        events.append(real("WIN", "sell", date(2026, 1, 11 + i), 120))
    for i in range(3):
        events.append(real("LOS", "buy", date(2026, 1, 1 + i), 100))
        events.append(real("LOS", "sell", date(2026, 4, 10 + i), 80))
    return events


def test_disposition_observado_con_medias():
    out = disposition_pattern(_disposition_events())
    assert out["status"] == "observado"
    m = out["metricas"]
    assert m["dias_medios_ganadoras"] == pytest.approx(10.0)
    assert m["dias_medios_perdedoras"] == pytest.approx(99.0, abs=1.0)
    assert m["ratio_medias_perdedoras_sobre_ganadoras"] > 1


def test_disposition_sin_datos_suficientes_no_fabrica():
    events = [real("A", "buy", date(2026, 1, 1), 100), real("A", "sell", date(2026, 1, 5), 120)]
    out = disposition_pattern(events)
    assert out["status"] == "sin_datos_suficientes"
    assert out["muestra"] == {"ganadoras": 1, "perdedoras": 0}


def test_fifo_venta_parcial_y_sin_coste():
    events = [
        real("A", "buy", date(2026, 1, 1), 100, qty="2"),
        real("A", "sell", date(2026, 1, 10), 120, qty="1"),  # parcial
        real("B", "sell", date(2026, 1, 10), 50, qty="1"),  # sin compras: sin coste FIFO
    ]
    out = repurchase_pattern(events, window_days=62)
    # No hay perdedoras: sin datos suficientes, sin inventar coste para B.
    assert out["status"] == "sin_datos_suficientes"


def test_divisa_mezclada_se_etiqueta_y_excluye():
    # Compra en USD y venta en EUR: sin FX fechado no hay signo comparable.
    events = [
        real("A", "buy", date(2026, 1, 1), 100, currency="USD"),
        real("A", "sell", date(2026, 1, 10), 120, currency="EUR"),
    ]
    out = disposition_pattern(events)
    assert out["status"] == "sin_datos_suficientes"


def test_mismo_dia_compra_venta_es_ambiguo_no_fifo_fabricado():
    # Compra y venta el mismo día: orden intradía desconocido. La venta se
    # etiqueta ambigua y no alimenta ganadoras/perdedoras.
    events = [
        real("A", "buy", date(2026, 1, 10), 100),
        real("A", "sell", date(2026, 1, 10), 120),
        real("A", "buy", date(2026, 2, 1), 100),
        real("A", "sell", date(2026, 2, 5), 120),
    ]
    out = disposition_pattern(events)
    assert out["ventas_excluidas_por_motivo"].get("orden_mismo_dia_ambiguo") == 1
    assert out["status"] == "sin_datos_suficientes"  # solo queda 1 ganadora


# ---------------------------------------------------------------------------
# Recompra tras pérdida
# ---------------------------------------------------------------------------


def _repurchase_events(days_after: int):
    events = []
    for i in range(3):
        ticker = f"LOS{i}"
        sell_day = date(2026, 2, 1)
        events.append(real(ticker, "buy", date(2026, 1, 1), 100))
        events.append(real(ticker, "sell", sell_day, 80))
        events.append(real(ticker, "buy", sell_day + timedelta(days=days_after), 85))
    return events


def test_recompra_dentro_de_ventana_observada():
    out = repurchase_pattern(_repurchase_events(30))
    assert out["status"] == "observado"
    assert out["muestra"]["con_recompra_en_ventana"] == 3
    assert len(out["evidencia"]) == 3


def test_recompra_fuera_de_ventana_no_cuenta():
    out = repurchase_pattern(_repurchase_events(70))
    assert out["status"] == "observado"
    assert out["muestra"]["con_recompra_en_ventana"] == 0


def test_recompra_mismo_dia_no_cuenta():
    # La recompra el mismo día deja la venta en orden ambiguo (intradía
    # desconocido): se excluye, no se fabrica desenlace ni recompra.
    out = repurchase_pattern(_repurchase_events(0))
    assert out["status"] == "sin_datos_suficientes"
    assert out["muestra"]["ventas_con_perdida"] == 0


# ---------------------------------------------------------------------------
# Seguimiento de decisiones del diario
# ---------------------------------------------------------------------------


def test_follow_through_clases():
    decisions = [
        JournalDecision("ASTS", "ampliar", date(2026, 1, 1)),
        JournalDecision("ITX.MC", "salir", date(2026, 1, 1)),
        JournalDecision("NVDA", "vigilar", date(2026, 1, 1)),
        JournalDecision("MSFT", "mantener", date(2026, 1, 1)),
        JournalDecision("TSLA", "reducir", date(2026, 1, 1)),
    ]
    events = [
        real("ASTS", "buy", date(2026, 1, 5), 100),  # coherente
        real("ITX.MC", "buy", date(2026, 1, 5), 40),  # contraria
        real("NVDA", "sell", date(2026, 1, 5), 900),  # operacion_no_anunciada
        # MSFT: sin operación posterior -> coherente (mantener no espera op)
        # TSLA: sin operación posterior -> sin_operacion_posterior
    ]
    out = follow_through_pattern(decisions, events)
    assert out["status"] == "observado"
    tot = out["metricas"]["totales"]
    assert tot["coherente"] == 2
    assert tot["contraria"] == 1
    assert tot["operacion_no_anunciada"] == 1
    assert tot["sin_operacion_posterior"] == 1


def test_follow_through_sin_decisiones():
    out = follow_through_pattern([], [real("A", "buy", date(2026, 1, 1), 1)])
    assert out["status"] == "sin_datos_suficientes"


# ---------------------------------------------------------------------------
# Ritmo de operaciones
# ---------------------------------------------------------------------------


def test_rhythm_observado_y_umbral():
    few = [real("A", "buy", date(2026, 1, 1), 1), real("A", "sell", date(2026, 2, 1), 1)]
    assert rhythm_pattern(few)["status"] == "sin_datos_suficientes"

    events = []
    for month, n in ((1, 2), (2, 2), (3, 10)):
        for i in range(n):
            events.append(real("A", "buy", date(2026, month, 1 + i), 100))
    out = rhythm_pattern(events)
    assert out["status"] == "observado"
    assert out["metricas"]["mediana_ops_mes"] == 2
    assert out["metricas"]["max_ops_mes"] == 10
    assert out["metricas"]["mes_max"] == "2026-03"


# ---------------------------------------------------------------------------
# Compra tras subida (lookup inyectado)
# ---------------------------------------------------------------------------


def test_chase_no_calculable_sin_lookup():
    events = [real("A", "buy", date(2026, 1, 10), 100) for _ in range(5)]
    out = chase_pattern(events, None)
    assert out["status"] == "no_calculable"
    assert "sin histórico" in out["motivo"]


def test_chase_observado_y_sin_dato_previo():
    events = [real("A", "buy", date(2026, 1, 10 + i), 100) for i in range(5)]
    lookup = lambda ticker, day: 12.0 if day.day in (10, 11) else (None if day.day == 12 else 2.0)
    out = chase_pattern(events, lookup)
    assert out["status"] == "observado"
    assert out["muestra"]["compras_evaluadas"] == 4
    assert out["muestra"]["compras_sin_dato_previo"] == 1
    assert out["muestra"]["tras_subida_umbral"] == 2
    assert out["metricas"]["pct_compras_tras_subida"] == 50.0


# ---------------------------------------------------------------------------
# Panel completo: forma y lenguaje
# ---------------------------------------------------------------------------


def test_analyze_devuelve_cinco_patrones_con_aviso_no_diagnostico():
    out = analyze(_disposition_events(), [], None)
    assert [p["pattern"] for p in out["patterns"]] == [
        "mantener_perdedoras_vs_ganadoras",
        "recompra_tras_perdida",
        "seguimiento_de_decisiones",
        "ritmo_de_operaciones",
        "compra_tras_subida",
    ]
    assert "no son diagnóstico" in out["aviso"]
    # Las cohortes simuladas nunca alimentan patrones de comportamiento real.
    sim = TradeEvent(
        cohort=COHORT_SIM_DEMO,
        ticker="ASTS",
        direction="buy",
        position_effect="open",
        day=date(2026, 1, 1),
        price=Decimal("100"),
        currency="EUR",
        source="demo",
        stable_id="d1",
        quantity=Decimal("1"),
    )
    out_sim = analyze([sim], [], None)
    assert all(p["status"] in ("sin_datos_suficientes", "no_calculable") for p in out_sim["patterns"])


# ---------------------------------------------------------------------------
# Aislamiento de tenant en la carga del diario
# ---------------------------------------------------------------------------


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = 1
        yield session


def test_load_journal_decisions_no_cruza_tenants(db):
    company = Company(ticker="ASTS", name="ASTS", exchange="X", sector="S", industry="I", company_type="operating", valuation_model="standard")
    db.add(company)
    db.flush()
    for tenant, rationale in ((1, "del tenant 1"), (2, "del tenant 2")):
        db.info["tenant_id"] = tenant  # el guard de escritura exige contexto del dueño
        db.add(
            DecisionJournalEntry(
                tenant_id=tenant,
                company_id=company.id,
                decision="ampliar",
                rationale=rationale,
                decision_date=date(2026, 1, 1),
            )
        )
        db.flush()  # flush por tenant: el hook valida contexto en cada pasada
    db.info["tenant_id"] = 1

    decisions, report = load_journal_decisions(db)
    assert len(decisions) == 1
    assert decisions[0].ticker == "ASTS"
    assert decisions[0].decision == "ampliar"
    assert report["cargadas"] == 1
    assert report["excluidas_sin_ticker_o_fecha"] == 0
    assert report["limite_alcanzado"] is False



# ---------------------------------------------------------------------------
# Residuales del FAV: contabilidad FIFO con base ambigua y diario acotado
# ---------------------------------------------------------------------------


def test_lote_de_dia_ambiguo_no_es_base_fifo_fiable_posterior():
    # Día 10 ambiguo (compra+venta). La venta posterior del día 20 consumiría
    # el lote comprado el día 10: base no fiable, se etiqueta y excluye.
    events = [
        real("A", "buy", date(2026, 1, 1), 100),
        real("A", "buy", date(2026, 1, 10), 100),
        real("A", "sell", date(2026, 1, 10), 120),  # ambigua: excluida
        real("A", "sell", date(2026, 1, 20), 130),  # consume lote ambiguo
    ]
    out = disposition_pattern(events)
    excluidas = out["ventas_excluidas_por_motivo"]
    assert excluidas.get("orden_mismo_dia_ambiguo") == 1
    assert excluidas.get("base_fifo_ambigua") == 1
    assert out["status"] == "sin_datos_suficientes"  # ninguna venta fiable


def test_contaminacion_ambigua_conservadora_mientras_queden_lotes_afectados():
    # La venta ambigua no consume lotes (orden desconocido): mientras la cola
    # contenga un lote del día ambiguo, toda venta posterior se etiqueta
    # base_fifo_ambigua. Conservador y honesto: no se fabrica desenlace.
    events = [
        real("A", "buy", date(2026, 1, 1), 100),
        real("A", "buy", date(2026, 1, 10), 100),
        real("A", "sell", date(2026, 1, 10), 120, qty="2"),  # ambigua: no consume
        real("A", "buy", date(2026, 1, 15), 100),
        real("A", "sell", date(2026, 1, 20), 130),  # cola aún con lote del día 10
    ]
    out = disposition_pattern(events)
    excluidas = out["ventas_excluidas_por_motivo"]
    assert excluidas.get("orden_mismo_dia_ambiguo") == 1
    assert excluidas.get("base_fifo_ambigua") == 1
    # Un valor distinto, sin día ambiguo, no se contamina.
    events += [
        real("B", "buy", date(2026, 1, 1), 50),
        real("B", "sell", date(2026, 1, 20), 60),
    ]
    out = disposition_pattern(events)
    assert "base_fifo_ambigua" in out["ventas_excluidas_por_motivo"]
    assert out["muestra"]["ganadoras"] == 1  # solo la venta limpia de B


def test_diario_acotado_y_exclusiones_contadas(db):
    company = Company(
        ticker="ASTS", name="ASTS", exchange="X", sector="S", industry="I",
        company_type="operating", valuation_model="standard",
    )
    db.add(company)
    db.flush()
    for i in range(5):
        db.add(DecisionJournalEntry(
            tenant_id=1, company_id=company.id, decision="vigilar",
            rationale="r", decision_date=date(2026, 1, 1 + i),
        ))
    db.flush()
    decisions, report = load_journal_decisions(db, limit=3)
    assert len(decisions) == 3
    assert report["limite"] == 3
    assert report["limite_alcanzado"] is True


def test_analyze_expone_informe_de_carga_del_diario():
    out = analyze([], [], None, journal_load_report={"cargadas": 0, "limite": 5000})
    assert out["carga_diario"]["limite"] == 5000
