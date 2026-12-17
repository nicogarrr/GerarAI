"""Ingesta de hechos relevantes CNMV (OIR) a ``news_events``.

Hueco que cierra: el conector OIR (``connectors/cnmv.py``) parseaba los
hechos relevantes pero ningún llamante de producción lo consumía: ni
persistencia, ni alertas, ni RAG de noticias, ni línea temporal de la
ficha. NOD/PS/cortos sí tenían ingesta diaria; la OIR —resultados,
dividendos, recompras, OPAs— no llegaba a ninguna superficie.

Diseño (fail-closed, sin inventar):

- Solo emisores de la tabla revisada (``cnmv_mapping.issuer_for_nif``) con
  compañía conocida por ISIN/ticker. El resto del registro no se atribuye
  por nombre jamás.
- Identidad oficial ``cnmv:<NIF>:<nº de registro>`` persistida en
  ``dedup_key`` (índice único parcial por tenant, migración 0172):
  re-ingestar la misma ventana no duplica, ni entre workers en paralelo.
  Sin número de registro o sin URL oficial cnmv.es el registro se
  descarta y se cuenta; nunca se fabrica una identidad por titular.
- Cita exacta: titular y categoría tal cual los publica la CNMV, enlace
  al documento oficial, atribución y aviso de gratuidad en el resumen
  (condición de la nota legal CNMV si el servicio cobra). No se
  reproduce el documento; el Cerebro resume *sobre* la cita.
- Procedencia para las superficies existentes: ``connector="cnmv"`` y
  ``date_source="source"`` (fecha-hora oficial de registro) hacen la
  fila elegible para alertas de seguimiento y para el RAG de noticias
  sin tocar sus reglas de fecha verificada. ``event_type="cnmv_oir"``
  la marca como filing en la línea temporal de la ficha.
- Materialidad/dirección: desconocidas hasta que el análisis las lea;
  0/neutral y sin marcar tesis afectada. Un hecho relevante no es por
  sí solo una señal direccional.

Frescura: el actor ``ingest_cnmv_oir`` corre cada 30 min tras el flag
``CNMV_OIR_INGESTION_ENABLED`` (encendido por defecto desde 2026-12-15: sin flag no hay
red). Una corrida = 1 GET por tenant (ventana de 3 días, cubre fin de
semana) a través del pacer compartido CNMV (1 req/s global, respeta
Retry-After). La cuota de polling CNMV no está acreditada: 30 min es
conservador frente al ttl de 15 min del RSS oficial de IP.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Company, NewsEvent
from app.services import cnmv_mapping
from app.services.async_bridge import run_from_any_context
from app.services.connectors.cnmv import fetch_oir_filings

SOURCE = "CNMV"
EVENT_TYPE = "cnmv_oir"
ATTRIBUTION = "Fuente: Comisión Nacional del Mercado de Valores (CNMV)"
FREE_NOTICE = "Información gratuita en cnmv.es"
_NIF_CLEAN = re.compile(r"[^A-Z0-9]")


def evidence_identity(filing: dict[str, Any]) -> str | None:
    """Identidad oficial del registro; None sin ancla verificable."""
    nif = _NIF_CLEAN.sub("", str(filing.get("nif") or "").upper())
    registration = str(filing.get("registration_number") or "").strip()
    url = str(filing.get("document_url") or "").strip()
    if not nif or not registration.isdigit() or not url.startswith("https://www.cnmv.es/"):
        return None
    return f"cnmv:{nif}:{registration}"


def _published_at(filing: dict[str, Any]) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(filing.get("published_at") or ""))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def ingest_cnmv_oir(
    db: Session,
    tenant: int,
    *,
    days: int = 3,
    filings: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    """Una pasada: descarga la ventana OIR y guarda lo nuevo conocido.

    ``filings`` inyectable para tests con fixture grabado (sin red).
    Idempotente por identidad oficial: la segunda pasada guarda 0.
    """
    if filings is None:
        filings = run_from_any_context(fetch_oir_filings(days=days))
    companies = db.scalars(select(Company)).all()
    by_isin = {c.isin.upper(): c for c in companies if c.isin}
    by_ticker = {c.ticker.upper(): c for c in companies if c.ticker}
    known = set(
        db.scalars(
            select(NewsEvent.dedup_key).where(
                NewsEvent.tenant_id == tenant,
                NewsEvent.dedup_key.like("cnmv:%"),
            )
        ).all()
    )
    result = {
        "received": len(filings),
        "saved": 0,
        "skipped_known": 0,
        "skipped_no_identity": 0,
        "skipped_unknown_nif": 0,
        "skipped_unknown_company": 0,
        "skipped_bad_date": 0,
    }
    for filing in filings:
        identity = evidence_identity(filing)
        if identity is None:
            result["skipped_no_identity"] += 1
            continue
        if identity in known:
            result["skipped_known"] += 1
            continue
        issuer = cnmv_mapping.issuer_for_nif(str(filing.get("nif") or ""))
        if issuer is None:
            result["skipped_unknown_nif"] += 1
            continue
        company = by_isin.get(issuer.isin.upper()) or by_ticker.get(issuer.ticker.upper())
        if company is None:
            result["skipped_unknown_company"] += 1
            continue
        published = _published_at(filing)
        if published is None:
            result["skipped_bad_date"] += 1
            continue
        title = str(filing.get("title") or "").strip()
        category = str(filing.get("category") or "").strip()
        entity = str(filing.get("entity_name") or issuer.legal_name).strip()
        if not title:
            result["skipped_no_identity"] += 1
            continue
        headline = f"{entity}: {category} — {title}" if category else f"{entity}: {title}"
        summary = (
            f"Hecho relevante oficial (CNMV)"
            f"{f' · {category}' if category else ''}. "
            f"Nº de registro {filing['registration_number']}. "
            f"{ATTRIBUTION}. {FREE_NOTICE}."
        )
        try:
            with db.begin_nested():
                db.add(
                    NewsEvent(
                        tenant_id=tenant,
                        company_id=company.id,
                        date=published,
                        title=title[:500],
                        source=SOURCE,
                        url=str(filing["document_url"])[:1000],
                        summary=summary,
                        event_type=EVENT_TYPE,
                        materiality_score=0,
                        impact_direction="neutral",
                        affected_thesis=False,
                        affected_assumptions=[],
                        requires_update=False,
                        dedup_key=identity,
                        metadata_={
                            "connector": "cnmv",
                            "date_source": "source",
                            "source_headline": headline[:500],
                            "evidence_identity": identity,
                            "registration_number": str(filing["registration_number"]),
                            "nif": str(filing.get("nif") or ""),
                            "entity_name": entity,
                            "category": category or None,
                            "entity_url": filing.get("entity_url"),
                            "attribution": ATTRIBUTION,
                            "free_notice": FREE_NOTICE,
                            "provenance": "OFICIAL",
                            "assessment": {
                                "source_tier": "tier_primary",
                                "source_trust_score": 1.0,
                                "source_policy": "CNMV OIR primaria; cita fiel enlazada, sin reproducir el documento",
                                "model_route": "deterministic_cnmv_oir",
                            },
                        },
                    )
                )
                db.flush()
        except IntegrityError:
            # Carrera entre workers: el índice único (tenant, dedup_key)
            # ya guardó esta identidad; es duplicado, no error.
            result["skipped_known"] += 1
            known.add(identity)
            continue
        known.add(identity)
        result["saved"] += 1
    db.commit()
    return result
