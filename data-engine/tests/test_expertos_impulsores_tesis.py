"""A22: el panel de expertos ve los impulsores del pipeline de la tesis.

A21: los dos grupos no se nutrían entre sí. La herramienta nueva expone
solo impulsores vigentes del tenant, con cita y fecha; los sustituidos y
los de otro tenant no entran, y sin cita se marca has_quote=false.
SQLite en memoria, sin red ni LLM.
"""

from __future__ import annotations

from datetime import UTC, date, datetime

from app.models.entities import Company
from app.models.value_driver import ValueDriver
from app.services.expert_team import RunContext, build_tools
from tests.test_expert_team_experts import TODAY, db  # noqa: F401 — fixture compartida


def _driver(company_id, tenant_id, key, **kw):
    base = dict(
        tenant_id=tenant_id, company_id=company_id, driver_key=key,
        category="linea_negocio", name=f"Impulsor {key}", status="firmado",
        source_type="filing", evidence="oficial", treatment="en_modelo",
        as_of=date(2026, 10, 1),
    )
    base.update(kw)
    return ValueDriver(**base)


def test_solo_vigentes_del_tenant_con_cita(db):  # noqa: F811
    msft = db.query(Company).filter(Company.ticker == "MSFT").one()
    db.add_all([
        _driver(msft.id, 1, "nube", source_quote="Azure creció un 30 %",
                source_url="https://example.com/10k", headline=True),
        _driver(msft.id, 1, "viejo", superseded_at=datetime(2026, 9, 1, tzinfo=UTC)),
        _driver(msft.id, 2, "ajeno", source_quote="secreto de otro tenant"),
        _driver(msft.id, 1, "sin-cita"),
    ])
    db.commit()
    out = build_tools(db, today=TODAY)["thesis_value_drivers"].fn(
        RunContext(tenant_id=1, ticker="MSFT"))
    names = [o.data["name"] for o in out]
    assert names[0] == "Impulsor nube"  # headline primero
    assert "Impulsor viejo" not in names
    assert "Impulsor ajeno" not in names
    nube = out[0]
    assert nube.data["has_quote"] is True
    assert nube.source["url"] == "https://example.com/10k"
    assert nube.source["date"] == "2026-10-01"
    sin_cita = [o for o in out if o.data["name"] == "Impulsor sin-cita"][0]
    assert sin_cita.data["has_quote"] is False
    assert sin_cita.data["quote"] is None
