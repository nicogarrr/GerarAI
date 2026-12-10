"""Pack de evidencia macro oficial para la tesis y el contexto de régimen.

Mismo patrón que ``news_valuation``: un pack de SOLO LECTURA con las cifras
macro oficiales (fuentes de ``macro_source_registry``), cada una con su
fuente, su periodo y su estado. NUNCA toca un número del modelo: ni la
valoración, ni el régimen, ni el auto-WACC leen nada de aquí. Es contexto
declarado para el lector.

Fail-closed: una fuente caída no rompe la tesis ni el régimen; el pack la
declara ``unavailable`` con el motivo. Si TODAS fallan, el pack agregado es
``unavailable`` y el consumidor (sección del memo, macro_context del
snapshot) muestra el aviso en vez de omitirlo en silencio.

Lleva el aviso «No es asesoramiento financiero»: las cifras macro son
contexto, no una recomendación.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from app.services.macro_source_registry import (
    EVIDENCE_SOURCES,
    MacroSourceSpec,
    indicator_line,
    resolve_fetcher,
)

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "No es asesoramiento financiero (Not financial advice): el contexto macro "
    "es evidencia oficial citada, no una recomendación."
)

_MACRO_TIMEOUT_SECONDS = 8.0

NO_DATA_NOTE_ES = "Contexto macro oficial no disponible ahora mismo: ninguna fuente registrada respondió."

#: En APP_ENV=test la capa en vivo no sale a red (guardia de brain_live_tools):
#: el pack lo declara, no se queda vacío en silencio.
NO_LIVE_NOTE_ES = "Las fuentes macro en vivo no se consultan en este entorno (APP_ENV=test)."


async def _call_fetcher(fetcher) -> dict | None:
    try:
        return await asyncio.wait_for(fetcher(), timeout=_MACRO_TIMEOUT_SECONDS)
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el pack
        logger.warning("macro evidence: una fuente fallo", exc_info=True)
        return None


#: Caché negativa corta del camino en vivo: con las fuentes caídas, cada
#: lector (GET /market/regime, memo de tesis) esperaría el timeout de 8 s.
#: Se cachea solo el pack agregado ``unavailable`` durante un minuto y solo
#: mientras los fetchers sean los mismos objetos (en prod son funciones de
#: módulo estables; en tests, dobles nuevos por test -> nunca hay contagio).
_NEGATIVE_CACHE_TTL_SECONDS = 60.0
_negative_cache: tuple[float, tuple, dict[str, Any]] | None = None


async def build_macro_evidence_pack(
    sources: tuple[MacroSourceSpec, ...] | None = None,
) -> dict[str, Any]:
    """Pack con todas las fuentes registradas, cada una con fuente y estado.

    En APP_ENV=test no hay tráfico en vivo (determinismo de la suite, la
    misma guarda que brain_live_tools): el pack se declara unavailable con
    el motivo, y los tests inyectan las fuentes por ``sources``.
    """
    global _negative_cache
    from app.services.brain_live_tools import _live_calls_allowed

    # El pack por defecto es EVIDENCE_SOURCES (BCE + Eurostat), no todo el
    # catálogo del cerebro: las fuentes nuevas del chat NO entran en la
    # tesis v2 (zona de Nico) sin su decisión. Pineado por test.
    specs = sources if sources is not None else EVIDENCE_SOURCES
    if sources is None and not _live_calls_allowed():
        return {"status": "unavailable", "sources": [], "aviso": NO_LIVE_NOTE_ES, "disclaimer": DISCLAIMER}
    fetchers = tuple(resolve_fetcher(s) for s in specs)
    if sources is None and _negative_cache is not None:
        expires_at, cached_fetchers, cached_pack = _negative_cache
        if time.monotonic() < expires_at and cached_fetchers == fetchers:
            return cached_pack
    payloads = await asyncio.gather(*(_call_fetcher(f) for f in fetchers))
    blocks = []
    for spec, payload in zip(specs, payloads):
        if payload is None:
            blocks.append(
                {
                    "source_id": spec.id,
                    "fuente": spec.nombre,
                    "status": "unavailable",
                    "aviso": f"{spec.nombre} no responde ahora mismo; sus cifras no se muestran.",
                    "indicators": [],
                }
            )
        else:
            blocks.append(
                {
                    "source_id": spec.id,
                    "fuente": spec.nombre,
                    "status": payload.get("status"),
                    "indicators": payload.get("indicators") or [],
                }
            )
    if all(block["status"] == "unavailable" for block in blocks):
        status = "unavailable"
    elif any(block["status"] != "ok" for block in blocks):
        status = "partial"
    else:
        status = "ok"
    pack = {"status": status, "sources": blocks, "disclaimer": DISCLAIMER}
    if sources is None:
        _negative_cache = (
            (time.monotonic() + _NEGATIVE_CACHE_TTL_SECONDS, fetchers, pack)
            if status == "unavailable"
            else None
        )
    return pack


def macro_section_markdown_safe() -> str:
    """Sección de contexto macro para el memo de tesis, fail-closed.

    Nunca propaga una excepción: si las fuentes o el propio pack fallan,
    la sección lo declara en una línea (avisar en vez de ocultar) y la
    tesis se genera igual.
    """
    try:
        from app.services.async_bridge import run_from_any_context

        return macro_markdown(run_from_any_context(build_macro_evidence_pack()))
    except Exception:  # noqa: BLE001 - el contexto nunca rompe la tesis
        logger.warning("macro evidence section failed", exc_info=True)
        return f"\n\n## Contexto macro oficial\n\n{NO_DATA_NOTE_ES}\n"


def macro_context_block(pack: dict[str, Any]) -> dict[str, Any]:
    """Bloque ``macro_context`` para la respuesta del régimen de mercado.

    Solo lectura y composición: el snapshot persistido no cambia ni su
    cómputo ni su checksum; este bloque se añade en la lectura.
    """
    indicators = [
        {
            "id": indicator.get("id"),
            "nombre": indicator.get("nombre"),
            "valor": indicator.get("valor"),
            "unidad": indicator.get("unidad"),
            "periodo": indicator.get("periodo_texto") or indicator.get("periodo"),
            "estado": indicator.get("estado"),
            "aviso": indicator.get("aviso"),
            "fuente": indicator.get("fuente"),
            "fuente_url": indicator.get("fuente_url"),
        }
        for block in pack.get("sources") or []
        for indicator in block.get("indicators") or []
    ]
    block: dict[str, Any] = {
        "status": pack.get("status"),
        "indicators": indicators,
        "note": "Contexto macro oficial citado junto al régimen; no es una entrada del modelo.",
        "disclaimer": pack.get("disclaimer"),
    }
    if pack.get("status") == "unavailable":
        block["aviso"] = pack.get("aviso") or NO_DATA_NOTE_ES
    return block


def macro_markdown(pack: dict[str, Any]) -> str:
    """Sección determinista del memo de tesis: contexto macro oficial citado.

    Una línea por indicador con valor, unidad, periodo y fuente; los estados
    degradados llevan el aviso literal de la fuente. Sin cifra nunca se
    inventa: la línea dice por qué no hay. Si ninguna fuente respondió, la
    sección lo declara en una línea (avisar en vez de ocultar).
    """
    lines = ["## Contexto macro oficial", ""]
    if pack.get("status") == "unavailable":
        lines.append(pack.get("aviso") or NO_DATA_NOTE_ES)
    else:
        for block in pack.get("sources") or []:
            if block.get("status") == "unavailable":
                lines.append(f"- {block.get('aviso')}")
                continue
            for indicator in block.get("indicators") or []:
                lines.append(f"- {indicator_line(indicator, english=False)}")
    lines.extend(["", DISCLAIMER, ""])
    return "\n".join(lines) + "\n"
