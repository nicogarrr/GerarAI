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


import pytest  # noqa: E402

from app.services.ticker_news_lane import _GENERIC_NON_ENGLISH_NAME_WORDS  # noqa: E402

_PALABRAS = [
    "banco", "banca", "banque", "grupo", "groupe", "gruppo", "gruppe",
    "sociedad", "sociedade", "societe", "compania", "empresa", "caixa", "cajas",
]


@pytest.mark.parametrize("palabra", _PALABRAS)
def test_cada_palabra_generica_no_cita_suelta(palabra):
    # Nombre «<palabra> Xyz» y titular con la palabra suelta: no cita.
    assert not company_mentioned(_co(f"{palabra.capitalize()} Xyz"), f"{palabra.capitalize()} anuncia dividendo", _ev)
    # El nombre completo (2+ palabras) sigue citando.
    assert company_mentioned(_co(f"{palabra.capitalize()} Xyz"), f"{palabra.capitalize()} Xyz anuncia dividendo", _ev)


_COMPARTIDAS = [  # token compartido por 2+ emisores (catálogo prod 7-dic-2026)
    "inmobiliaria", "fidelity", "paramount", "patterson", "mueller", "lineage",
]


@pytest.mark.parametrize("palabra", _COMPARTIDAS)
def test_token_compartido_por_emisores_no_cita_suelto(palabra):
    nombre, suelto = f"{palabra.capitalize()} Xyz", f"{palabra.capitalize()} anuncia dividendo"
    assert not company_mentioned(_co(nombre), suelto, _ev)
    assert company_mentioned(_co(nombre), f"{nombre} anuncia dividendo", _ev)


def test_lista_exacta_de_palabras_genericas():
    assert frozenset(_PALABRAS + _COMPARTIDAS) == _GENERIC_NON_ENGLISH_NAME_WORDS


def test_perdida_aceptada_parcial_de_dos_palabras_no_cita():
    # Decisión de main (7-dic): con el primer token bloqueado solo cita el
    # nombre COMPLETO exacto; un parcial de 2 palabras NO cita. Hueco futuro:
    # bloquear solo si lo que sigue no extiende el nombre.
    assert not company_mentioned(_co("Paramount Group Inc"), "Paramount Group renews lease", _ev)
    assert not company_mentioned(_co("Lineage Cell Therapeutics"), "Lineage Cell reports", _ev)
    assert not company_mentioned(_co("Mueller Water Products"), "Mueller Water wins", _ev)
    assert not company_mentioned(_co("Fidelity National Financial"), "Fidelity National Information beats", _ev)
    assert company_mentioned(_co("Mueller Water Products"), "Mueller Water Products wins", _ev)
    # «Group» es ruido del nombre: «Paramount Group Inc» no tiene frase de 2+
    # palabras distintivas, así que solo cita por alias o ticker.
    assert not company_mentioned(_co("Paramount Group Inc"), "Paramount Group Inc renews lease", _ev)


def test_falso_negativo_aceptado_caixa_seguridade():
    # FN real medido por el auditor: antes «Caixa anuncia dividendo» citaba a
    # «Caixa Seguridade»; ahora solo cita por frase completa, alias o ticker.
    assert not company_mentioned(_co("Caixa Seguridade"), "Caixa anuncia dividendo", _ev)
    assert company_mentioned(_co("Caixa Seguridade"), "Caixa Seguridade anuncia dividendo", _ev)


def test_mismo_emisor_con_varias_clases_no_se_toca():
    # FedEx (FDX/FDXF), Honeywell: mismo emisor, la marca sigue citando.
    assert company_mentioned(_co("FedEx Corporation"), "FedEx raises rates", _ev)
    assert company_mentioned(_co("Honeywell International"), "Honeywell spins off unit", _ev)
