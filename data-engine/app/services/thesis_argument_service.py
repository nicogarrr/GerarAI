"""Argumentos bull/bear con prueba medible, estado fechado y proxima revision.

Veracidad: un estado de seguimiento (holding/weakening/faded) solo se acepta
con prueba medible, fuente https y fecha de la fuente no futura. Sin eso el
argumento se guarda como ``no_evaluable``; nunca se infiere un estado.
La revision vencida se calcula en lectura, no se guarda.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import ThesisArgumentCheck

SIDES = ("bull", "bear")
TRACKED_STATUSES = ("holding", "weakening", "faded")
NOT_EVALUABLE = "no_evaluable"
STATUSES = (*TRACKED_STATUSES, NOT_EVALUABLE)
MAX_ARGUMENTS_PER_COMPANY = 30


class ArgumentValidationError(ValueError):
    pass


def _clean(value: str | None) -> str | None:
    text = (value or "").strip()
    return text or None


def _https_url(value: str | None) -> str | None:
    text = _clean(value)
    if text is None:
        return None
    parsed = urlparse(text)
    return text if parsed.scheme == "https" and parsed.netloc else None


def normalize(payload: dict, today: date) -> dict:
    """Valida y devuelve los campos a guardar; degrada el estado sin fuente."""
    side = payload.get("side")
    if side not in SIDES:
        raise ArgumentValidationError("side debe ser bull o bear")
    argument = _clean(payload.get("argument"))
    if argument is None:
        raise ArgumentValidationError("argument es obligatorio")
    status = payload.get("status") or NOT_EVALUABLE
    if status not in STATUSES:
        raise ArgumentValidationError("status no valido")
    test_metric = _clean(payload.get("test_metric"))
    source_url = _https_url(payload.get("source_url"))
    source_date = payload.get("source_date")
    if source_date is not None and source_date > today:
        raise ArgumentValidationError("source_date no puede ser futura")
    next_check = payload.get("next_check_date")
    if next_check is not None and source_date is not None and next_check < source_date:
        raise ArgumentValidationError("next_check_date anterior a source_date")
    if status in TRACKED_STATUSES and not (test_metric and source_url and source_date):
        status = NOT_EVALUABLE
    return {
        "side": side,
        "argument": argument,
        "test_metric": test_metric,
        "status": status,
        "source_url": source_url,
        "source_date": source_date,
        "what_to_watch": _clean(payload.get("what_to_watch")),
        "next_check_date": next_check,
    }


def review_state(row: ThesisArgumentCheck, today: date) -> str:
    """``sin_fecha`` | ``vencida`` | ``al_dia`` segun next_check_date."""
    if row.next_check_date is None:
        return "sin_fecha"
    return "vencida" if row.next_check_date < today else "al_dia"


def serialize(row: ThesisArgumentCheck, today: date) -> dict:
    return {
        "id": row.id,
        "side": row.side,
        "argument": row.argument,
        "test_metric": row.test_metric,
        "status": row.status,
        "source_url": row.source_url,
        "source_date": row.source_date.isoformat() if row.source_date else None,
        "what_to_watch": row.what_to_watch,
        "next_check_date": row.next_check_date.isoformat() if row.next_check_date else None,
        "review": review_state(row, today),
    }


def build_seed_arguments(
    hypothesis: str | None, invalidation_criteria: list | None
) -> list[dict]:
    """Argumentos bull/bear derivados de la propia tesis generada.

    La tabla de seguimiento nacia vacia para toda empresa (0 argumentos)
    porque solo se llenaba a mano, aunque la tesis ya trae hipotesis
    (bull) y criterios de invalidacion (bear). Se siembran como
    ``no_evaluable``: el texto viene de la tesis, pero ningun estado de
    seguimiento se afirma sin prueba medible, fuente y fecha.
    """
    seeds: list[dict] = []
    bull = _clean(hypothesis)
    if bull:
        seeds.append({
            "side": "bull", "argument": bull[:2000], "test_metric": None,
            "status": NOT_EVALUABLE, "source_url": None, "source_date": None,
            "what_to_watch": None, "next_check_date": None,
        })
    for criterion in invalidation_criteria or []:
        bear = _clean(str(criterion)) if criterion is not None else None
        if bear and not bear.lower().startswith("tesis en formaci"):
            seeds.append({
                "side": "bear", "argument": bear[:2000], "test_metric": None,
                "status": NOT_EVALUABLE, "source_url": None, "source_date": None,
                "what_to_watch": bear[:1000], "next_check_date": None,
            })
            break
    return seeds


def seed_arguments_from_thesis(
    db: Session, company_id: int, tenant_id: int | None,
    hypothesis: str | None, invalidation_criteria: list | None,
) -> int:
    """Siembra bull/bear solo si la empresa aun no tiene argumentos.

    Idempotente y sin pisar ediciones del usuario: si ya hay filas (a
    mano o sembradas), no se toca nada. No hace commit.
    """
    seeds = build_seed_arguments(hypothesis, invalidation_criteria)
    if not seeds:
        return 0
    existing = db.scalar(
        select(ThesisArgumentCheck.id).where(
            ThesisArgumentCheck.company_id == company_id,
            ThesisArgumentCheck.tenant_id == tenant_id,
        ).limit(1)
    )
    if existing is not None:
        return 0
    for fields in seeds:
        db.add(ThesisArgumentCheck(company_id=company_id, tenant_id=tenant_id, **fields))
    db.flush()
    return len(seeds)


def list_arguments(db: Session, company_id: int, today: date) -> list[dict]:
    rows = db.scalars(
        select(ThesisArgumentCheck)
        .where(ThesisArgumentCheck.company_id == company_id, *tenant_filters(db, ThesisArgumentCheck))
        .order_by(ThesisArgumentCheck.side, ThesisArgumentCheck.id)
    ).all()
    return [serialize(r, today) for r in rows]


def create_argument(db: Session, company_id: int, payload: dict, today: date) -> dict:
    fields = normalize(payload, today)
    count = len(
        db.scalars(select(ThesisArgumentCheck.id).where(ThesisArgumentCheck.company_id == company_id)).all()
    )
    if count >= MAX_ARGUMENTS_PER_COMPANY:
        raise ArgumentValidationError("limite de argumentos por empresa alcanzado")
    row = ThesisArgumentCheck(company_id=company_id, **fields)
    db.add(row)
    db.commit()
    db.refresh(row)
    return serialize(row, today)


def update_argument(
    db: Session, company_id: int, argument_id: int, payload: dict, today: date
) -> dict | None:
    row = db.scalars(
        select(ThesisArgumentCheck).where(
            ThesisArgumentCheck.id == argument_id,
            ThesisArgumentCheck.company_id == company_id,
            *tenant_filters(db, ThesisArgumentCheck),
        )
    ).first()
    if row is None:
        return None
    for key, value in normalize(payload, today).items():
        setattr(row, key, value)
    db.commit()
    db.refresh(row)
    return serialize(row, today)


def delete_argument(db: Session, company_id: int, argument_id: int) -> bool:
    row = db.scalars(
        select(ThesisArgumentCheck).where(
            ThesisArgumentCheck.id == argument_id,
            ThesisArgumentCheck.company_id == company_id,
            *tenant_filters(db, ThesisArgumentCheck),
        )
    ).first()
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True
