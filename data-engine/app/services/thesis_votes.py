"""«Me sirve» sobre tesis publicadas: votos agregados, sin identidades.

Reglas: solo versiones publicadas; un voto por usuario y version; tenant y
usuario salen de la sesion; ``holds_position`` se calcula aqui (posicion abierta
del propio tenant), nunca lo envia el cliente. Las respuestas son solo
agregados: sin ids de votante, tenant ni tamaño de posicion. Los votos no
tocan valoracion, puerta de publicacion ni texto de tesis.
"""
from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Position, Tenant, ThesisVersion, ThesisVote
from app.services.thesis_service import ThesisService

#: Debajo de este total no se presenta como senal: se avisa «pocos votos».
MIN_VOTES_FOR_SIGNAL = 5


class VoteError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def votable_thesis(db: Session, ticker: str) -> ThesisVersion | None:
    """La tesis publicada que el usuario ve: la propia o, si no, la compartida."""
    service = ThesisService()
    thesis = service.latest_published(db, ticker)
    return thesis or service.latest_shared_published(db, ticker)


def _identity(db: Session) -> tuple[int, str]:
    tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
    if tenant_id is None or not user_id:
        raise VoteError(401, "Inicia sesion para votar.")
    return int(tenant_id), str(user_id)


#: Tenants de demo o de auditoria no cuentan como «con posicion» (se mira el
#: tenant del VOTANTE por external_id/nombre, nunca por ticker).
#: LIMITE CONOCIDO: es una coincidencia por subcadena en minusculas. Un tenant
#: real cuyo nombre contenga «demo» o «audit» (p. ej. «Audit Capital») queda
#: fuera del recuento de holders, y un tenant demo con otro nombre entraria.
#: El voto en si cuenta igual; solo cambia holder_vote_count.
_NON_HOLDER_MARKERS = ("demo", "audit")


def _is_demo_tenant(db: Session, tenant_id: int) -> bool:
    tenant = db.get(Tenant, tenant_id, execution_options={"include_all_tenants": True})
    if tenant is None:
        return False
    label = f"{tenant.external_id or ''} {getattr(tenant, 'name', '') or ''}".lower()
    return any(marker in label for marker in _NON_HOLDER_MARKERS)


def _holds_position(db: Session, company_id: int) -> bool:
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or _is_demo_tenant(db, int(tenant_id)):
        return False
    # Position esta filtrada por el tenant de la sesion: solo cartera propia.
    # Las cuentas demo manuales viven fuera de esta tabla y no cuentan.
    return db.scalar(
        select(Position.id).where(Position.company_id == company_id, Position.quantity > 0).limit(1)
    ) is not None


# Las consultas por votante pasan include_all_tenants a proposito y filtran por
# tenant_id y user_id de la sesion de forma explicita: el filtro es de esta
# funcion y los tests lo ejercen sin depender del filtro global.
def summary(db: Session, thesis: ThesisVersion) -> dict:
    total, holders = db.execute(
        select(
            func.count(ThesisVote.id),
            func.coalesce(func.sum(case((ThesisVote.holds_position.is_(True), 1), else_=0)), 0),
        )
        .where(ThesisVote.thesis_version_id == thesis.id)
        .execution_options(include_all_tenants=True)
    ).one()
    mine = None
    tenant_id, user_id = db.info.get("tenant_id"), db.info.get("user_id")
    if tenant_id is not None and user_id:
        mine = db.scalar(
            select(ThesisVote.id).where(
                ThesisVote.thesis_version_id == thesis.id,
                ThesisVote.tenant_id == tenant_id,
                ThesisVote.user_id == str(user_id),
            ).execution_options(include_all_tenants=True)
        ) is not None
    total, holders = int(total or 0), int(holders or 0)
    return {
        "thesis_version_id": thesis.id,
        "version": thesis.version,
        "vote_count": total,
        "holder_vote_count": holders,
        "my_vote": mine,
        "few_votes": total < MIN_VOTES_FOR_SIGNAL,
        "label": "Utilidad percibida, no precision de la tesis",
    }


def cast_vote(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise VoteError(404, "No hay tesis publicada para votar.")
    exists = db.scalar(
        select(ThesisVote.id).where(
            ThesisVote.thesis_version_id == thesis.id,
            ThesisVote.tenant_id == tenant_id,
            ThesisVote.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )
    if exists is None:
        db.add(ThesisVote(
            thesis_version_id=thesis.id, company_id=thesis.company_id, user_id=user_id,
            holds_position=_holds_position(db, thesis.company_id),
        ))
        try:
            db.commit()
        except IntegrityError:
            # Dos PUT simultaneos: gana el primero; el segundo es idempotente.
            db.rollback()
    return summary(db, thesis)


def remove_vote(db: Session, ticker: str) -> dict:
    tenant_id, user_id = _identity(db)
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise VoteError(404, "No hay tesis publicada.")
    row = db.scalar(
        select(ThesisVote).where(
            ThesisVote.thesis_version_id == thesis.id,
            ThesisVote.tenant_id == tenant_id,
            ThesisVote.user_id == user_id,
        ).execution_options(include_all_tenants=True)
    )
    if row is not None:
        db.delete(row)
        db.commit()
    return summary(db, thesis)


def read_votes(db: Session, ticker: str) -> dict:
    thesis = votable_thesis(db, ticker)
    if thesis is None:
        raise VoteError(404, "No hay tesis publicada.")
    return summary(db, thesis)


