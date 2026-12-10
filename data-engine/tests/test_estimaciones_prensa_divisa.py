"""Estimaciones de prensa con su divisa (hallazgo del auditor, «Fórmulas: estimaciones de prensa»).

Antes: todo importe en «$» se guardaba como USD, también los «C$» de una empresa canadiense; y un
objetivo «to C$54» ni se leía. Ahora la divisa sale de la marca del texto (US$, C$, A$…); un «$» a
secas es USD solo si la empresa no usa otro dólar; si lo usa (CAD, AUD…), la cifra se aparta con el
motivo «divisa ambigua» en vez de guardarse con una divisa inventada."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from app.services import analyst_press_estimates as ape

CNQ = SimpleNamespace(ticker="CNQ", name="Canadian Natural Resources Limited")


def test_marca_de_divisa_junto_al_dolar() -> None:
    s = "RBC sees revenue of C$41.2 billion in 2027 and a price target to US$54."
    assert ape.marked_currency(s, s.index("C$") - 1) == "CAD"
    assert ape.marked_currency(s, s.index("US$")) == "USD"
    assert ape.marked_currency("a $54 price target", 0) is None


def test_dolar_a_secas_segun_la_divisa_de_la_empresa() -> None:
    assert ape.resolve_currency(None, "USD") == "USD"
    assert ape.resolve_currency(None, "EUR") == "USD"  # un «$» sobre Airbus no son euros
    assert ape.resolve_currency(None, "CAD") is None  # ambiguo: no se inventa
    assert ape.resolve_currency("CAD", "USD") == "CAD"


def test_lectura_guarda_la_marca_y_lee_objetivos_con_marca() -> None:
    text = ("Scotiabank expects Canadian Natural revenue of C$41.2 billion in 2027. "
            "Scotiabank raised its Canadian Natural price target to C$54.")
    reading = ape.read_article(ape.Article("https://x.example/c", "t", date(2026, 11, 6), text), company=CNQ)
    assert [(e.year, e.marked_currency) for e in reading.estimates] == [(2027, "CAD")]
    assert [(e.amount, e.marked_currency) for e in reading.targets] == [(54, "CAD")]


def test_objetivos_de_precio_no_mezclan_divisas_en_la_tesis() -> None:
    from app.services.expert_team.thesis_v2 import price_target_stats

    ccy, vals, apart = price_target_stats([{"target": 50, "currency": "CAD"}, {"target": 54, "currency": "CAD"},
                                           {"target": 40, "currency": "USD"}, {"target": 60, "currency": ""}])
    assert (ccy, vals) == ("CAD", [50.0, 54.0])
    assert apart == "1 en otra divisa, 1 sin divisa en la fuente"


def test_convert_targets_to_dominant_converts_with_declared_rate():
    from app.services.expert_team.thesis_v2 import convert_targets_to_dominant, price_target_stats

    targets = [{"firm": "A", "target": 50, "currency": "USD"},
               {"firm": "B", "target": 54, "currency": "USD"},
               {"firm": "C", "target": 40, "currency": "EUR"}]
    converted, n = convert_targets_to_dominant(targets, lambda src, dst: 1.1 if (src, dst) == ("EUR", "USD") else None)
    assert n == 1
    assert converted[2]["currency"] == "USD" and converted[2]["target"] == 44.0
    assert converted[2]["converted_from"] == "40 EUR"
    # El original no se toca: la ficha por firma sigue en su divisa citada.
    assert targets[2]["currency"] == "EUR" and targets[2]["target"] == 40
    ccy, vals, apart = price_target_stats(converted)
    assert ccy == "USD" and len(vals) == 3 and not apart


def test_convert_targets_to_dominant_keeps_unconvertible_apart():
    from app.services.expert_team.thesis_v2 import convert_targets_to_dominant, price_target_stats

    targets = [{"firm": "A", "target": 50, "currency": "USD"},
               {"firm": "B", "target": 54, "currency": "USD"},
               {"firm": "C", "target": 40, "currency": "JPY"}]
    converted, n = convert_targets_to_dominant(targets, lambda src, dst: None)
    assert n == 0 and converted == targets
    ccy, vals, apart = price_target_stats(converted)
    assert ccy == "USD" and len(vals) == 2 and "1 en otra divisa" in apart


def test_convert_targets_normalizes_subunits_before_rate():
    from app.services.expert_team.thesis_v2 import convert_targets_to_dominant

    targets = [{"firm": "A", "target": 50, "currency": "GBP"},
               {"firm": "B", "target": 4200, "currency": "GBX"}]
    converted, n = convert_targets_to_dominant(targets, lambda src, dst: None)
    assert n == 1 and converted[1]["target"] == 42.0 and converted[1]["currency"] == "GBP"


def test_convert_targets_aplica_el_divisor_de_destino_gbx():
    from app.services.expert_team.thesis_v2 import convert_targets_to_dominant, price_target_stats

    targets = [{"firm": "A", "target": 4000, "currency": "GBX"},
               {"firm": "B", "target": 4200, "currency": "GBX"},
               {"firm": "C", "target": 44, "currency": "GBP"}]
    converted, n = convert_targets_to_dominant(targets, lambda src, dst: None)
    assert n == 1
    assert targets[2]["target"] == 44 and targets[2]["currency"] == "GBP"
    ccy, vals, _ = price_target_stats(converted)
    assert ccy == "GBX" and sorted(vals) == [4000, 4200, 4400]
