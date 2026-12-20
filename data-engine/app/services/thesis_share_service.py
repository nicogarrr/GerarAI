"""Enlaces publicos revocables a tesis publicadas.

Modelo de amenaza: la URL es un secreto portador (256 bits). Solo se guarda su
SHA-256; el token en claro se devuelve una vez al crearlo. Revocar o regenerar
deja la URL antigua en 404 (mismo cuerpo que un token inexistente). El payload
publico contiene solo la tesis y la empresa: ni cartera, ni watchlist, ni
notas, ni alertas, ni identificadores internos del tenant.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import Company, Tenant, ThesisShareLink, ThesisVersion
from app.services.fair_value_service import listed_scenario_value, listed_value
from app.services.thesis_publication_gate import thesis_withheld_reason
from app.valuation.currency import listing_currency, normalize_currency

TOKEN_PREFIX = "gts_"
TOKEN_MAX_LENGTH = 80
LAST_USED_WRITE_INTERVAL = timedelta(hours=1)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_link(db: Session, thesis: ThesisVersion) -> tuple[str, ThesisShareLink]:
    """Revoca los enlaces de la empresa y crea uno nuevo para esta version."""
    if thesis.status != "published":
        raise ValueError("Solo se comparten tesis publicadas")
    now = datetime.now(UTC)
    for row in active_for_company(db, thesis.company_id, lock=True):
        row.revoked_at = now
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    link = ThesisShareLink(thesis_version_id=thesis.id, token_hash=hash_token(token))
    db.add(link)
    db.commit()
    db.refresh(link)
    return token, link


def active_for_company(
    db: Session, company_id: int, *, lock: bool = False
) -> list[ThesisShareLink]:
    statement = (
        select(ThesisShareLink)
        .join(ThesisVersion, ThesisVersion.id == ThesisShareLink.thesis_version_id)
        .where(
            ThesisVersion.company_id == company_id,
            ThesisShareLink.revoked_at.is_(None),
            *tenant_filters(db, ThesisShareLink),
        )
        .order_by(ThesisShareLink.created_at.desc(), ThesisShareLink.id.desc())
    )
    if lock:
        statement = statement.with_for_update()
    return list(db.scalars(statement).all())


def revoke_for_company(db: Session, company_id: int) -> int:
    now = datetime.now(UTC)
    rows = active_for_company(db, company_id)
    for row in rows:
        row.revoked_at = now
    if rows:
        db.commit()
    return len(rows)


def link_state(db: Session, company_id: int) -> dict:
    rows = active_for_company(db, company_id)
    if not rows:
        return {"active": False, "created_at": None, "last_used_at": None}
    row = rows[0]
    return {
        "active": True,
        "created_at": row.created_at,
        "last_used_at": row.last_used_at,
    }


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    moment = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return moment.isoformat()


def _number(value) -> float | None:
    return None if value is None else float(value)


def public_payload(db: Session, token: str) -> dict | None:
    """Tesis publica para el token, o None si no existe, esta revocada o no es publicable.

    ``db`` se abre sin tenant a proposito: el token es la unica identidad.
    """
    if (
        not token.startswith(TOKEN_PREFIX)
        or not token.isascii()
        or len(token) > TOKEN_MAX_LENGTH
    ):
        return None
    digest = hash_token(token)
    link = db.scalar(
        select(ThesisShareLink)
        .where(ThesisShareLink.token_hash == digest)
        .execution_options(include_all_tenants=True)
    )
    if (
        link is None
        or not hmac.compare_digest(link.token_hash, digest)
        or link.revoked_at is not None
    ):
        return None
    tenant = db.get(Tenant, link.tenant_id) if link.tenant_id is not None else None
    if tenant is None or tenant.status != "active":
        return None
    thesis = db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.id == link.thesis_version_id)
        .execution_options(include_all_tenants=True)
    )
    if thesis is None or thesis.status != "published":
        return None
    # Si el modelo dejo de ser publicable, el enlace falla cerrado: no se
    # publica una version que hoy no pasaria la puerta.
    if thesis_withheld_reason(db, thesis):
        return None
    company = db.scalar(
        select(Company)
        .where(Company.id == thesis.company_id)
        .execution_options(include_all_tenants=True)
    )
    if company is None:
        return None

    now = datetime.now(UTC)
    last_used = link.last_used_at
    if last_used is not None:
        last_used = last_used.replace(tzinfo=UTC) if last_used.tzinfo is None else last_used.astimezone(UTC)
    if last_used is None or now - last_used >= LAST_USED_WRITE_INTERVAL:
        link.last_used_at = now
        db.commit()

    basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
    company_ccy = company.currency
    if company_ccy is not None and normalize_currency(company_ccy)[1] != 1:
        company_ccy = listing_currency(company.ticker, company_ccy)

    # La ficha pública usa una sola moneda para valorar el ticker. Una
    # cotización explícitamente incompatible (también en subunidades) no
    # puede rotularse con esa moneda ni respaldar el margen que la usa.
    # Compatibilidad: las versiones antiguas sin declaración no cambian.
    declared_price_ccy = basis.get("price_currency")
    compatible_price = "price_currency" not in basis or (
        isinstance(declared_price_ccy, str)
        and bool(company_ccy)
        and normalize_currency(declared_price_ccy) == (company_ccy.upper(), 1)
    )

    # Revision de la version enlazada: resultado y fecha. El actor queda en
    # el registro interno; un enlace publico nunca lo expone.
    from app.services.thesis_version_pin import review_by_version

    review = review_by_version(db, [thesis.id], tenant_id=link.tenant_id).get(thesis.id)
    return {
        "review": (
            {
                "version": thesis.version,
                "result": review["result"],
                "decided_at": review["decided_at"],
            }
            if review
            else None
        ),
        "company": {
            "name": company.name,
            "ticker": company.ticker,
            "currency": company_ccy,
        },
        "version": thesis.version,
        "published_at": _iso(thesis.updated_at or thesis.created_at),
        "rating": thesis.rating,
        "current_price": _number(thesis.current_price) if compatible_price else None,
        "bear_value": listed_scenario_value(basis, "bear", thesis.bear_value),
        "base_value": listed_scenario_value(basis, "base", thesis.base_value),
        "bull_value": listed_scenario_value(basis, "bull", thesis.bull_value),
        "expected_value": listed_value(basis, fallback={"expected_value": thesis.expected_value}),
        "margin_of_safety": _number(thesis.margin_of_safety) if compatible_price else None,
        "executive_summary": thesis.executive_summary,
        "hypothesis": thesis.hypothesis,
        "catalysts": thesis.catalysts,
        "invalidation_criteria": thesis.invalidation_criteria,
        "thesis_markdown": thesis.thesis_markdown,
        "data_confidence_score": thesis.data_confidence_score,
        "source_coverage_score": thesis.source_coverage_score,
    }
