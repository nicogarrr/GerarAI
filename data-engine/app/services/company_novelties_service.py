"""Top novedades de una empresa en una ventana fija (por defecto 14 dias).

Seleccion por evidencia/publicadores/recencia; presentacion cronologica
estricta (fecha descendente), criterio declarado en la UI.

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

Vigencia y relevancia (retest 2026-12-17: novedades de otra empresa y
backfill antiguo presentado como novedad): ``company_id`` + ``date`` en la
ventana NO bastan. La fila solo es novedad si (a) su fecha acredita
publicacion dentro de la ventana y (b) el texto trata de ESTA empresa con
el mismo gate de lectura del feed (``news.py::_is_off_topic``). Sin
procedencia de fecha se abstiene: ``date_source`` distinto de ``source``
(``ingested_at_fallback`` = fecha de ingesta de un item sin fecha, p. ej.
un backfill de 2006 ingerido hoy; ``gdelt_first_seen`` = primera deteccion)
nunca es novedad, y una fila legacy sin ``date_source`` solo vale si su
escritor fecha por construccion (filing SEC / registro oficial). Las filas
descartadas no se borran: siguen en el archivo de noticias, pero no se
presentan como novedad ni inflan el recuento de publicadores de una
historia legitima. El descarte se declara en
``descartadas_sin_vigencia`` / ``descartadas_ajenas``.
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
from app.services.news_relevance import (
    company_is_relevant,
    headline_cites_alias_term,
    headline_cites_company,
    headline_place_only,
    headline_sibling_class_only,
    is_generic_market_headline,
    is_promotional_noise,
    nonfinancial_noise_reason,
    vinculo_alias_term,
)
from app.services.news_story_cluster import (
    StoryClusterIndex,
    StoryGroup,
    _normalized_source,
    best_text,
    event_signature,
    exact_key,
)
from app.services.spcx_news_identity import spcx_matches_listing
from app.services.ticker_news_lane import (
    _only_ticker_prefix_mention,
    _verified_aliases,
    fails_strict_name,
    is_data_page_headline,
    is_law_firm_solicitation,
    is_stock_move_explainer,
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


# Conectores cuyo vinculo con la empresa es por identidad (CIK, newsroom del
# emisor, registro oficial), no por cita en el texto: su titular puede ser
# generico («8-K presentado ante la SEC») y aun asi es de esta empresa.
_PRIMARY_CONNECTORS = frozenset({"sec", "ir", "cnmv", "subtel"})
# Escritores directos que fechan por construccion (fecha de filing SEC /
# fecha-hora oficial de registro) y no siempre dejan ``date_source``:
# form144_news, schedule13dg_news, subtel_news. El IR no entra: sin
# ``date_source=source`` su fecha puede ser la de rastreo de la pagina.
_DATE_PROVEN_CONNECTORS = frozenset({"sec", "cnmv", "subtel"})


def _metadata(event: NewsEvent) -> dict[str, Any]:
    metadata = event.metadata_
    return metadata if isinstance(metadata, dict) else {}


def _connector(event: NewsEvent) -> str:
    return str(_metadata(event).get("connector") or "").strip().lower()


def _primary_provenance(event: NewsEvent) -> bool:
    """Vinculo por identidad primaria, no por cita en el titular."""
    if _connector(event) in _PRIMARY_CONNECTORS:
        return True
    source = (event.source or "").strip().lower()
    if source in ("sec", "sec edgar", "edgar") or source.startswith("sec "):
        return True
    return is_primary(event.url, event.sec_filing_identity)


def date_proves_publication(event: NewsEvent) -> bool:
    """True si ``event.date`` acredita fecha de publicacion (vigencia).

    ``date_source=source`` es la unica etiqueta que lo acredita; cualquier
    otra (ingesta, primera deteccion, desconocida) se abstiene aunque la
    fecha caiga en la ventana: es asi como un backfill antiguo sin fecha
    de fuente nacia «hoy» (``date=published_at or now`` en la ingesta).
    Sin etiqueta (legacy) solo valen los escritores que fechan por
    construccion; el resto no puede afirmar vigencia y no es novedad.
    """
    date_source = _metadata(event).get("date_source")
    if date_source == "source":
        return True
    if date_source:
        return False
    if _connector(event) in _DATE_PROVEN_CONNECTORS:
        return True
    return is_primary(event.url, event.sec_filing_identity)


def is_company_novelty(event: NewsEvent, company: Company, headline: str) -> bool:
    """True si el texto trata de ESTA empresa (gate de lectura del feed).

    Espejo de ``news.py::_is_off_topic`` para la ficha: la ingesta ya
    filtra, pero las filas heredadas mal vinculadas seguian saliendo como
    novedad de otra empresa porque este servicio solo miraba
    ``company_id``. Excepciones por procedencia primaria y por titular
    generado por GerarAI; el analisis manual/privado del usuario no es
    una novedad externa y no entra.
    """
    metadata = _metadata(event)
    if (event.source or "").strip().lower() == "manual" or metadata.get("public") is False:
        return False
    # Identidad del ticker reutilizado antes que la procedencia primaria:
    # un filing SEC del ETF anterior no es novedad de SpaceX (ni al reves).
    source_date = event.date if metadata.get("date_source") == "source" else None
    if not spcx_matches_listing(
        company, f"{headline} {event.summary or ''}", source_date
    ):
        return False
    if _primary_provenance(event):
        return True
    if not metadata.get("headline_from_source", True):
        return True
    if is_data_page_headline(headline) or is_law_firm_solicitation(headline, event.summary):
        return False
    if is_promotional_noise(headline=headline, text=event.summary or "", source=event.source):
        return False
    if is_stock_move_explainer(headline):
        return False
    aliases = _verified_aliases(company)
    if is_generic_market_headline(headline) and not headline_cites_company(
        company.ticker, company.name, headline, aliases=aliases,
    ):
        return False
    if nonfinancial_noise_reason(headline=headline, summary=event.summary):
        return False
    if fails_strict_name(company, f"{event.title or ''} {event.summary or ''}"):
        return False
    if _only_ticker_prefix_mention(company, event.title or "", event.summary or ""):
        return False
    if headline_place_only(company.ticker, company.name, headline, aliases=aliases):
        return False
    # Clase hermana (BRK.A en BRK.B, GOOG/Class C en GOOGL): tampoco es
    # novedad de esta cotización aunque el alias del emisor la vinculara.
    if headline_sibling_class_only(company.ticker, company.name, headline):
        return False
    alias_term = vinculo_alias_term(metadata)
    if alias_term and headline_cites_alias_term(headline, alias_term):
        return True
    if alias_term and alias_term not in aliases:
        aliases = (*aliases, alias_term)
    return company_is_relevant(
        company.ticker, company.name,
        headline=headline, summary=event.summary,
        aliases=aliases,
    )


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
    discarded_stale = 0
    discarded_off_topic = 0
    for event in rows:
        headline = original_headline(event)
        if not headline.strip():
            continue
        # Vigencia antes que relevancia y antes de agrupar: una fila sin
        # fecha de publicacion acreditada o ajena a la empresa no es
        # novedad ni cobertura de una historia legitima.
        if not date_proves_publication(event):
            discarded_stale += 1
            continue
        if not is_company_novelty(event, company, headline):
            discarded_off_topic += 1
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
            index.absorb(group, event, sig)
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
    # Seleccion y presentacion son dos ordenes distintos y ambos se
    # declaran (retest 2026-12-17: las fechas subian y bajaban sin
    # criterio visible). Se SELECCIONAN las TOP_N historias por nivel
    # de evidencia, publicadores y recencia --un filing confirmado de
    # hace 10 dias no lo expulsa una nota suelta de hoy-- y se
    # PRESENTAN en orden cronologico estricto, como el resto de listas
    # de noticias: la primera fila es siempre la mas reciente de las
    # seleccionadas y el lector puede fiarse de que es lo ultimo.
    items.sort(key=lambda i: (_EVIDENCE_RANK[i["evidencia"]], -i["n_publicadores"], _neg_ts(i["fecha"]), -i["id"]))
    top = sorted(items[:TOP_N], key=lambda i: (_neg_ts(i["fecha"]), -i["id"]))
    result: dict[str, Any] = {
        "ticker": company.ticker,
        "desde": since.isoformat(),
        "hasta": now.isoformat(),
        "dias": days,
        "total_historias": len(items),
        "items": top,
        "parcial": truncated,
        "descartadas_sin_vigencia": discarded_stale,
        "descartadas_ajenas": discarded_off_topic,
    }
    if not top:
        # Abstencion declarada: habia filas en la ventana pero ninguna
        # acredita ser novedad de esta empresa; no se afirma que no haya
        # noticias guardadas ni que no haya pasado nada.
        result["motivo_nd"] = (
            "sin_novedades_verificadas_en_la_ventana"
            if discarded_stale or discarded_off_topic
            else "sin_noticias_guardadas_en_la_ventana"
        )
    return result


def _neg_ts(iso: str) -> float:
    return -datetime.fromisoformat(iso).timestamp()
