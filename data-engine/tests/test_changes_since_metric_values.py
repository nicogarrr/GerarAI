"""«Qué ha cambiado» (idea Jera Value): valor anterior → nuevo por métrica en changes-since,
derivado de los hechos ya guardados (sin migraciones)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import Base, Company, FinancialFact
from app.services.company_changes_service import changes_since

SINCE = datetime(2026, 10, 1, tzinfo=UTC)
NOW = datetime(2026, 10, 20, tzinfo=UTC)


def _fact(db, company, metric, value, period, when, source="sec_xbrl"):
    db.add(FinancialFact(company_id=company.id, metric=metric, value=Decimal(value), unit="USD", period=period,
                         source_type=source, created_at=when, updated_at=when))


def test_changes_since_lists_old_and_new_value_per_metric():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        company = Company(ticker="CHG", name="Change Co", exchange="NASDAQ", currency="USD", sector="T", industry="T",
                          company_type="stock", valuation_model="dcf", special_sources=[], special_risks=[], factor_tags=[])
        db.add(company)
        db.flush()
        before, after = datetime(2026, 9, 1, tzinfo=UTC), datetime(2026, 10, 15, tzinfo=UTC)
        _fact(db, company, "revenue", "100", "FY2025", before)
        _fact(db, company, "revenue", "104", "FY2025", after)  # revisión del mismo periodo
        _fact(db, company, "fcf", "20", "Q2 2026", before)
        _fact(db, company, "fcf", "26", "Q3 2026", after)  # periodo nuevo
        _fact(db, company, "eps", "1.5", "Q3 2026", after)  # sin dato previo
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    by_metric = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by_metric["revenue"]["anterior"]["valor"] == 100.0 and by_metric["revenue"]["nuevo"]["valor"] == 104.0
    assert by_metric["fcf"]["anterior"]["periodo"] == "Q2 2026" and by_metric["fcf"]["nuevo"]["periodo"] == "Q3 2026"
    assert by_metric["eps"]["anterior"] is None
    assert all(c["fuente"] == "sec_xbrl" for c in out["cambios_metricas"])


def _db_with_company():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    db = Session(engine)
    company = Company(ticker="GOOGL", name="Alphabet", exchange="NASDAQ", currency="USD", sector="T", industry="T",
                      company_type="stock", valuation_model="dcf", special_sources=[], special_risks=[], factor_tags=[])
    db.add(company)
    db.flush()
    return db, company


def test_changes_since_never_compares_across_a_decade():
    """Un relleno historico guardado despues (FY2013) no puede ser el 'anterior' de FY2023."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "capex", "-7358", "FY2013", datetime(2026, 9, 20, tzinfo=UTC))  # relleno, el mas reciente guardado
        _fact(db, company, "capex", "32250", "FY2023", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    # Contrato #10824: FY2023 ingerido en 2026 es relleno historico, no
    # novedad desde la visita: ni siquiera se lista (antes salia con
    # anterior=None). Nunca un salto de 10 anios.
    assert "capex" not in {c["metric"] for c in out["cambios_metricas"]}


def test_changes_since_compares_with_the_adjacent_period_and_declares_both():
    db, company = _db_with_company()
    with db:
        _fact(db, company, "capex", "-7358", "FY2013", datetime(2026, 9, 25, tzinfo=UTC))
        # Periodos recientes (contrato #10824: el relleno historico no es
        # novedad); el FY2013 de arriba sigue siendo el relleno a ignorar.
        _fact(db, company, "capex", "30000", "FY2024", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "capex", "32250", "FY2025", datetime(2026, 10, 15, tzinfo=UTC))
        _fact(db, company, "fcf", "10", "Q1 2026", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "fcf", "12", "Q4 2025", datetime(2026, 9, 2, tzinfo=UTC))
        _fact(db, company, "fcf", "15", "Q2 2026", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert (by["capex"]["anterior"]["periodo"], by["capex"]["nuevo"]["periodo"]) == ("FY2024", "FY2025")
    # trimestral: el trimestre inmediatamente previo, aunque se guardara antes que otro mas lejano
    assert (by["fcf"]["anterior"]["periodo"], by["fcf"]["nuevo"]["periodo"]) == ("Q1 2026", "Q2 2026")


def test_changes_since_does_not_mix_annual_and_quarterly_or_unknown_periods():
    db, company = _db_with_company()
    with db:
        _fact(db, company, "revenue", "400", "FY2025", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "110", "Q1 2026", datetime(2026, 10, 15, tzinfo=UTC))
        _fact(db, company, "eps", "1", "TTM", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "eps", "2", "FY2026", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by["revenue"]["anterior"] is None
    assert by["eps"]["anterior"] is None


def test_changes_since_sec_xbrl_format_fy_and_q_consecutive():
    """Formatos reales de la ingesta SEC/XBRL ("<fecha fin>:FY" / ":Qn")."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "revenue", "350", "2024-12-31:FY", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "385", "2025-12-31:FY", datetime(2026, 10, 15, tzinfo=UTC))
        _fact(db, company, "capex", "-10", "2026-03-31:Q1", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "capex", "-12", "2026-06-30:Q2", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert (by["revenue"]["anterior"]["periodo"], by["revenue"]["nuevo"]["periodo"]) == ("2024-12-31:FY", "2025-12-31:FY")
    assert (by["capex"]["anterior"]["periodo"], by["capex"]["nuevo"]["periodo"]) == ("2026-03-31:Q1", "2026-06-30:Q2")


def test_changes_since_sec_xbrl_old_backfill_is_not_the_previous_period():
    """El caso GOOGL real: relleno 2013 guardado antes de la visita no es el
    'anterior' del FY2023 que llego despues."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "capex", "-7358", "2013-12-31:FY", datetime(2026, 9, 20, tzinfo=UTC))
        _fact(db, company, "capex", "32250", "2023-12-31:FY", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    # Contrato #10824: ambos periodos son relleno historico en 2026; no se
    # listan como novedad (antes: listado con anterior=None).
    assert "capex" not in {c["metric"] for c in out["cambios_metricas"]}


def test_changes_since_window_edges_are_fixed():
    """Bordes de la ventana: FY-2 -> None; Q-5 -> None; Q-4 -> pareja;
    un periodo FUTURO en el historico no se empareja; FY y Q no se mezclan."""
    db, company = _db_with_company()
    with db:
        # FY-2: 730 dias atras, fuera de la ventana
        _fact(db, company, "revenue", "1", "2023-12-31:FY", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "2", "2025-12-31:FY", datetime(2026, 10, 15, tzinfo=UTC))
        # Q-5: cinco trimestres atras, fuera
        _fact(db, company, "capex", "1", "2025-06-30:Q2", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "capex", "2", "2026-09-30:Q3", datetime(2026, 10, 15, tzinfo=UTC))
        # Q-4: cuatro trimestres atras, dentro (el borde lejano legitimo)
        _fact(db, company, "fcf", "1", "2025-09-30:Q3", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "fcf", "2", "2026-09-30:Q3", datetime(2026, 10, 15, tzinfo=UTC))
        # Solo hay un periodo futuro y uno anual: ninguno es el anterior
        _fact(db, company, "eps", "1", "2026-12-31:Q4", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "eps", "9", "2025-12-31:FY", datetime(2026, 9, 2, tzinfo=UTC))
        _fact(db, company, "eps", "2", "2026-03-31:Q1", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    by = {c["metric"]: c for c in out["cambios_metricas"]}
    assert by["revenue"]["anterior"] is None
    assert by["capex"]["anterior"] is None
    assert by["fcf"]["anterior"]["periodo"] == "2025-09-30:Q3"
    assert by["eps"]["anterior"] is None


def test_changes_since_same_end_date_is_the_same_period_not_a_change():
    """Dos facts con la misma fecha fin son el mismo periodo (aunque el label
    fiscal difiera, p. ej. datos sucios): nunca un 'cambio'. Un gap de 0 no es
    un periodo anterior."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "eps", "1", "2026-03-31:Q1", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "eps", "2", "2026-03-31:Q3", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    change = {c["metric"]: c for c in out["cambios_metricas"]}["eps"]
    assert change["anterior"] is None


def test_changes_since_never_mixes_kinds_even_when_slots_coincide():
    """El filtro de tipo esta fijado: un FY cuyo indice cae dentro de la
    ventana trimestral NO es el anterior de un Q (las escalas FY/Q no se
    solapan en produccion, pero el guardarraíl queda medido)."""
    db, company = _db_with_company()
    with db:
        # 0022*366+51 = 8103; Q1 2026 = 8104 -> gap 1 en bruto: solo el filtro
        # de tipo impide el emparejamiento.
        _fact(db, company, "fcf", "1", "0022-02-20:FY", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "fcf", "2", "2026-03-31:Q1", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    change = {c["metric"]: c for c in out["cambios_metricas"]}["fcf"]
    assert change["anterior"] is None


def test_changes_since_future_fy_in_history_is_not_the_previous_period():
    """Un FY futuro en el historico no es el anterior: la ventana exige que el
    candidato sea estrictamente previo (gap positivo y dentro del anio)."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "revenue", "9", "2027-12-31:FY", datetime(2026, 9, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "2", "2026-12-31:FY", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, SINCE, now=NOW)
    change = {c["metric"]: c for c in out["cambios_metricas"]}["revenue"]
    assert change["anterior"] is None


def test_changes_since_only_recent_window():
    """Referencia de hace meses: se recorta a 30 dias y lo anterior no sale."""
    db, company = _db_with_company()
    with db:
        _fact(db, company, "revenue", "100", "FY2025", datetime(2026, 8, 1, tzinfo=UTC))
        _fact(db, company, "revenue", "104", "FY2025", datetime(2026, 10, 15, tzinfo=UTC))
        db.commit()
        out = changes_since(db, company.id, datetime(2026, 1, 1, tzinfo=UTC), now=NOW)
    assert out["since"] == "2026-09-20T00:00:00+00:00"
    # El hecho de agosto queda como anterior comparable, no como novedad:
    # la novedad es solo la de octubre.
    assert [c["nuevo"]["fecha"][:10] for c in out["cambios_metricas"]] == ["2026-10-15"]
    assert out["hechos"]["total"] == 1
