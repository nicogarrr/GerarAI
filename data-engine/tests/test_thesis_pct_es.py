"""_pct_es: ausente = N/D (regla "ausente = N/D, nunca None")."""

from app.services import thesis_service as ts


def test_pct_es_none_es_nd():
    assert ts._pct_es(None) == "N/D"


def test_pct_es_numericos():
    assert ts._pct_es(0.1) == "10 %"
    assert ts._pct_es(0) == "0 %"
    assert ts._pct_es(0.2537) == "25,4 %"


def test_pct_es_texto_no_numerico_pasa_intacto():
    assert ts._pct_es("N/D") == "N/D"
    assert ts._pct_es("texto libre") == "texto libre"
