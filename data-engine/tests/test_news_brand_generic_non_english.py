"""Palabras genericas de nombre en otros idiomas no citan a la empresa sueltas.

Medido 7-dic-2026: la palabra-marca (primer token del nombre) de «Banco
Santander» y «Grupo Bimbo» es «banco» / «grupo», que no estan en la lista de
palabras frecuentes del ingles, asi que «Banco de España sube tipos» y «Grupo
Mexico strike» las citaban. El nombre completo, y marcas reales, siguen citando.
"""

from types import SimpleNamespace

from app.services.ticker_news_lane import company_mentioned


def _ev(ticker, name, text):
    return 0


def _co(name):
    return SimpleNamespace(ticker="ZZZZ", name=name)


def test_banco_generico_no_cita_a_santander():
    assert not company_mentioned(_co("Banco Santander SA"), "Banco de España sube tipos", _ev)


def test_grupo_generico_no_cita_a_bimbo():
    assert not company_mentioned(_co("Grupo Bimbo"), "Grupo Mexico strike hits mine", _ev)


def test_nombre_completo_sigue_citando():
    assert company_mentioned(_co("Banco Santander SA"), "Banco Santander gana 11.000M", _ev)
    assert company_mentioned(_co("Grupo Bimbo"), "Grupo Bimbo compra una panificadora", _ev)


def test_marca_distintiva_sigue_citando_sola():
    assert company_mentioned(_co("Tesla Inc"), "Tesla deliveries fall short", _ev)
    assert company_mentioned(_co("Allianz SE"), "Allianz sube dividendo", _ev)
