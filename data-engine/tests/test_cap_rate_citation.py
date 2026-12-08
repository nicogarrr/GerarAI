"""cap_rate inferido: solo con cita literal, con cifra y fecha, de un extracto citado."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.services import inferred_input_llm_service as svc

QUOTE = "weighted average cap rate of 6.5% on the properties sold during the year"
SOURCES = [
    {
        "id": "src:1",
        "url": "https://www.sec.gov/Archives/edgar/data/1/10k.htm",
        "published_at": "2026-02-12",
        "excerpts": [f"In 2025 we completed dispositions at a {QUOTE}. Other text."],
    },
    {
        "id": "src:2",
        "url": "https://example.com/b",
        "published_at": None,
        "excerpts": ["cap rate 6.5% nothing else here"],
    },
]
BASE = "Dado que el 10-K declara un cap rate de ventas del 6.5%, inferimos 0.065."


def out(**over):
    raw = {"value": 0.065, "base": BASE, "source_ids": ["src:1"], "quote": QUOTE}
    raw.update(over)
    return raw


def test_a_literal_dated_quote_with_the_figure_is_accepted_and_cited():
    value, base, urls = svc.validate_output(out(), SOURCES, "cap_rate")
    assert value == Decimal("0.065") and urls == [SOURCES[0]["url"]]
    assert BASE in base and f'"{QUOTE}"' in base
    assert "2026-02-12" in base and SOURCES[0]["url"] in base


@pytest.mark.parametrize("quote", [None, 5, "", "cap rate 6.5%"])
def test_missing_or_short_quote_is_rejected(quote):
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(quote=quote), SOURCES, "cap_rate")
    assert err.value.reason == "cap_rate_sin_cita_literal"


def test_a_quote_that_is_not_in_the_cited_source_is_rejected():
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(
            out(quote="weighted average cap rate of 6.5% on the whole portfolio"), SOURCES, "cap_rate"
        )
    assert err.value.reason == "cap_rate_cita_no_esta_en_la_fuente"


def test_a_quote_present_only_in_an_uncited_source_is_rejected():
    only_second = [{**SOURCES[0], "excerpts": ["nada relevante en este extracto sobre ese tema"]}, SOURCES[1]]
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(), only_second, "cap_rate")
    assert err.value.reason == "cap_rate_cita_no_esta_en_la_fuente"


def test_a_source_without_a_date_is_rejected():
    q = "cap rate 6.5% nothing else here"
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(source_ids=["src:2"], quote=q), SOURCES, "cap_rate")
    assert err.value.reason == "cap_rate_fuente_sin_fecha"


def test_the_quote_must_contain_the_figure_of_the_value():
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(value=0.055), SOURCES, "cap_rate")
    assert err.value.reason == "cap_rate_cita_sin_la_cifra"


def test_a_figure_inside_a_larger_number_does_not_count():
    text = "dispositions at a weighted average cap rate of 16.5% on the properties sold"
    src = [{**SOURCES[0], "excerpts": [text]}]
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(quote=text), src, "cap_rate")
    assert err.value.reason == "cap_rate_cita_sin_la_cifra"


@pytest.mark.parametrize(
    "figure", ["6.5%", "6,5 %", "6.50%", "6.5 percent", "6,50 por ciento", "6.5 per cent"]
)
def test_common_ways_of_writing_the_percentage_are_accepted(figure):
    text = f"the portfolio cap rate was {figure} at year end according to management"
    src = [{**SOURCES[0], "excerpts": [text]}]
    assert svc.validate_output(out(quote=text), src, "cap_rate")[0] == Decimal("0.065")


def test_whitespace_and_case_differences_in_the_quote_are_tolerated():
    text = "Weighted  average\n cap rate of 6.5% on properties sold in 2025"
    src = [{**SOURCES[0], "excerpts": [text]}]
    quote = "weighted average cap rate of 6.5% on properties sold in 2025"
    assert svc.validate_output(out(quote=quote), src, "cap_rate")[0] == Decimal("0.065")


def test_whole_number_percentages_match():
    text = "the portfolio was valued at a cap rate of 6% by the independent appraiser"
    src = [{**SOURCES[0], "excerpts": [text]}]
    assert svc.validate_output(out(value=0.06, quote=text), src, "cap_rate")[0] == Decimal("0.06")


def test_other_keys_do_not_need_a_quote():
    chunk = {"id": "src:1", "url": "https://x.com/a", "published_at": None, "excerpts": ["x"]}
    raw = {
        "value": 0.12,
        "source_ids": ["src:1"],
        "base": "Dado que el extracto indica FCF 12 sobre 100, inferimos 0.12.",
    }
    assert svc.validate_output(raw, [chunk], "fcf_margin")[0] == Decimal("0.12")


def test_cap_rate_prompt_demands_a_literal_quote_and_no_sector_knowledge():
    prompt = svc.system_prompt("cap_rate")
    assert "quote" in prompt and "LITERAL" in prompt
    assert "conocimiento sectorial" in prompt and "no se admite" in prompt
    assert "quote" in svc._SCHEMA["properties"]
    assert "quote" not in svc._SCHEMA["required"]


def test_the_quote_itself_is_normalized_too():
    text = "weighted average cap rate of 6.5% on properties sold in 2025"
    src = [{**SOURCES[0], "excerpts": [text]}]
    quote = "Weighted   Average cap rate\nof 6.5% on properties sold in 2025"
    assert svc.validate_output(out(quote=quote), src, "cap_rate")[0] == Decimal("0.065")


def test_non_breaking_spaces_in_the_source_are_tolerated():
    text = "weighted\u00a0average cap rate of 6.5% on properties sold in 2025"
    src = [{**SOURCES[0], "excerpts": [text]}]
    quote = "weighted average cap rate of 6.5% on properties sold in 2025"
    assert svc.validate_output(out(quote=quote), src, "cap_rate")[0] == Decimal("0.065")


def test_a_quote_found_only_in_a_source_the_model_did_not_cite_is_rejected():
    cited_unrelated = {**SOURCES[0], "excerpts": ["texto sin relacion con ninguna frase citada aqui"]}
    other = {**SOURCES[0], "id": "src:3", "url": "https://example.com/c"}
    with pytest.raises(svc.InferenceRejected) as err:
        svc.validate_output(out(source_ids=["src:1"]), [cited_unrelated, SOURCES[1], other], "cap_rate")
    assert err.value.reason == "cap_rate_cita_no_esta_en_la_fuente"


def _one(quote):
    src = [{**SOURCES[0], "excerpts": [f"antes {quote} despues"]}]
    return svc.validate_output(out(quote=quote), src, "cap_rate")


@pytest.mark.parametrize("quote", [
    "total revenue grew 6.5% during the fiscal year",
    "occupancy was 6.5% higher than the prior year",
])
def test_a_quote_without_a_cap_rate_term_is_rejected(quote):
    with pytest.raises(svc.InferenceRejected) as err:
        _one(quote)
    assert err.value.reason == "cap_rate_cita_sin_termino_cap_rate"


@pytest.mark.parametrize("quote", [
    "cap rates between 5.0% and 6.5% on the dispositions",
    "cap rate of 6.5% compared with 6.0% last year",
])
def test_a_quote_with_several_different_figures_is_rejected(quote):
    with pytest.raises(svc.InferenceRejected) as err:
        _one(quote)
    assert err.value.reason == "cap_rate_cita_con_varias_cifras"


@pytest.mark.parametrize("quote", [
    "capitalization rate of 6.5% on the sale",
    "tasa de capitalizacion del 6,5 por ciento en la venta",
    "tasa de capitalización de 6.5% en la venta",
    "weighted cap-rate 6.5 percent on the sale of assets",
    "cap rate 6.5% and again a cap rate of 6.5% overall",
])
def test_cap_rate_term_variants_and_a_repeated_same_figure_are_accepted(quote):
    value, _, _ = _one(quote)
    assert value == Decimal("0.065")


@pytest.mark.parametrize("n,ok", [(19, False), (20, True), (21, True)])
def test_min_quote_chars_boundary(n, ok):
    quote = "cap rate 6.5%" + "x" * (n - len("cap rate 6.5%"))
    assert len(quote) == n
    if ok:
        assert _one(quote)[0] == Decimal("0.065")
    else:
        with pytest.raises(svc.InferenceRejected) as err:
            _one(quote)
        assert err.value.reason == "cap_rate_sin_cita_literal"
