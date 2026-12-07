"""proxy_pay_facts: hechos ecd del DEF 14A. Fixtures reales recortadas (AAPL, V, CAT)."""

from datetime import date
from pathlib import Path

from app.services.proxy_pay_facts import TAG_NEO, TAG_PEO, parse_proxy_pay

FIX = Path(__file__).parent / "fixtures" / "proxy_pay"


def _real(name: str):
    return parse_proxy_pay((FIX / f"{name}.htm").read_text(), source_url=f"u/{name}")


def _doc(facts: str, ctx: str = "", units: str = "") -> str:
    base_ctx = (
        '<xbrli:context id="a"><xbrli:entity/><xbrli:period><xbrli:startDate>2024-10-01'
        "</xbrli:startDate><xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    base_unit = '<xbrli:unit id="u"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
    return f"<html>{base_ctx}{ctx}{base_unit}{units}{facts}</html>"


def _f(value="1,000", name=TAG_PEO, ctx="a", unit="u", extra=""):
    return (
        f'<ix:nonFraction name="{name}" contextRef="{ctx}" unitRef="{unit}" {extra}>{value}</ix:nonFraction>'
    )


def test_aapl_real_cinco_anios_periodo_del_contexto():
    r = _real("AAPL")
    ceo = [f for f in r.facts if f.metric == "ceo_total"]
    assert len(ceo) == 5 and r.gap is None
    last = max(ceo, key=lambda f: f.period_end)
    assert (last.period_start, last.period_end) == (date(2024, 9, 29), date(2025, 9, 27))
    assert last.value == 74294811.0 and last.currency == "USD" and last.person_member is None
    assert r.source_url == "u/AAPL"


def test_v_real_dos_ceo_conservan_su_miembro_y_las_rayas_se_descartan():
    r = _real("V")
    members = {f.person_member for f in r.facts if f.metric == "ceo_total"}
    assert members == {"v:KellyMember", "v:MclnerneyMember"}
    assert r.discarded.get("valor_no_numerico") == 4  # "—" no es un cero medido


def test_cat_real_periodo_no_anual_descartado():
    r = _real("CAT")
    assert r.discarded.get("periodo_no_anual") == 3
    assert all(330 <= (f.period_end - f.period_start).days <= 400 for f in r.facts)


def test_sin_etiquetas_ecd_es_hueco_declarado():
    r = _real("INTC")
    assert r.facts == [] and r.gap == "sin_etiquetas_ecd"


def test_periodo_sale_del_contexto_no_del_id():
    # id engañoso: dice 2019 pero el periodo real es 2024-10-01..2025-09-30
    doc = _doc(
        _f(ctx="From2018-01-01to2019-01-01"),
        ctx=_doc("").split("</xbrli:context>")[0].replace('id="a"', 'id="From2018-01-01to2019-01-01"')
        + "</xbrli:context>",
    )
    r = parse_proxy_pay(doc)
    assert r.facts[0].period_end == date(2025, 9, 30)


def test_contexto_inexistente_se_descarta():
    r = parse_proxy_pay(_doc(_f(ctx="zzz")))
    assert r.facts == [] and r.discarded == {"sin_contexto_o_periodo": 1} and r.gap == "sin_hechos_validos"


def test_periodo_no_anual_limite():
    short = (
        '<xbrli:context id="s"><xbrli:period><xbrli:startDate>2025-01-01</xbrli:startDate>'
        "<xbrli:endDate>2025-11-25</xbrli:endDate></xbrli:period></xbrli:context>"  # 328 dias
    )
    edge = short.replace('id="s"', 'id="e"').replace("2025-11-25", "2025-11-27")  # 330 dias
    r = parse_proxy_pay(_doc(_f(ctx="s") + _f(ctx="e", value="2,000"), ctx=short + edge))
    assert [f.value for f in r.facts] == [2000.0] and r.discarded == {"periodo_no_anual": 1}


def test_periodo_demasiado_largo_se_descarta():
    long_ = (
        '<xbrli:context id="l"><xbrli:period><xbrli:startDate>2024-01-01</xbrli:startDate>'
        "<xbrli:endDate>2025-02-05</xbrli:endDate></xbrli:period></xbrli:context>"  # 401 dias
    )
    ok = long_.replace('id="l"', 'id="k"').replace("2025-02-05", "2025-02-04")  # 400 dias
    r = parse_proxy_pay(_doc(_f(ctx="l") + _f(ctx="k", value="3"), ctx=long_ + ok))
    assert [f.value for f in r.facts] == [3.0] and r.discarded == {"periodo_no_anual": 1}


def test_dimension_desconocida_y_tipada_se_descartan():
    other = (
        '<xbrli:context id="d"><xbrli:entity><xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementScenarioAxis">x:M</xbrldi:explicitMember>'
        "</xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2024-10-01</xbrli:startDate>"
        "<xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    typed = other.replace('id="d"', 'id="t"').replace(
        '<xbrldi:explicitMember dimension="us-gaap:StatementScenarioAxis">x:M</xbrldi:explicitMember>',
        '<xbrldi:typedMember dimension="x:Ax"><x:v>1</x:v></xbrldi:typedMember>',
    )
    r = parse_proxy_pay(_doc(_f(ctx="d") + _f(ctx="t"), ctx=other + typed))
    assert r.facts == [] and r.discarded == {"dimension_desconocida": 2}


def test_individual_axis_mas_otra_dimension_se_descarta():
    both = (
        '<xbrli:context id="b"><xbrli:entity><xbrli:segment>'
        '<xbrldi:explicitMember dimension="ecd:IndividualAxis">x:P</xbrldi:explicitMember>'
        '<xbrldi:explicitMember dimension="x:OtherAxis">x:Q</xbrldi:explicitMember>'
        "</xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2024-10-01</xbrli:startDate>"
        "<xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    r = parse_proxy_pay(_doc(_f(ctx="b"), ctx=both))
    assert r.facts == [] and r.discarded == {"dimension_desconocida": 1}


def test_moneda_explicita_y_unidad_no_iso_se_descarta():
    eur = '<xbrli:unit id="e"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>'
    shares = '<xbrli:unit id="s"><xbrli:measure>xbrli:shares</xbrli:measure></xbrli:unit>'
    r = parse_proxy_pay(
        _doc(_f(unit="e") + _f(unit="s", value="5") + _f(unit="nope", value="6"), units=eur + shares)
    )
    assert [(f.value, f.currency) for f in r.facts] == [(1000.0, "EUR")]
    assert r.discarded == {"sin_unidad_iso4217": 2}


def test_escala_y_signo():
    r = parse_proxy_pay(_doc(_f("2.5", extra='scale="6"') + _f("4", name=TAG_NEO, extra='sign="-"')))
    vals = {f.metric: f.value for f in r.facts}
    assert vals == {"ceo_total": 2_500_000.0, "neo_avg_total": -4.0}


def test_escala_invalida_se_descarta():
    r = parse_proxy_pay(_doc(_f("2", extra='scale="x"')))
    assert r.facts == [] and r.discarded == {"valor_no_numerico": 1}


def test_valor_no_numerico_y_nil():
    r = parse_proxy_pay(_doc(_f("&#8212;") + _f("n/a", name=TAG_NEO) + _f("", extra='xsi:nil="true"')))
    assert r.facts == [] and r.discarded == {"valor_no_numerico": 2, "nil": 1}


def test_repetido_igual_se_unifica_y_distinto_se_descarta():
    r = parse_proxy_pay(_doc(_f("1,000") + _f("1,000") + _f("7", name=TAG_NEO) + _f("8", name=TAG_NEO)))
    assert [(f.metric, f.value) for f in r.facts] == [("ceo_total", 1000.0)]
    assert r.discarded == {"valor_contradictorio": 1}


def test_hecho_sin_persona_igual_al_de_persona_se_fusiona_si_difiere_se_conserva():
    pers = (
        '<xbrli:context id="p"><xbrli:entity><xbrli:segment>'
        '<xbrldi:explicitMember dimension="ecd:IndividualAxis">x:P</xbrldi:explicitMember>'
        "</xbrli:segment></xbrli:entity><xbrli:period><xbrli:startDate>2024-10-01</xbrli:startDate>"
        "<xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    same = parse_proxy_pay(_doc(_f("5") + _f("5", ctx="p"), ctx=pers))
    assert [(f.value, f.person_member) for f in same.facts] == [(5.0, "x:P")]
    diff = parse_proxy_pay(_doc(_f("5") + _f("6", ctx="p"), ctx=pers))
    assert sorted((f.value, f.person_member) for f in diff.facts) == [(5.0, None), (6.0, "x:P")]


def test_otras_etiquetas_se_ignoran_y_nombres_literales_sin_duplicar():
    doc = _doc(
        _f("9", name="ecd:PeoActuallyPaidCompAmt")
        + _f("1")
        + '<ix:nonNumeric name="ecd:PeoName" contextRef="a">Jane  <b>Doe</b></ix:nonNumeric>'
        + '<ix:nonNumeric name="ecd:PeoName" contextRef="a">Jane Doe</ix:nonNumeric>'
        + '<ix:nonNumeric name="ecd:Other" contextRef="a">zzz</ix:nonNumeric>'
    )
    r = parse_proxy_pay(doc)
    assert [f.value for f in r.facts] == [1.0] and r.peo_names == ["Jane Doe"]


def test_orden_de_hechos_por_metrico_y_fin_de_periodo():
    c2 = (
        '<xbrli:context id="o"><xbrli:period><xbrli:startDate>2023-10-01</xbrli:startDate>'
        "<xbrli:endDate>2024-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    r = parse_proxy_pay(_doc(_f("2") + _f("1", ctx="o"), ctx=c2))
    assert [f.period_end for f in r.facts] == [date(2024, 9, 30), date(2025, 9, 30)]


def test_contexto_instantaneo_o_fecha_invalida_se_descarta():
    inst = '<xbrli:context id="i"><xbrli:period><xbrli:instant>2025-09-30</xbrli:instant></xbrli:period></xbrli:context>'
    bad = (
        '<xbrli:context id="x"><xbrli:period><xbrli:startDate>2024-13-45</xbrli:startDate>'
        "<xbrli:endDate>2025-09-30</xbrli:endDate></xbrli:period></xbrli:context>"
    )
    r = parse_proxy_pay(_doc(_f(ctx="i") + _f(ctx="x"), ctx=inst + bad))
    assert r.facts == [] and r.discarded == {"sin_contexto_o_periodo": 2}
