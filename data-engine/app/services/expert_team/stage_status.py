"""Estado honesto de una etapa del pipeline de expertos cuando el LLM no está.

Auditoría A21 (2026-12-12, producción): en 7 días el Recopilador acabó en
``error`` en 3.001 de 3.097 corridas y el escéptico en ``no_data`` en 2.871,
casi todo por cuota agotada (``ProviderHTTPError``) y presupuesto
(``BudgetExceededError``), no por fallos del experto. Llamarlo «error»
esconde la causa y, peor, la traza de esa corrida sustituía a la última
buena que lee la tesis v2. Aquí se clasifica una sola vez: cuota/presupuesto
= ``paused`` (se reintenta cuando vuelva, no hay nada que arreglar en el
experto); el resto sigue siendo ``error``.
"""

from __future__ import annotations

#: Estados que dejan trabajo aprovechable para la tesis / tesis v2.
USABLE_STAGE_STATUSES: frozenset[str] = frozenset(
    {"stored", "full_data", "no_assumptions", "no_firms", "ok"}
)


def llm_failure_status(exc: BaseException) -> str:
    """``paused`` si el LLM no pudo por cuota/presupuesto; ``error`` si no."""
    from app.llm.errors import ProviderHTTPError
    from app.services.budget import BudgetExceededError

    if isinstance(exc, BudgetExceededError):
        return "paused"
    if isinstance(exc, ProviderHTTPError) and exc.status_code in (402, 429):
        return "paused"
    return "error"


def llm_failure_problem(exc: BaseException) -> str:
    status = llm_failure_status(exc)
    if status == "paused":
        return f"llm:paused:{type(exc).__name__}"
    return f"llm:{type(exc).__name__}"


__all__ = ["USABLE_STAGE_STATUSES", "llm_failure_problem", "llm_failure_status"]
