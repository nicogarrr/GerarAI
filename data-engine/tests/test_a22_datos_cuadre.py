"""A22 datos/cuadre — dataset de empresas-trampa (definición única de deuda neta).

Trampas que hacían divergir superficies con la misma etiqueta:
1. ADR marcado sin ratio válido: la cap/EV del Informe usaba ratio 1,0 en
   silencio (inflada xN) mientras PER/valoración/ficha daban N/D.
2. Inversiones a corto materiales (tipo PLTR): el EV del Informe y la deuda
   neta TTM no las restaban; el panel oficial de ficha y el puente del DCF
   sí. Misma empresa, dos «deudas netas» y dos EV.
3. Marcador de tesis: un hueco de deuda neta se convertía en 0 en el texto.
Definición canónica: net_debt.ex_leases.v2 = deuda ex-arrendamientos − caja
− inversiones a corto declaradas en el mismo cierre y divisa.
"""
from datetime import date
from decimal import Decimal

import pytest

from app.services.analyst_report import build_market
from app.services.expert_team.thesis_v2 import ThesisContext, _extra_markers
from app.services.ttm_service import compute_company_ttm

END = date(2025, 12, 31)


class _P:
    def __init__(self, value, unit="USD", end=END):
        self.value, self.unit, self.period_end, self.provenance = Decimal(value), unit, end, "OFICIAL"


def _points(**over):
    pts = {
        "shares_outstanding": _P(100_000_000, "shares"),
        "cash_and_equivalents": _P(1_424_000_000),
        "total_debt": _P(230_000_000),
        "short_term_investments": _P(5_753_000_000),
    }
    pts.update(over)
    return pts


def _market(**kw):
    return build_market(price=Decimal("20"), price_date=date(2026, 12, 11),
                        price_currency="USD", volumes=[], points=_points(), **kw)


def test_ev_resta_inversiones_a_corto_como_el_panel_oficial():
    m = _market()
    # cap 2.000 M + deuda 230 M − caja 1.424 M − STI 5.753 M
    assert m["market_cap"] == pytest.approx(2_000_000_000)
    assert m["enterprise_value"] == pytest.approx(2_000_000_000 + 230_000_000 - 1_424_000_000 - 5_753_000_000)
    assert m["enterprise_value_sti_included"] is True
    assert m["enterprise_value_definition"] == "enterprise_value.cap+net_debt.ex_leases.v2"


def test_ev_no_resta_sti_de_otro_cierre_ni_otra_divisa():
    # Unión #8313+#8267: con STI declaradas de otro cierre/divisa el EV es
    # N/D con motivo; publicar sin restarlas inflaría el EV frente a la
    # deuda neta del panel oficial bajo la misma nota.
    m = build_market(price=Decimal("20"), price_date=date(2026, 12, 11), price_currency="USD",
                     volumes=[], points=_points(short_term_investments=_P(5_753_000_000, end=date(2025, 9, 30))))
    assert m["enterprise_value"] is None
    assert m["enterprise_value_reason"] == "cash_debt_different_dates"
    m2 = build_market(price=Decimal("20"), price_date=date(2026, 12, 11), price_currency="USD",
                      volumes=[], points=_points(short_term_investments=_P(5_753_000_000, unit="EUR")))
    assert m2["enterprise_value"] is None
    assert m2["enterprise_value_reason"] == "currency_mismatch"


def test_adr_sin_ratio_cap_y_ev_nd_con_motivo():
    m = _market(adr_ratio=None, adr_ratio_unknown=True)
    assert m["market_cap"] is None
    assert m["market_cap_reason"] == "adr_ratio_unknown"
    assert m["enterprise_value"] is None
    assert m["enterprise_value_reason"] == "adr_ratio_unknown"


def test_adr_con_ratio_cap_por_ordinaria():
    m = _market(adr_ratio=5.0)
    assert m["market_cap"] == pytest.approx(2_000_000_000 / 5)


def test_marcador_tesis_sin_deuda_neta_no_inventa_cero():
    ctx = ThesisContext(ticker="TRAP", company="Trampa", valuation={}, history=[], peers=[],
                        switches=[], implied_growth=None, passages=[],
                        debt_leases={"status": "OFICIAL", "unit": "USD",
                                     "net_debt_ex_operating_leases": None})
    m: dict[str, str] = {}
    _extra_markers(m, ctx, "USD")
    assert "deuda.neta_sin_alquileres" not in m


def test_marcador_tesis_con_deuda_neta_cero_real_si_se_pinta():
    ctx = ThesisContext(ticker="TRAP", company="Trampa", valuation={}, history=[], peers=[],
                        switches=[], implied_growth=None, passages=[],
                        debt_leases={"status": "OFICIAL", "unit": "USD",
                                     "net_debt_ex_operating_leases": 0.0})
    m: dict[str, str] = {}
    _extra_markers(m, ctx, "USD")
    assert "deuda.neta_sin_alquileres" in m


class _Fact:
    def __init__(self, metric, value, unit="USD", period="2025-12-31:FY", quarter="FY"):
        self.metric, self.value, self.unit = metric, Decimal(value), unit
        self.period, self.fiscal_quarter = period, quarter
        self.fiscal_year, self.id, self.source_type = 2025, None, "SEC"
        self.is_reported, self.is_adjusted, self.filed = True, False, date(2026, 2, 1)
        self.confidence, self.source, self.created_at = Decimal("1"), None, None


def test_deuda_neta_ttm_resta_sti_del_mismo_cierre():
    facts = [_Fact("total_debt", 230_000_000), _Fact("cash_and_equivalents", 1_424_000_000),
             _Fact("short_term_investments", 5_753_000_000)]
    res = compute_company_ttm(facts, [], date(2026, 12, 12))
    assert res["net_debt"].value == Decimal(230_000_000 - 1_424_000_000 - 5_753_000_000)
    assert "net_debt.ex_leases.v2" in (res["net_debt"].note or "")


def test_deuda_neta_ttm_no_resta_sti_de_otro_cierre():
    facts = [_Fact("total_debt", 230_000_000), _Fact("cash_and_equivalents", 1_424_000_000),
             _Fact("short_term_investments", 5_753_000_000, period="2025-09-30:Q3", quarter="Q3")]
    res = compute_company_ttm(facts, [], date(2026, 12, 12))
    assert res["net_debt"].value == Decimal(230_000_000 - 1_424_000_000)
