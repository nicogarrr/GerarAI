"""Contexto permanente del Cerebro: empresa, cartera, vista y decisión.

Antes cada pieza vivía en su ruta: la vista solo respondía a «¿qué veo
aquí?», la cartera solo entraba si se detectaba intención personal y el
diario solo si se preguntaba por él. Una pregunta normal sobre una empresa
llegaba al modelo sin saber si la llevas en cartera, en qué pestaña estás ni
qué decidiste la última vez sobre ella.

Este módulo monta, en cada turno y sin LLM, una foto compacta y acotada:

* ``vista``: página y pestaña que el usuario está viendo (texto del cliente,
  nunca autorización: la empresa se resuelve en servidor).
* ``empresa``: la de la página o la nombrada, ya resuelta.
* ``cartera``: tu posición en esa empresa y su peso (misma fuente que
  Cartera: ``positions`` + ``position_base_value``), o el tamaño de la
  cartera si no hay empresa. Sin posición se dice «sin posición», nunca 0.
* ``decision``: tu última decisión abierta sobre esa empresa (o la última
  abierta en general) con hipótesis, riesgos, invalidaciones y resultado.

Sin tenant no hay cartera ni decisión (nunca datos de otro): quedan vista y
empresa. Sin dato no hay cifra inventada.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from typing import Any
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id
from app.models import Company, DecisionJournalEntry, Position
from app.services.decision_memory import decision_memory
from app.services.position_value import gross_weight_pct, position_base_value

_MAX_LINE = 240


def _short(text: Any, limit: int = _MAX_LINE) -> str:
    return " ".join(str(text or "").split())[:limit]


def _view_dict(view: Any) -> dict[str, Any] | None:
    if view is None:
        return None
    if isinstance(view, dict):
        kind, tab, years = view.get("kind"), view.get("tab"), view.get("years")
    else:
        kind, tab, years = getattr(view, "kind", None), getattr(view, "tab", None), getattr(view, "years", None)
    if kind not in ("company", "portfolio") or not tab:
        return None
    out: dict[str, Any] = {"kind": kind, "tab": str(tab)}
    if years is not None:
        out["years"] = years
    return out


def turn_position_reader(db: Session) -> Callable[[], list[Position]]:
    """One ordered read of nonzero positions, lazy and private to this turn."""
    tenant = session_tenant_id(db)

    @cache
    def read() -> list[Position]:
        if tenant is None:
            return []
        return list(db.scalars(
            select(Position)
            .where(Position.tenant_id == tenant, Position.quantity != 0)
            .order_by(Position.id)
        ).all())

    return read


def _portfolio(
    db: Session,
    tenant: int | None,
    company: Company | None,
    read_positions: Callable[[], list[Position]] | None,
) -> dict[str, Any]:
    if tenant is None:
        return {"status": "sin_tenant"}
    rows = (read_positions or turn_position_reader(db))()
    if company is None:
        return {"status": "ok", "positions": len(rows)}
    mine = [pos for pos in rows if pos.company_id == company.id]
    if not mine:
        return {"status": "sin_posicion", "ticker": company.ticker, "positions": len(rows)}
    # Peso solo si todas las posiciones comparten divisa base valorable:
    # mezclar bases daría un porcentaje falso.
    bases = {(pos.base_currency or "EUR") for pos in rows}
    weight_pct: float | None = None
    value_base: float | None = None
    base_currency: str | None = None
    if len(bases) == 1:
        base_currency = next(iter(bases))
        values = [position_base_value(pos, base_currency) for pos in rows]
        mine_values = [position_base_value(pos, base_currency) for pos in mine]
        if all(v is not None for v in values) and all(v is not None for v in mine_values):
            value_base = float(sum(mine_values))  # type: ignore[arg-type]
            # Base bruta canonica de Cartera (suma de magnitudes), no el
            # total firmado: con un corto el Cerebro decia 150 % donde
            # Cartera/ficha pintan 75 % (largo 150 + corto -50).
            weight_pct = gross_weight_pct(value_base, values)
    return {
        "status": "con_posicion",
        "ticker": company.ticker,
        "quantity": float(sum(pos.quantity for pos in mine)),
        "value_base": value_base,
        "base_currency": base_currency if value_base is not None else None,
        "weight_pct": weight_pct,
        "positions": len(rows),
    }


def _decision(db: Session, tenant: int | None, company: Company | None) -> dict[str, Any] | None:
    if tenant is None:
        return None
    query = (
        select(DecisionJournalEntry, Company)
        .join(Company, Company.id == DecisionJournalEntry.company_id)
        .where(DecisionJournalEntry.tenant_id == tenant)
    )
    if company is not None:
        query = query.where(DecisionJournalEntry.company_id == company.id)
    newest = (DecisionJournalEntry.decision_date.desc(), DecisionJournalEntry.id.desc())
    # La abierta manda: es la que la evidencia nueva puede invalidar. Si no
    # hay abierta, la última registrada con su resultado.
    row = db.execute(
        query.where(DecisionJournalEntry.status == "open").order_by(*newest).limit(1)
    ).first() or db.execute(query.order_by(*newest).limit(1)).first()
    if row is None:
        return None
    entry, comp = row
    memory = decision_memory(entry)
    return {
        "id": entry.id,
        "ticker": comp.ticker,
        "decision": entry.decision,
        "decision_date": entry.decision_date.isoformat() if entry.decision_date else None,
        "status": entry.status,
        "rationale": _short(entry.rationale),
        "thesis_version_id": entry.thesis_version_id,
        "price": float(entry.price) if entry.price is not None else None,
        "hypothesis": [_short(item, 160) for item in memory["hypothesis"][:5]],
        "risks": [_short(item, 160) for item in memory["risks"][:5]],
        "invalidation_conditions": [
            _short(item, 160) for item in memory["invalidation_conditions"][:5]
        ],
        "outcome": memory["outcome"],
    }


def build_permanent_context(
    db: Session,
    *,
    company: Company | None = None,
    page: Any = None,
    view: Any = None,
    read_positions: Callable[[], list[Position]] | None = None,
) -> dict[str, Any]:
    """Foto permanente del turno. ``page`` es ResolvedPageContext o su eco."""
    tenant = session_tenant_id(db)
    if company is None and page is not None:
        company = getattr(page, "company", None)
    vista: dict[str, Any] | None = None
    if page is not None:
        if isinstance(page, dict):
            vista = {"path": page.get("path"), "label": page.get("label"), "ticker": page.get("ticker")}
        else:
            vista = {"path": page.path, "label": page.label, "ticker": page.ticker}
    view_dict = _view_dict(view)
    if view_dict is not None:
        vista = {**(vista or {}), "view": view_dict}
    empresa = (
        {"ticker": company.ticker, "name": company.name, "currency": company.currency}
        if company is not None else None
    )
    cartera = _portfolio(db, tenant, company, read_positions)
    decision = _decision(db, tenant, company)

    lines: list[str] = []
    if vista:
        tab = f", pestaña {view_dict['tab']}" if view_dict else ""
        lines.append(f"Vista actual: {_short(vista.get('label') or vista.get('path'))}{tab}.")
    if empresa:
        lines.append(f"Empresa en foco: {empresa['name']} ({empresa['ticker']}).")
    if cartera.get("status") == "con_posicion":
        weight = (
            f", {str(cartera['weight_pct']).replace('.', ',')} % de la cartera"
            if cartera.get("weight_pct") is not None else ", peso sin dato comparable"
        )
        lines.append(f"Cartera: llevas {cartera['ticker']}{weight}.")
    elif cartera.get("status") == "sin_posicion":
        lines.append(f"Cartera: sin posición en {cartera['ticker']}.")
    elif cartera.get("status") == "ok":
        lines.append(f"Cartera: {cartera['positions']} posiciones abiertas.")
    if decision:
        lines.append(
            f"Última decisión ({decision['decision_date']}, {decision['status']}): "
            f"{decision['decision']} {decision['ticker']}; motivo: {decision['rationale']}"
        )
        if decision["invalidation_conditions"]:
            lines.append(
                "Se invalidaría si: " + " | ".join(decision["invalidation_conditions"])
            )
        if decision["outcome"]:
            lines.append(
                f"Resultado registrado: {decision['outcome'].get('verdict')} — "
                f"{_short(decision['outcome'].get('note'), 160)}"
            )
    sources: list[dict[str, Any]] = []
    if decision:
        sources.append({
            "type": "decision_journal_entry",
            "id": decision["id"],
            "title": f"Diario {decision['ticker']}",
            "url": f"/research/{quote(decision['ticker'], safe='')}/decision-lessons",
        })
    if cartera.get("status") in ("con_posicion", "ok"):
        sources.append({"type": "portfolio", "id": None, "title": "Cartera", "url": "/portfolio"})
    return {
        "vista": vista,
        "empresa": empresa,
        "cartera": cartera,
        "decision": decision,
        "lines": lines,
        "sources": sources,
    }
