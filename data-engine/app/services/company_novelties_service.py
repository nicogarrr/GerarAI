"""Top novedades de una empresa en una ventana fija (por defecto 14 dias).

Solo lee lo ya guardado (NewsEvent) y no llama a ninguna red ni a ningun LLM.
Cada item lleva un nivel de evidencia calculado por regla, nunca por modelo:

- ``confirmado``: algun evento de la historia viene de una fuente primaria
  (sec.gov, fcc.gov, itu.int, host exacto o subdominio, o fila con
  identidad de filing SEC; el IR del emisor no cuenta hasta poder comparar con el
  dominio guardado del emisor).
- ``reportado``: sin fuente primaria, pero 2 o mas publicadores distintos
  cuentan la misma historia (agrupacion de ``news_story_cluster``).
- ``solo_reportado``: un unico publicador.

Limites declarados: la independencia entre publicadores se mide por dominio
(o nombre de fuente si no hay URL); un medio que reescribe a otro con otro
dominio cuenta como dos. Una nota de prensa de empresa distribuida por una
agencia (Business Wire...) NO cuenta como primaria: solo lo es si llega del
dominio del propio regulador/emisor.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.source_urls import linkable_source_url
from app.core.tenancy import tenant_filters
from app.models import Company, NewsEvent
from app.services.news_headline_translation import original_headline
from app.services.news_story_cluster import (
    StoryClusterIndex,
    StoryGroup,
    _normalized_source,
    absorb,
    best_text,
    event_signature,
    exact_key,
)

DEFAULT_DAYS = 14
MAX_DAYS = 30
TOP_N = 10
# Tope de filas leidas: ASTS tiene 157 en 15 dias; 600 cubre 30 dias con holgura.
SCAN_LIMIT = 600

PRIMARY_HOST_SUFFIXES = ("sec.gov", "fcc.gov", "itu.int")
# Agregadores: su URL es siempre el mismo dominio (medido en ASTS, 21-nov..5-dic:
# 116 de 157 eventos en news.google.com), asi que el publicador es el campo
# ``source`` (el medio real), no el dominio.
AGGREGATOR_HOSTS = ("news.google.com", "google.com")

EVIDENCE_CONFIRMED = "confirmado"
EVIDENCE_REPORTED = "reportado"
EVIDENCE_SINGLE = "solo_reportado"
_EVIDENCE_RANK = {EVIDENCE_CONFIRMED: 0, EVIDENCE_REPORTED: 1, EVIDENCE_SINGLE: 2}


def _host(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in {"http", "https"} or parts.username or parts.password:
            return None
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    return host.removeprefix("www.") or None


def is_primary(url: str | None, sec_filing_identity: str | None = None) -> bool:
    """Fuente primaria por dominio exacto (o subdominio) o por identidad de filing."""
    if sec_filing_identity:
        return True
    host = _host(url)
    if not host:
        return False
    return any(host == s or host.endswith("." + s) for s in PRIMARY_HOST_SUFFIXES)


def _https_link(url: str | None) -> str | None:
    link = linkable_source_url(url)
    return link if link and link.lower().startswith("https://") and _host(link) else None


def _is_aggregator(host: str) -> bool:
    return any(host == a or host.endswith("." + a) for a in AGGREGATOR_HOSTS)


def _publisher_key(source: str, url: str | None) -> str:
    host = _host(url)
    if host and not _is_aggregator(host):
        labels = host.split(".")
        return ".".join(labels[-2:]) if len(labels) >= 2 else host
    return "src:" + _normalized_source(source or "")


def classify_evidence(members: list[dict[str, Any]]) -> str:
    """members: [{source, url, primary}] de todos los eventos de una historia."""
    if any(m["primary"] for m in members):
        return EVIDENCE_CONFIRMED
    publishers = {_publisher_key(m["source"], m["url"]) for m in members}
    publishers.discard("src:")
    return EVIDENCE_REPORTED if len(publishers) >= 2 else EVIDENCE_SINGLE


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def novelties(
    db: Session, company: Company, *, days: int = DEFAULT_DAYS, now: datetime | None = None,
) -> dict[str, Any]:
    now = _aware(now or datetime.now(UTC))
    since = now - timedelta(days=days)
    rows = (
        db.execute(
            select(NewsEvent)
            .where(
                NewsEvent.company_id == company.id,
                NewsEvent.date >= since,
                NewsEvent.date <= now,
                *tenant_filters(db, NewsEvent),
            )
            .order_by(NewsEvent.date.desc(), NewsEvent.id.desc())
            .limit(SCAN_LIMIT + 1)
        )
        .scalars()
        .all()
    )
    truncated = len(rows) > SCAN_LIMIT
    rows = rows[:SCAN_LIMIT]
    index = StoryClusterIndex()
    members: dict[int, list[dict[str, Any]]] = {}
    for event in rows:
        if not original_headline(event).strip():
            continue
        sig = event_signature(event, company)
        group = index.find(event, company, sig)
        member = {
            "source": event.source,
            "url": event.url,
            "primary": is_primary(event.url, event.sec_filing_identity),
            "event": event,
        }
        if group is None:
            group = StoryGroup(event=event, company=company, signature=sig, text_key=exact_key(best_text(event)))
            idx = index.add(group)
            members[idx] = [member]
        else:
            idx = index.groups.index(group)
            absorb(group, event)
            members[idx].append(member)
    items = []
    for idx, group in enumerate(index.groups):
        ms = members[idx]
        evidence = classify_evidence(ms)
        # Keep the headline, publisher, date and link together. A primary
        # document in the cluster does not verify a secondary headline.
        primary = [m for m in ms if m["primary"]]
        selected = next((m for m in primary if _https_link(m["url"])), primary[0] if primary else None)
        rep = selected["event"] if selected else group.event
        link = _https_link(rep.url)
        if selected and not is_primary(link):
            # Identity establishes the SEC origin, not the destination of an
            # unrelated legacy link. Never attach that link to a source badge.
            link = None
        items.append(
            {
                "id": rep.id,
                "titulo": original_headline(rep),
                "fecha": _aware(rep.date).isoformat(),
                "evidencia": evidence,
                "fuente": rep.source,
                "url": link,
                "fuente_regulatoria": selected is not None,
                "n_publicadores": len({_publisher_key(m["source"], m["url"]) for m in ms} - {"src:"}),
                "n_eventos": len(ms),
            }
        )
    items.sort(key=lambda i: (_EVIDENCE_RANK[i["evidencia"]], -i["n_publicadores"], _neg_ts(i["fecha"]), -i["id"]))
    top = items[:TOP_N]
    result: dict[str, Any] = {
        "ticker": company.ticker,
        "desde": since.isoformat(),
        "hasta": now.isoformat(),
        "dias": days,
        "total_historias": len(items),
        "items": top,
        "parcial": truncated,
    }
    if not top:
        result["motivo_nd"] = "sin_noticias_guardadas_en_la_ventana"
    return result


def _neg_ts(iso: str) -> float:
    return -datetime.fromisoformat(iso).timestamp()
