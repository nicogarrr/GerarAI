"""Una filial que es agencia de distribución de prensa no vincula noticias.

Caso real medido en prod (3-dic-2026): Business Wire es filial de Berkshire
Hathaway (wikidata Q636192), y el pie «Business Wire» de cada nota que
distribuye vinculaba la noticia a BRK.B por la vía «filial:...» — 1.005 de
1.283 filas Business Wire del tenant 5 (78%) eran de empresas ajenas
(GumGum, Airalo, Kinsta...). La guarda vive en _add_data_aliases.
"""

from app.models.entities import Company
from app.services.company_alias_sources import AliasRecord, AliasTerm
from app.services.company_aliases import _Matcher


def _company() -> Company:
    return Company(
        ticker="BRK.B", name="Berkshire Hathaway Inc.", exchange="NYSE",
        currency="USD", company_type="holding", valuation_model="unassigned",
    )


def _matcher(aliases: list[AliasTerm]) -> _Matcher:
    company = _company()
    records = {"BRK.B": AliasRecord(ticker="BRK.B", aliases=aliases)}
    return _Matcher([company], {"empresas": {}}, relations=False, data_records=records)


def test_filial_agencia_no_vincula():
    matcher = _matcher([
        AliasTerm(termino="Business Wire", tipo="filial", fuente="wikidata", qid="Q636192"),
    ])
    text = "GumGum Launches Agency Partnerships Team to Accelerate Mindset Adoption and Integrations. (Business Wire)"
    assert matcher.matches(text) == []


def test_otras_agencias_tampoco_vinculan():
    matcher = _matcher([
        AliasTerm(termino="PR Newswire", tipo="filial", fuente="wikidata", qid="Q1"),
        AliasTerm(termino="GlobeNewswire", tipo="filial", fuente="wikidata", qid="Q2"),
    ])
    text = "VTEX Reports Third Quarter 2026 Financial Results. Distributed by PR Newswire and GlobeNewswire."
    assert matcher.matches(text) == []


def test_filial_normal_sigue_vinculando():
    matcher = _matcher([
        AliasTerm(termino="Business Wire", tipo="filial", fuente="wikidata", qid="Q636192"),
        AliasTerm(termino="GEICO", tipo="filial", fuente="wikidata", qid="Q3"),
    ])
    links = matcher.matches("GEICO sube tarifas un 5% en Texas")
    assert [link.ticker for link in links] == ["BRK.B"]
    assert links[0].via.startswith("filial:GEICO")


def test_marca_con_nombre_de_agencia_si_vincula():
    # La guarda es solo para la vía «filial»: una marca que casualmente se
    # llame como una agencia mantiene el comportamiento anterior.
    matcher = _matcher([
        AliasTerm(termino="Business Wire", tipo="marca", fuente="wikidata", qid="Q636192"),
    ])
    links = matcher.matches("Business Wire lanza un portal nuevo")
    assert [link.ticker for link in links] == ["BRK.B"]


def test_agencia_normaliza_variantes_de_escritura():
    matcher = _matcher([
        AliasTerm(termino="business wire", tipo="filial", fuente="wikidata", qid="Q636192"),
    ])
    assert matcher.matches("Nota distribuida por business wire") == []
