"""Propiedad (#6938): missing_rows_report nunca mezcla tenants.

Para mezclas arbitrarias de versiones de dos tenants (con/sin valor
razonable, con/sin fila propia, con/sin precios, y filas-trampa del OTRO
tenant sobre versiones ajenas), el informe de la sesion:

1. Aislamiento: versiones/con_fila/sin_fila y los ids son EXACTAMENTE los
   del tenant de la sesion; una fila del otro tenant sobre mi version no
   cuenta como propia, y ningun id ajeno aparece en ids_elegibles_sin_fila.
2. Aritmetica: versiones == con_fila + sin_fila y sum(por_motivo) == sin_fila.
3. Los ids elegibles son elegibles de verdad (valor razonable, empresa con
   precios, sin fila propia), ordenados y truncados a 50.

Mutante que la rompe: quitar tenant_filters de la consulta de versiones o de
la de filas: el aislamiento cae en cuanto el otro tenant tiene datos.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from app.models import MarketPrice, ThesisVersion
from app.models.thesis_realized_return import ThesisRealizedReturn
from app.services.thesis_track_record_service import missing_rows_report
from tests.test_backfill_thesis_realized_returns import ISSUE, _company, _db
from tests.test_missing_rows_report_pins import _without_listener


def _one_price(db, company):
    # Al informe le basta UN precio para distinguir elegible_pendiente de
    # empresa_sin_precios; 400 por empresa hacian el ejemplo demasiado caro.
    db.add(MarketPrice(company_id=company.id, date=ISSUE, close=Decimal("100"), source="t"))
    db.flush()


CREATED = datetime(ISSUE.year, ISSUE.month, ISSUE.day, 15, tzinfo=UTC)

version_spec = st.fixed_dictionaries(
    {
        "fair_value": st.booleans(),  # base_value presente o None
        "own_row": st.booleans(),  # fila realized del PROPIO tenant
        "other_row": st.booleans(),  # fila realized del OTRO tenant (trampa)
        "with_prices": st.booleans(),  # empresa con o sin precios
    }
)


def _version(db, company, *, tenant, n, fair_value):
    v = ThesisVersion(
        company_id=company.id,
        version=n,
        status="published",
        thesis_markdown="t",
        executive_summary="s",
        base_value=Decimal("120") if fair_value else None,
        current_price=Decimal("100"),
        created_at=CREATED,
        tenant_id=tenant,
    )
    db.add(v)
    db.flush()
    return v


def _row(db, v, *, tenant):
    db.add(
        ThesisRealizedReturn(
            company_id=v.company_id,
            ticker="OKK",
            thesis_version_id=v.id,
            thesis_version=v.version,
            thesis_published_at=CREATED,
            tenant_id=tenant,
        )
    )
    db.flush()


@given(
    mine=st.lists(version_spec, min_size=0, max_size=4),
    theirs=st.lists(version_spec, min_size=0, max_size=4),
    session_tenant=st.sampled_from([1, 2]),
)
def test_report_never_mixes_tenants(mine, theirs, session_tenant):
    db = _db()
    with_prices = _company(db, "OKK")
    _one_price(db, with_prices)
    no_prices = _company(db, "NOP")

    def _seed(specs, tenant):
        versions = []
        for n, spec in enumerate(specs, start=1):
            company = with_prices if spec["with_prices"] else no_prices
            v = _version(db, company, tenant=tenant, n=n, fair_value=spec["fair_value"])
            if spec["own_row"]:
                _row(db, v, tenant=tenant)
            if spec["other_row"]:
                _row(db, v, tenant=3 - tenant)
            versions.append((v, spec))
        return versions

    # Siembra sin contexto de sesion (como los pines #6938): las filas llevan
    # su tenant_id explicito; la guarda cross-tenant solo muerde con contexto.
    versions = {1: _seed(mine, 1), 2: _seed(theirs, 2)}
    db.commit()
    db.info["tenant_id"] = session_tenant

    # El informe debe aislar con el listener global Y sin el (predicados
    # explicitos propios, el pin de #6938): ambos resultados, mismas reglas.
    rep = missing_rows_report(db)
    with _without_listener():
        rep_sin_listener = missing_rows_report(db)
    assert rep == rep_sin_listener, "el aislamiento depende solo del listener"

    own = versions[session_tenant]
    other_ids = {v.id for v, _s in versions[3 - session_tenant]}
    # Elegible para la lista = con valor razonable y sin fila propia; la
    # empresa sin precios TAMBIEN se lista (motivo empresa_sin_precios):
    # es decision de la implementacion, no se redefine aqui.
    expected_eligible = [v for v, s in own if s["fair_value"] and not s["own_row"]]

    # Motivos EXACTOS por nombre (auditor 6): sin valor razonable ->
    # sin_valor_razonable; elegible con precios -> elegible_pendiente;
    # elegible sin precios -> empresa_sin_precios. Un renombre o intercambio
    # de motivos rompe este assert.
    expected_reasons: dict[str, int] = {}
    for _v, s in own:
        if s["own_row"]:
            continue
        if not s["fair_value"]:
            reason = "sin_valor_razonable"
        else:
            reason = "elegible_pendiente" if s["with_prices"] else "empresa_sin_precios"
        expected_reasons[reason] = expected_reasons.get(reason, 0) + 1

    assert rep["versiones"] == len(own)
    assert rep["versiones"] == rep["con_fila"] + rep["sin_fila"]
    assert sum(rep["por_motivo"].values()) == rep["sin_fila"]
    assert rep["por_motivo"] == dict(sorted(expected_reasons.items())), "nombres o conteo de motivos"
    assert rep["con_fila"] == sum(1 for _v2, s in own if s["own_row"])

    ids = rep["ids_elegibles_sin_fila"]
    assert ids == sorted(ids)
    assert len(ids) <= 50
    assert set(ids) == {v.id for v in expected_eligible[:50]}
    assert not (set(ids) & other_ids), "id del otro tenant en el informe"


def test_eligible_ids_truncate_at_50():
    # Mas de 50 versiones elegibles (auditor 6): la lista se trunca en [:50]
    # con los ids MENORES (la consulta ordena por id) y el conteo de motivos
    # sigue contando las 60.
    db = _db()
    company = _company(db, "OKK")
    _one_price(db, company)
    seeded = [_version(db, company, tenant=1, n=n, fair_value=True) for n in range(1, 61)]
    db.commit()
    db.info["tenant_id"] = 1

    rep = missing_rows_report(db)

    expected_ids = sorted(v.id for v in seeded)
    assert rep["versiones"] == 60
    assert rep["con_fila"] == 0
    assert rep["sin_fila"] == 60
    assert rep["por_motivo"] == {"elegible_pendiente": 60}
    assert rep["ids_elegibles_sin_fila"] == expected_ids[:50]
    assert len(rep["ids_elegibles_sin_fila"]) == 50
