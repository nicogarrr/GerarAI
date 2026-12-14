"""Endpoint de solo lectura: seguimiento de operaciones simuladas vs reales.

Sin persistencia: se computa al leer del tenant autenticado (get_db fija el
contexto y los guards de escritura). La cohorte demo manual vive en Mongo,
que solo ve la capa Next: llega como filas en el cuerpo del POST. Es un
POST de lectura: no escribe nada.

Confianza: las filas demo NO se tratan como verificadas por el servidor; la
salida etiqueta la cohorte como declarada por el cliente. Cada fila se
valida por separado: las malformadas se descartan contadas, nunca tumban la
petición; topes de filas en cuerpo y en consultas; las filas del cuerpo
jamás alimentan las cohortes real o LLM: solo la suya.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.sim_vs_real_service import (
    MAX_ROWS_PER_LOAD,
    compare,
    demo_event_from_payload,
    demo_exclusion_reason,
    load_llm_events_counted,
    load_real_events_counted,
)

router = APIRouter()


class DemoRow(BaseModel):
    """Fila del historial de la cuenta demo manual, ya leída por Next.

    Campos conocidos acotados; los extras del wire real (name, fee,
    createdAt, simulated…) se ignoran. Cualquier campo de ámbito ajeno
    (tenant_id, userId) es inerte por diseño: la fila solo alimenta la
    cohorte demo etiquetada como no verificada, nunca las verificadas.
    """

    model_config = ConfigDict(extra="ignore")

    status: str = Field(max_length=12)
    symbol: str = Field(min_length=1, max_length=20)
    side: str = Field(max_length=8)
    openClose: str = Field(max_length=8)
    kind: str = Field(default="accion", max_length=12)
    fillPrice: float | None = Field(default=None, allow_inf_nan=False)
    quantity: float | None = Field(default=None, allow_inf_nan=False)
    currency: str | None = Field(default=None, max_length=8)
    clientOrderId: str | None = Field(default=None, max_length=120)
    # Wire real de Next: epoch ms (número) o string ISO.
    executedAt: int | float | str | None = None


class SimVsRealRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    demo_rows: list[dict] = Field(default_factory=list, max_length=MAX_ROWS_PER_LOAD)


@router.post("/sim-vs-real")
def sim_vs_real(body: SimVsRealRequest, db: Session = Depends(get_db)) -> dict:
    real_events, exclusions = load_real_events_counted(db)
    llm_events, llm_exclusions = load_llm_events_counted(db)
    for motivo, n in llm_exclusions.items():
        exclusions[motivo] = exclusions.get(motivo, 0) + n

    aceptadas = 0
    descartadas = 0
    demo_events = []
    for raw in body.demo_rows:
        try:
            row = DemoRow.model_validate(raw)
        except ValidationError:
            descartadas += 1
            exclusions["demo_malformada"] = exclusions.get("demo_malformada", 0) + 1
            continue
        motivo = demo_exclusion_reason(raw)
        if motivo is not None:
            descartadas += 1
            exclusions[motivo] = exclusions.get(motivo, 0) + 1
            continue
        event = demo_event_from_payload(row.model_dump())
        if event is None:  # defensivo: no debería ocurrir tras el motivo
            descartadas += 1
            exclusions["demo_malformada"] = exclusions.get("demo_malformada", 0) + 1
            continue
        aceptadas += 1
        demo_events.append(event)

    out = compare(real_events + llm_events + demo_events, exclusions=exclusions)
    out["cohorte_demo_conteo"] = {
        "recibidas": len(body.demo_rows),
        "aceptadas": aceptadas,
        "descartadas": descartadas,
        "confianza": "declarada por el cliente, no verificada por el servidor",
    }
    out["historia_acotada"] = {
        "limite_por_carga": MAX_ROWS_PER_LOAD,
        "real_en_limite": len(real_events) >= MAX_ROWS_PER_LOAD,
        "llm_en_limite": len(llm_events) >= MAX_ROWS_PER_LOAD,
        "demo_en_limite": len(body.demo_rows) >= MAX_ROWS_PER_LOAD,
    }
    return out
