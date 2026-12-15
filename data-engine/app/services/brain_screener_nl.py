"""Screening en lenguaje natural dentro del Cerebro.

«Busca empresas tecnologicas en el NASDAQ con ROIC mayor del 15 %» se
responde sin LLM: se parsea a filtros, se ejecuta sobre el maestro y las
metricas del tenant de la sesion, y la respuesta dice que filtros se
entendieron, cuantas candidatas habia y cuantas quedaron fuera por no
tener la metrica registrada. La llamada queda en la traza de herramientas.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.schemas import ChatResponse
from app.services.brain_tool_trace import record_tool_call
from app.services.screener_lenguaje_natural import (
    looks_like_screening,
    parse_natural_screen,
    run_natural_screen,
)


def _format_value(entry: dict) -> str:
    value = entry["value"]
    if abs(value) <= 1.5 and entry.get("unit") in ("decimal", "ratio", "fraction", "%"):
        return f"{value * 100:.1f} %"
    return f"{value:g}"


def answer_natural_screen(db: Session, question: str) -> ChatResponse | None:
    if not looks_like_screening(question or ""):
        return None
    screen = parse_natural_screen(question)
    tenant_id = db.info.get("tenant_id")
    tenant_id = tenant_id if isinstance(tenant_id, int) and tenant_id > 0 else None
    try:
        outcome = run_natural_screen(db, screen, tenant_id=tenant_id)
    except ValueError as error:
        record_tool_call(
            "screener_lenguaje_natural",
            {"filtros": screen.understood},
            str(error),
            status="sin_datos",
        )
        return ChatResponse(
            answer=(
                "He entendido el screening ("
                + "; ".join(screen.understood)
                + f"), pero no puedo ejecutarlo tal cual: {error}"
            ),
            sources=[],
            model="deterministic",
            confidence=0,
            llm_trace={"path": "screener_lenguaje_natural", "generated": False},
        )
    record_tool_call(
        "screener_lenguaje_natural",
        {"filtros": screen.understood, "limite": screen.limit},
        (
            f"{outcome['count']} empresas de {outcome['candidates']} candidatas; "
            f"{outcome['excluded_without_metric_data']} fuera sin metrica registrada"
        ),
    )
    lines = [
        "Screening en lenguaje natural. Filtros entendidos: "
        + "; ".join(screen.understood)
        + f". Candidatas en el maestro: {outcome['candidates']}.",
    ]
    if outcome["excluded_without_metric_data"]:
        lines.append(
            f"{outcome['excluded_without_metric_data']} quedaron fuera por no "
            "tener registrada alguna metrica pedida (no se les inventa el dato)."
        )
    if not outcome["results"]:
        lines.append(
            "Ninguna empresa cumple todos los filtros con los datos registrados. "
            "Prueba a aflojar un filtro o a pedir otro sector/bolsa."
        )
    for row in outcome["results"]:
        price = (
            f"{row['price']:g} {row['currency']} ({row['price_date']})"
            if row["price"] is not None else "sin cierre registrado"
        )
        metrics = ", ".join(
            f"{name} {_format_value(entry)} ({entry['period']})"
            for name, entry in row["metrics"].items()
        )
        lines.append(
            f"- {row['ticker']} · {row['name']} · {row['sector']} / "
            f"{row['industry']} · {row['exchange']} · {price}"
            + (f" · {metrics}" if metrics else "")
        )
    lines.append(
        "Precio = ultimo cierre registrado con su fecha. "
        "Investigacion, no asesoramiento financiero."
    )
    return ChatResponse(
        answer="\n".join(lines),
        sources=[],
        model="deterministic",
        confidence=0,
        llm_trace={"path": "screener_lenguaje_natural", "generated": False},
    )
