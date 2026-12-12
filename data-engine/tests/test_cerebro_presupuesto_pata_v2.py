"""A22: la traduccion ES->EN vive dentro del presupuesto de la pata v2.

Antes corria antes del deadline con timeout propio (12 s + 1): una
pregunta en espanol podia gastar 13 s de traduccion + 20 s de deadline
de los 45 s del chat. Ahora el presupuesto es uno solo.
"""

from app.services.unified_retrieval import (
    TRANSLATION_BUDGET_FRACTION,
    _deadline_remaining_s,
    _translation_cap_s,
)


def test_traduccion_como_mucho_el_30_por_ciento_del_presupuesto():
    assert _translation_cap_s(20.0, 12.0) == 20.0 * TRANSLATION_BUDGET_FRACTION
    assert _translation_cap_s(20.0, 12.0) < 20.0


def test_configuracion_menor_se_respeta():
    assert _translation_cap_s(20.0, 2.0) == 2.0


def test_tope_nunca_cero():
    assert _translation_cap_s(0.0, 0.0) > 0


def test_restante_descuenta_lo_ya_gastado():
    assert _deadline_remaining_s(20.0, started_monotonic=100.0, now=106.0) == 14.0
    assert _deadline_remaining_s(20.0, started_monotonic=100.0, now=130.0) == 0.0
