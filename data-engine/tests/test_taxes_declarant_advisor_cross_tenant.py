"""Bateria: declarante fiscal (PII) y advisor-pack entre tenants a nivel de ruta.

Huecos respecto a test_tax_report_cross_tenant.py [leido]: aquel cubre
report/preview/holdings/export/modelo720/regenerate, pero NO
/api/taxes/declarant (GET/PUT: NIF, nombre, telefono del declarante, que
viven en la metadata de la fila Tenant) ni /report/{year}/advisor-pack.

Sondas:
1. Declarante: A guarda NIF y nombre marcador; B no los ve en su GET (vacio,
   sin marcador); B escribe sus propios datos y el GET de A sigue intacto.
2. Advisor-pack: A siembra compra+venta y regenera; su pack contiene el
   marcador; el pack de B no menciona nada de A.

Mutante nombrado muerto (aplicado y verificado en rojo): la lectura del
informe persistido en TaxReportService.get_report no lleva filtro explicito
de tenant (depende del criterio ORM); con include_all_tenants=True, el pack
de B se construye sobre el informe de A y la sonda 2 cae.
"""

from __future__ import annotations

from uuid import uuid4

from tests.test_cross_tenant_probes import api  # noqa: F401  (fixture)

YEAR = 2024
MARKER_QTY = 37


def _seed_sale_a(api):  # noqa: F811
    for body in (
        {
            "ticker": "MSFT",
            "action": "buy",
            "quantity": MARKER_QTY,
            "price": 100,
            "trade_date": f"{YEAR}-02-01",
            "currency": "USD",
        },
        {
            "ticker": "MSFT",
            "action": "sell",
            "quantity": MARKER_QTY,
            "price": 333,
            "trade_date": f"{YEAR}-06-03",
            "currency": "USD",
        },
    ):
        r = api("a", "POST", "/api/portfolio/transactions", body)
        assert r.status_code in (200, 201), r.text


# 1. Declarante: PII del tenant en metadata de Tenant. B no ve la de A y su
# escritura no toca la de A.
def test_declarant_cross_tenant(api):  # noqa: F811
    suffix = uuid4().hex[:8].upper()
    nif_a = f"NIFA{suffix}"
    nombre_a = f"Privado DeclaranteA {suffix}"

    put_a = api("a", "PUT", "/api/taxes/declarant", {"nif": nif_a, "apellidos_nombre": nombre_a})
    assert put_a.status_code == 200, put_a.text

    own = api("a", "GET", "/api/taxes/declarant")
    assert own.status_code == 200, own.text
    assert own.json()["nif"] == nif_a

    read_b = api("b", "GET", "/api/taxes/declarant")
    assert read_b.status_code == 200, read_b.text
    assert nif_a not in read_b.text
    assert nombre_a not in read_b.text
    assert read_b.json()["nif"] == ""

    put_b = api("b", "PUT", "/api/taxes/declarant", {"nif": f"NIFB{suffix}"})
    assert put_b.status_code == 200, put_b.text

    again_a = api("a", "GET", "/api/taxes/declarant")
    assert again_a.json()["nif"] == nif_a
    assert again_a.json()["apellidos_nombre"] == nombre_a


# 2. Advisor-pack: B no recibe nada del informe de A.
def test_advisor_pack_cross_tenant(api):  # noqa: F811
    _seed_sale_a(api)
    regen = api("a", "POST", f"/api/taxes/report/{YEAR}/regenerate")
    assert regen.status_code == 200, regen.text

    own = api("a", "GET", f"/api/taxes/report/{YEAR}/advisor-pack")
    assert own.status_code == 200, own.text
    assert "MSFT" in own.text, "control: el pack de A menciona su venta"

    pack_b = api("b", "GET", f"/api/taxes/report/{YEAR}/advisor-pack")
    assert pack_b.status_code == 200, pack_b.text
    assert "MSFT" not in pack_b.text
    assert "12321" not in pack_b.text  # 37 * 333
