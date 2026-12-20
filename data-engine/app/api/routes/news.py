import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import urlparse

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, desc, false, select
from sqlalchemy.orm import Load, Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models import Company, NewsEvent, Tenant
from app.schemas import ManualNewsRequest, ManualNewsResponse, NewsIngestRequest, NewsIngestResponse
from app.services.feed_ingestion_service import PRESS_WIRE_SOURCES
from app.services.news_headline_translation import (
    display_summary_translation,
    display_translation,
    original_headline,
    translate_headline,
    translate_summary,
)
from app.services.news_related_tickers import related_for_events
from app.services.news_relevance import (
    company_is_relevant,
    effective_materiality,
    effective_requires_update,
    headline_cites_alias_term,
    headline_cites_company,
    headline_other_listed_entity_only,
    headline_place_only,
    headline_sibling_class_only,
    headline_subsidiary_brand_only,
    is_generic_market_headline,
    is_promotional_noise,
    news_genre_tier,
    nonfinancial_noise_reason,
    vinculo_alias_term,
)
from app.services.news_service import (
    NewsService,
    is_position_change_headline,
    is_viewer_link_only,
    position_change_cluster_title,
)
from app.services.news_story_cluster import (
    StoryClusterIndex,
    StoryGroup,
    canonical_url_key,
    coverage_entry,
    event_signature,
    exact_key,
)
from app.services.public_headline_translation import translate_external_headline
from app.services.second_order_news_service import analyze_second_order
from app.services.source_hierarchy_service import classify_source
from app.services.spcx_news_identity import spcx_matches_listing
from app.services.ticker_news_lane import (
    _only_ticker_prefix_mention,
    _verified_aliases,
    fails_strict_name,
    is_analyst_action_headline,
    is_data_page_headline,
    is_law_firm_solicitation,
    is_stock_move_explainer,
)

logger = logging.getLogger(__name__)

router = APIRouter()

class ExternalHeadlineRequest(BaseModel):
    headline: str = Field(min_length=3, max_length=500)

@router.post("/translate-headline")
async def translate_external(payload: ExternalHeadlineRequest, db: Session = Depends(get_db)) -> dict:
    return await translate_external_headline(db, payload.headline)


# Techo de fecha del feed: una fila con fecha de publicacion futura (RSS con
# la zona horaria mal etiquetada, fecha programada) encabezaba el flujo
# cronologico hasta que llegaba su fecha, con un «hace -X» imposible. Se
# sirve cuando su fecha llega; 15 min de margen para relojes de la fuente.
_FUTURE_SKEW = timedelta(minutes=15)
_SCAN_CHUNK = 200
_SCAN_LIMIT = 2000
_SCAN_CHUNK_MIN = 32


# Páginas de cotización de Yahoo indexadas como si fueran noticias
# (caso HYMC 21-oct-2026). La barrera de presentación del frontend
# (lib/news-landing.ts) las filtraba DESPUÉS de paginar: una landing en
# la ventana pedida dejaba la página corta y, si caía en el evento
# extra (limit+1), el cliente concluía «no hay página siguiente» con
# histórico aún sin ver. El barrido las descarta aquí, con el mismo
# criterio estricto, para que el offset cuente solo noticias visibles
# (como el resto de descartes de _scan). Las filas no se borran.
_QUOTE_LANDING_URL = re.compile(
    r"^https?://([a-z-]+\.)*finance\.yahoo\.com/quote/", re.IGNORECASE
)
_QUOTE_LANDING_HEADLINE = re.compile(
    r"\([A-Z0-9.]+\)\s+Stock Price, News, Quote (&|and) History", re.IGNORECASE
)


def _is_quote_landing(event: NewsEvent) -> bool:
    url = (event.url or "").strip()
    if _QUOTE_LANDING_URL.match(url):
        return True
    return bool(_QUOTE_LANDING_HEADLINE.search(original_headline(event).strip()))


def _initial_chunk(limit: int, offset: int) -> int:
    """Primer chunk del barrido, dimensionado a la pagina pedida.

    La portada pide limit=11 (10 + 1 para saber si hay pagina siguiente),
    pero el barrido leia siempre chunks de 200 filas completas y procesaba
    las 200 (filtro off-topic, firma y clustering por fila) aunque la
    pagina se llenara con las primeras: ~18x el trabajo necesario en la
    pantalla mas lenta (Noticias, 3,4 s medidos el 14-dic-2026). El primer
    chunk cubre 3x las filas visibles buscadas (margen para descartes y
    absorciones de cobertura dentro de la ventana) y crece x2 hasta
    _SCAN_CHUNK si el carril descarta mucho, asi que el barrido profundo
    (macro/gobierno, offset alto) no multiplica consultas.
    """
    return min(_SCAN_CHUNK, max(_SCAN_CHUNK_MIN, (limit + offset) * 3))


# Clausulas fijas. Un parametro ligado jamas matchea el predicado de un
# indice parcial (0120 macro, 0125 gobierno), asi que el valor va en linea.
# No se interpola: cada carril es SQL estatico y un valor fuera de la lista
# lanza. Un assert no vale: python -O lo elimina.
_LANE_PREDICADOS = {
    "macro": sa.text("(news_events.metadata ->> 'news_lane') = 'macro'"),
    "gobierno": sa.text("(news_events.metadata ->> 'news_lane') = 'gobierno'"),
}
_NEWS_LANES_INDEXADOS = tuple(_LANE_PREDICADOS)


def _lane_predicado(lane: str):
    """Predicado de carril con el literal EN LINEA.

    Un parametro ligado jamas matchea el predicado de un indice parcial
    (0125), y la clave del ``->>`` tambien va en linea por el mismo motivo.
    ``lane`` solo elige una clausula constante; no entra en el SQL.
    """
    predicado = _LANE_PREDICADOS.get(lane)
    if predicado is None:
        raise ValueError(f"carril no indexado: {lane!r}")
    return predicado


def _public_news_predicate():
    """Noticias compartibles entre tenants: ingesta de fuentes públicas.

    ``NewsEvent`` es de un tenant porque la ingesta persistía una copia por
    workspace, pero el contenido de un feed público (RSS, GDELT, SEC) es el
    mismo para todos. El análisis manual sí es contenido del usuario: se
    marca ``metadata.public == false`` al crearlo y nunca se sirve a otro
    workspace. Las filas legacy sin marca se consideran públicas salvo que su
    ``source`` sea ``manual``.
    """
    marker = NewsEvent.metadata_["public"].as_string()
    # PostgreSQL JSONB devuelve «false» y SQLite (tests) «0» para el booleano.
    return sa.and_(
        sa.or_(marker.is_(None), marker.notin_(("false", "0"))),
        sa.or_(NewsEvent.source.is_(None), sa.func.lower(NewsEvent.source) != "manual"),
    )


def _is_off_topic(event: NewsEvent, company: Company | None) -> bool:
    """Gate de relevancia en lectura (auditoría 2026-12-14: noticias 3,5/10).

    La ingesta ya filtra, pero las filas heredadas seguían saliendo: NVDA
    con titulares de otras empresas y sensacionalistas repetidos, SAN con
    noticias ajenas. Una fila atribuida a una empresa solo se sirve si el
    titular la cita de verdad o el resumen la trata como protagonista, y
    nunca si es clickbait promocional, captación de bufete o ficha de
    datos. Excepciones con procedencia primaria: filings SEC/IR (titular
    genérico, vínculo por CIK/newsroom), titular generado por GerarAI,
    análisis manual del usuario y vínculo «sobre» por alias verificado en
    ingesta. Las filas no se borran; dejan de servirse como noticia suya.
    """
    metadata = event.metadata_ or {}
    # Identidad del ticker reutilizado antes que cualquier bypass de
    # procedencia: un filing del ETF anterior no entra en la ficha SpaceX.
    if company is not None:
        _spcx_date = event.date if metadata.get("date_source") == "source" else None
        if not spcx_matches_listing(
            company,
            f"{original_headline(event)} {event.summary or ''}",
            _spcx_date,
        ):
            return True
    if not metadata.get("headline_from_source", True):
        return False
    if metadata.get("connector") in ("sec", "ir"):
        return False
    # Filings heredados sin connector: la fuente primaria (SEC / sec.gov)
    # acredita el vínculo aunque el titular genérico no cite a la empresa.
    source = (event.source or "").strip().lower()
    if source in ("sec", "sec edgar", "edgar") or source.startswith("sec "):
        return False
    # Host real, no subcadena: «sec.gov» en un parámetro de una URL ajena
    # no acredita procedencia primaria ni salta el gate de relevancia.
    try:
        host = (urlparse(event.url or "").hostname or "").lower()
    except ValueError:
        # Un enlace antiguo ilegible no acredita un emisor ni debe
        # interrumpir la bandeja: aplicar el resto del filtro.
        host = ""
    if host == "sec.gov" or host.endswith(".sec.gov"):
        return False
    if (event.source or "").lower() == "manual" or metadata.get("public") is False:
        return False
    headline = original_headline(event)
    # Si el vínculo no es pertinente, no escanear el resumen entero en
    # los filtros editoriales. Las excepciones de fuente primaria siguen arriba;
    # un alias verificado solo acredita identidad, no evita el filtro de ruido.
    if company is not None and _fails_company_relevance(event, company, headline):
        return True
    if is_data_page_headline(headline) or is_law_firm_solicitation(headline, event.summary):
        return True
    if is_promotional_noise(headline=headline, text=event.summary or "", source=event.source):
        return True
    # Explicativo del movimiento / previa de resultados (UBER, auditoría
    # 2026-12-15): reescribe el hecho que ya cuenta la noticia real y era
    # la mitad del ruido de una ficha muy cubierta. Fuera del flujo; la
    # fila no se borra.
    if is_stock_move_explainer(headline):
        return True
    # Roundup genérico de mercado («Stock market today…», «stocks making
    # the biggest moves») que no cita a ESTA empresa en el titular: en su
    # ficha es ruido aunque el resumen la nombre tres veces de pasada en
    # una lista. Si el titular la cita, sigue como contexto.
    if (
        company is not None
        and is_generic_market_headline(headline)
        and not headline_cites_company(
            company.ticker, company.name, headline,
            aliases=_verified_aliases(company),
        )
    ):
        return True
    # Lifestyle/suceso/reseña sin señal financiera: fuera aunque cite a la
    # empresa o el vínculo sea «sobre» (reseña de videojuego en ficha MSFT,
    # suceso de cartera encabezando «Para ti»; auditoría 2026-12-15).
    if nonfinancial_noise_reason(headline=headline, summary=event.summary):
        return True
    return False


def _fails_company_relevance(event: NewsEvent, company: Company, headline: str) -> bool:
    if fails_strict_name(company, f"{event.title or ''} {event.summary or ''}"):
        return True
    if _only_ticker_prefix_mention(company, event.title or "", event.summary or ""):
        return True
    # Topónimo homónimo (BN/Brookfield, Wisconsin): el vínculo «sobre» de
    # ingesta no convierte la noticia local en noticia de la empresa.
    if headline_place_only(
        company.ticker, company.name, headline, aliases=_verified_aliases(company),
    ):
        return True
    # Clase hermana (BRK.A en BRK.B, GOOG/Class C en GOOGL): el vínculo
    # «sobre» por alias del emisor no convierte la noticia de la otra
    # cotización en noticia de esta ficha.
    if headline_sibling_class_only(company.ticker, company.name, headline):
        return True
    # Filial cotizada / preferentes de la filial (BEP/BPY en la ficha
    # de BN, re-test 2026-12-19): especifica otro valor del grupo y
    # nunca nombra a la matriz; el vínculo «sobre» por la marca
    # compartida no la convierte en noticia material de esta ficha.
    if headline_other_listed_entity_only(
        company.ticker, company.name, headline,
        aliases=_verified_aliases(company),
    ):
        return True
    # Marca filial/franquicia tangencial (BRK.B, auditoría 2026-12-17):
    # «Berkshire Hathaway HomeServices …» solo cita a la matriz como
    # prefijo de otra entidad y sin señal material es ruido local de la
    # franquicia, aunque el vínculo de ingesta sea «sobre» por ese alias.
    if headline_subsidiary_brand_only(
        company.ticker, company.name, headline, event.summary,
        aliases=_verified_aliases(company),
    ):
        return True
    # Vínculo «sobre» por alias: solo salta el gate si el término que
    # vinculó en ingesta se cita en el TITULAR. Si solo aparecía de
    # pasada en el resumen (Aston Martin etiquetada ONDS, auditoría
    # 2026-12-15), manda la relevancia normal con ese término como
    # alias: protagonista en el lead del resumen o fuera de la ficha.
    alias_term = vinculo_alias_term(event.metadata_ or {})
    if alias_term and headline_cites_alias_term(headline, alias_term):
        return False
    aliases = _verified_aliases(company)
    if alias_term and alias_term not in aliases:
        aliases = (*aliases, alias_term)
    return not company_is_relevant(
        company.ticker, company.name,
        headline=headline, summary=event.summary,
        aliases=aliases,
    )


def _ficha_editorial_source(event: NewsEvent) -> bool:
    """Ficha curada: fuentes primarias o medios reconocidos por dominio.

    La relevancia temática se comprueba aparte. No convertir el nombre
    libre del feed en un sello editorial, ni tratar un agregador como
    el medio. Las notas del propio usuario se conservan en su tenant.
    """
    metadata = event.metadata_ or {}
    if metadata.get("public") is False or (event.source or "").lower() == "manual":
        return True
    try:
        parsed = urlparse(event.url or "")
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        if metadata.get("connector") in ("sec", "ir"):
            return True
        # La jerarquía de evidencia también reconoce heurísticas de IR
        # en el path. Para esta vista, IR requiere su conector validado.
        return classify_source(url=event.url).key in {"tier_1_regulatory", "tier_4_reputable_media"}
    except ValueError:
        return False


def _effective_materiality(event: NewsEvent) -> float | None:
    """Materialidad servida con el tier/trust persistidos en ingesta:
    una fuente social/desconocida no pinta alta/crítica (ver
    news_relevance.effective_materiality)."""
    persisted = (event.metadata_ or {}).get("assessment") or {}
    return effective_materiality(
        event.materiality_score, headline=original_headline(event),
        summary=event.summary, source=event.source,
        source_tier=persisted.get("source_tier"),
        source_trust_score=persisted.get("source_trust_score"),
    )


def _served_requires_update(event: NewsEvent) -> bool:
    """requires_update coherente con la materialidad servida: una fila
    heredada opinión/lista/analista capada en lectura no abre revisión
    de tesis sin hecho (ver news_relevance.effective_requires_update)."""
    persisted = (event.metadata_ or {}).get("assessment") or {}
    return effective_requires_update(
        event.requires_update, _effective_materiality(event),
        headline=original_headline(event),
        source_tier=persisted.get("source_tier"),
        portfolio_weight=persisted.get("portfolio_weight"),
        source=event.source,
    )


def _promote_material_representative(group: StoryGroup, company_by_id: dict) -> None:
    """Representante de la historia por jerarquía, no solo por recencia.

    La misma historia sindicada llega como hecho y, horas o días
    después, reescrita como opinión/lista: el barrido cronológico
    dejaba la opinión de representante (su titular, su score capado y
    su requires_update) y el hecho quedaba escondido en coverage, en
    portada, ficha y «Para ti» (cartera+watchlist). Si una copia
    absorbida es de un género superior (hecho > rumor/analista >
    opinión/lista), pasa a representante y la opinión queda como
    cobertura declarada. Dentro del mismo género manda la recencia,
    como hasta ahora: una actualización posterior no se tapa con la
    copia vieja por tener más score. Solo se reordena la lectura; las
    filas no se tocan. La fecha servida pasa a ser la del hecho, así
    que la republicación tampoco rejuvenece la historia en el flujo
    cronológico."""
    if not group.members or len(group.coverage) != len(group.members):
        return

    def tier(event: NewsEvent) -> int:
        persisted = (event.metadata_ or {}).get("assessment") or {}
        return news_genre_tier(
            original_headline(event), persisted.get("source_tier"), event.source)

    rep_tier = tier(group.event)
    if rep_tier == 0:
        return
    candidates = []
    for member in group.members:
        event = member.event
        if event.company_id is not None and event.company_id not in company_by_id:
            continue
        if tier(event) < rep_tier:
            candidates.append(event)
    if not candidates:
        return
    def rank(event: NewsEvent) -> tuple:
        score = _effective_materiality(event)
        return (-tier(event), score if score is not None else -1, event.date, event.id or 0)

    best = max(candidates, key=rank)
    everyone = [group.event, *(member.event for member in group.members)]
    # Atribución de cada copia: la suya (miembro) o la de su fila; al
    # promover el hecho de otro ticker, la copia que era representante
    # no pierde el ticker al que atribuía la historia.
    company_of = {id(group.event): group.company}
    for member in group.members:
        company_of[id(member.event)] = (
            member.company
            or (company_by_id.get(member.event.company_id)
                if member.event.company_id is not None else None)
        )
    group.coverage = [
        coverage_entry(e, company_of.get(id(e)))
        for e in sorted(
            (e for e in everyone if e is not best),
            key=lambda e: (e.date, e.id or 0), reverse=True,
        )
    ]
    group.event = best
    group.company = company_by_id.get(best.company_id) if best.company_id is not None else None



def _cluster_served_fields(
    events: list[NewsEvent],
) -> tuple[float | None, str | None, bool, str | None]:
    """Materialidad/impacto/revisión/tipo DE LA HISTORIA agrupada, no
    de la copia que tocó de representante.

    El representante manda en titular, fecha, fuente y ticker (hecho
    sobre opinión, recencia dentro del género), pero sus cifras no
    pueden tapar a las copias absorbidas del mismo género: una historia
    con una copia 9/10 que abre revisión salía 5/10 sin revisión porque
    la republicación reciente puntuó menos, y un clúster de analistas
    con subidas y bajadas de precio objetivo pintaba el impacto de la
    primera nota como si fuera el del conjunto. Regla: solo contribuyen
    las copias del mejor género presente (la opinión absorbida no sube
    ni tiñe el hecho); materialidad = máxima efectiva de esas copias
    (ya capada por género/fuente en effective_materiality); impacto =
    «mixed» si conviven positivo y negativo, si no el signo presente;
    revisión = la de cualquier copia contribuyente; tipo = el
    específico compartido por las contribuyentes, o genérico si
    discrepan (ningún tipo único describe «Mixto · Demanda» cuando la
    otra copia era un dividendo)."""
    representative = events[0]
    if len(events) == 1:
        return (
            _effective_materiality(representative),
            representative.impact_direction,
            _served_requires_update(representative),
            representative.event_type,
        )

    def tier(event: NewsEvent) -> int:
        persisted = (event.metadata_ or {}).get("assessment") or {}
        return news_genre_tier(
            original_headline(event), persisted.get("source_tier"), event.source)

    best_tier = min(tier(event) for event in events)
    contributing = [event for event in events if tier(event) == best_tier]
    scores = [
        score for event in contributing
        if (score := _effective_materiality(event)) is not None
    ]
    materiality = max(scores) if scores else None
    directions = {
        event.impact_direction for event in contributing
        if event.impact_direction in ("positive", "negative", "mixed")
    }
    if "mixed" in directions or {"positive", "negative"} <= directions:
        impact = "mixed"
    elif directions:
        impact = next(iter(directions))
    else:
        impact = representative.impact_direction
    requires = any(_served_requires_update(event) for event in contributing)
    specific_types = {
        event.event_type for event in contributing
        if event.event_type and event.event_type not in ("general_news", "unknown")
    }
    event_type = (
        next(iter(specific_types)) if len(specific_types) == 1
        else "general_news"
    )
    return materiality, impact, requires, event_type


@router.post("/manual", response_model=ManualNewsResponse)
def manual_news(payload: ManualNewsRequest, db: Session = Depends(get_db)) -> ManualNewsResponse:
    return NewsService().analyze_manual_news(db, payload.text, payload.source, payload.url)


# RM-01 (auditoria maestra 2026-12-15): la importacion masiva estaba
# abierta a cualquier cuenta y publicaba entre tenants (is_public=True
# con fuente libre, p. ej. «manual_feed» o incluso «SEC»). Solo el
# propietario (GLOBAL_ALERT_OWNER_USER_ID, mismo par tenant+usuario que
# la moderacion) ingiere como fuente publica. Cualquier otra cuenta
# ingiere solo para su workspace: filas privadas, fuente forzada a
# «manual» (sin suplantar SEC/RSS) y tanda acotada.
_USER_INGEST_MAX_ITEMS = 20


def _is_owner(db: Session) -> bool:
    owner = str(get_settings().global_alert_owner_user_id or "").strip()
    if not owner or str(db.info.get("user_id") or "") != owner:
        return False
    tenant_id = db.info.get("tenant_id")
    tenant = (
        db.get(Tenant, tenant_id, execution_options={"include_all_tenants": True})
        if tenant_id is not None
        else None
    )
    return tenant is not None and tenant.external_id == owner


@router.post("/ingest", response_model=NewsIngestResponse)
def ingest_news(payload: NewsIngestRequest, db: Session = Depends(get_db)) -> NewsIngestResponse:
    if _is_owner(db):
        return NewsService().ingest_news_items(db, payload.items, payload.source)
    if len(payload.items) > _USER_INGEST_MAX_ITEMS:
        raise HTTPException(
            status_code=422,
            detail=f"La importación admite como máximo {_USER_INGEST_MAX_ITEMS} noticias por tanda.",
        )
    items = [item.model_copy(update={"source": "manual"}) for item in payload.items]
    return NewsService().ingest_news_items(db, items, "manual", is_public=False)


def _related_tickers_for_rows(db: Session, rows: list, clusters: dict) -> dict[int, list[dict]]:
    """Relacionados por evento visible. Nunca rompe el feed: ante un error se
    omite la tira (el dato es complementario)."""
    items: list[tuple[int, object, str]] = []
    published_dates = {}
    for item in rows:
        if isinstance(item[0], str) and item[0] == "cluster":
            continue  # titular 13F agrupado: boilerplate, sin tira
        if isinstance(item[0], str) and item[0] == "story":
            event, company = item[1].event, item[1].company
        else:
            event, company = item
        items.append((event.id, company, f"{original_headline(event)} {event.summary or ''}"))
        if (event.metadata_ or {}).get("date_source") == "source" and event.date is not None:
            published_dates[event.id] = event.date
    try:
        return related_for_events(db, items, published_dates=published_dates)
    except Exception:  # noqa: BLE001 - complemento: no tumba el feed
        logger.warning("related_tickers fallo; feed sin tira", exc_info=True)
        return {}


@router.get("")
def news_events(
    db: Session = Depends(get_db),
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    lane: Literal["empresa", "macro", "gobierno"] | None = None,
    ticker: Annotated[str | None, Query(max_length=20)] = None,
    tickers: Annotated[str | None, Query(max_length=1000)] = None,
    editorial_only: Annotated[bool, Query(description="Solo fuentes primarias/editoriales en la ficha con ticker")] = False,
) -> list[dict]:
    """Eventos por pagina (scroll infinito). ``lane`` filtra en SQL:
    ``empresa`` = atribuido a una empresa real; ``macro`` = carril macro GDELT;
    ``gobierno`` = fuentes oficiales (Fed, BCE, Casa Blanca...).
    ``ticker`` limita a los eventos de esa empresa (ficha de accion).
    Las filas etiquetadas con un ticker que no citan a la empresa se omiten.
    En portada (sin ``ticker``) la misma historia publicada por varios medios
    se agrupa en una fila (representante por jerarquía: hecho sobre
    opinión/lista republicada después): ``coverage_count``/``coverage`` declaran
    las fuentes absorbidas (regla determinista, ver news_story_cluster).
    ``tickers`` (csv, max 50) limita a esas empresas: carril «Para ti»
    (cartera + watchlist del usuario, que el cliente ya conoce)."""
    # Solo las columnas que el feed lee: sin load_only cada fila del barrido
    # traia la entidad completa (Company con sus JSON de factores/riesgos y
    # NewsEvent con affected_*/processed_at/dedup_key...) para descartar la
    # mayoria tras el clustering. Acceder a una columna fuera de la lista
    # dispararia un lazy-load por fila: la lista cubre ruta, clustering,
    # off-topic y related_tickers (id/ticker/name/currency).
    stmt = (
        select(NewsEvent, Company)
        .outerjoin(Company, NewsEvent.company_id == Company.id)
        .options(
            Load(NewsEvent).load_only(
                NewsEvent.id,
                NewsEvent.company_id,
                NewsEvent.date,
                NewsEvent.title,
                NewsEvent.source,
                NewsEvent.url,
                NewsEvent.summary,
                NewsEvent.event_type,
                NewsEvent.materiality_score,
                NewsEvent.impact_direction,
                NewsEvent.requires_update,
                NewsEvent.metadata_,
            ),
            Load(Company).load_only(
                Company.id,
                Company.ticker,
                Company.name,
                Company.currency,
            ),
        )
    )
    # Retired social stream: preserve stored rows but never serve them as news.
    retired_lane = NewsEvent.metadata_["news_lane"].as_string()
    stmt = stmt.where((retired_lane.is_(None)) | (retired_lane != "social"))
    stmt = stmt.where(NewsEvent.date <= datetime.now(UTC) + _FUTURE_SKEW)
    if ticker:
        stmt = stmt.where(Company.ticker == ticker.strip().upper())
    elif tickers:
        # Carril «Para ti»: el cliente manda los tickers de su cartera y
        # watchlist (los conoce él; el backend no tiene la watchlist). Lista
        # acotada y saneada; los eventos sin empresa (macro) no aplican.
        wanted = [
            token.strip().upper()
            for token in tickers.split(",")
            if 0 < len(token.strip()) <= 20 and token.strip().replace(".", "").isalnum()
        ][:50]
        stmt = stmt.where(Company.ticker.in_(wanted)) if wanted else stmt.where(false())
    if lane == "empresa":
        stmt = stmt.where(NewsEvent.company_id.is_not(None))
    elif lane == "gobierno":
        # Fuentes oficiales RSS, sin empresa.
        stmt = stmt.where(_lane_predicado("gobierno"))
    elif lane == "macro":
        stmt = stmt.where(_lane_predicado("macro"))
    def _scan(ordered_stmt: Select[NewsEvent, Company]) -> tuple[list, dict, list]:
        """Filas visibles (con clustering) de una consulta ordenada."""
        # Lectura: se ocultan filas etiquetadas con un ticker cuyo titular y resumen
        # no citan a la empresa (ticker pegado delante, nada mas). Criterio sin LLM;
        # las filas no se borran. El offset cuenta filas visibles.
        # Filas visibles en orden de barrido, incluidas las que el
        # offset saltará: una copia puente puede fundir dos grupos ya
        # visibles y hay que retirar el fundido de donde esté (página
        # o zona saltada) para que el offset cuente historias, no
        # duplicados ya agrupados. Se corta la página al final.
        visible: list = []
        merged_seen = 0
        scanned = 0
        # Agrupación de titulares 13F (boilerplate de MarketBeat y agregadores):
        # una fila visible por empresa y día con recuento, representada por el
        # primer evento del grupo, también en la ficha por ticker.
        clusters: dict[tuple, dict] = {}
        story_index = StoryClusterIndex()
        # Empresas vistas en el barrido: la promoción de representante
        # (hecho sobre opinión/lista) necesita la empresa de la copia
        # absorbida, que puede ser otro ticker de la misma historia.
        company_by_id: dict[int, Company] = {}
        # Paginacion keyset entre chunks: la consulta ordenada es siempre
        # (date DESC, id DESC), asi que seguir tras la ultima fila leida es
        # equivalente a OFFSET pero sin releer lo ya barrido (el peor caso
        # del carril gobierno/macro visitaba ~11.000 filas por ~2.000
        # barridas; medido en lab 217-273 ms -> ~40-60 ms). (date, id) es
        # unico por id, orden total deterministico.
        last_key = None
        chunk_size = _initial_chunk(limit, offset)
        while len(visible) < offset + limit and scanned < _SCAN_LIMIT:
            page_stmt = ordered_stmt
            if last_key is not None:
                page_stmt = ordered_stmt.where(
                    sa.tuple_(NewsEvent.date, NewsEvent.id) < sa.tuple_(*last_key)
                )
            chunk = db.execute(
                page_stmt.limit(min(chunk_size, _SCAN_LIMIT - scanned))
            ).all()
            if not chunk:
                break
            scanned += len(chunk)
            last_key = (chunk[-1][0].date, chunk[-1][0].id)
            for event, company in chunk:
                if company is not None and company.id is not None:
                    company_by_id[company.id] = company
                if ticker and editorial_only and not _ficha_editorial_source(event):
                    continue
                if _is_off_topic(event, company):
                    continue
                # Filas legacy sin contenido (titular y resumen = enlace del visor):
                # no se borran, no se muestran.
                if is_viewer_link_only(event.title, event.summary):
                    continue
                # Landing de cotización: no es una noticia y no ocupa
                # hueco de página (ver _is_quote_landing).
                if _is_quote_landing(event):
                    continue
                item = None
                # Dedup/agrupación también en la ficha por ticker
                # (auditoría 2026-12-14: NVDA repetía la misma historia
                # por varios medios sin agrupar; solo la portada
                # agrupaba). El spam de bufetes ya lo corta
                # _is_off_topic en todos los carriles.
                # Nota de prensa de agencia sin empresa detectada y fuera del
                # carril macro: anuncios de producto/lifestyle que inundaban
                # «Todas» (medido en prod 19-oct-2026: 24/30 de agencia,
                # 23/30 sin empresa). Solo portada; las filas no se borran y
                # cualquier evento con empresa detectada sigue entrando.
                if (
                    company is None
                    and (event.metadata_ or {}).get("news_lane") != "macro"
                    and (event.source or "") in PRESS_WIRE_SOURCES
                ):
                    continue
                headline = original_headline(event)
                # Boilerplate agrupable por empresa y día: movimientos 13F
                # y notas de analistas (precio objetivo/rating). En una
                # ficha muy cubierta (UBER: 281 filas) cada jornada de
                # resultados dejaba 5-10 notas casi idénticas seguidas;
                # ahora es una fila con recuento y la cobertura absorbida
                # visible (fuente/URL/titular), sin borrar ninguna fila.
                cluster_kind = None
                if is_position_change_headline(headline) and not ticker:
                    # Movimientos 13F: agrupados en portada/«Para ti»,
                    # pero en la ficha de la empresa cada movimiento es
                    # el dato que se viene a ver (quién compra/vende);
                    # agruparlos allí escondía el detalle tras un
                    # recuento (test_ficha_empresa_no_agrupa_movimientos_13f,
                    # rojo en main). Las notas de analistas sí se agrupan
                    # también en ficha: son ruido repetido, no el dato.
                    cluster_kind = "position"
                elif company is not None and is_analyst_action_headline(headline):
                    cluster_kind = "analyst"
                if cluster_kind is not None:
                    key = (cluster_kind, company.id if company else None, event.date.date())
                    cluster = clusters.get(key)
                    if cluster is None:
                        clusters[key] = {
                            "event": event, "company": company, "count": 1,
                            "kind": cluster_kind, "coverage": [],
                            "events": [event],
                        }
                        item = ("cluster", key)
                    else:
                        cluster["count"] += 1
                        cluster["events"].append(event)
                        cluster["coverage"].append(coverage_entry(event, company))
                elif (event.metadata_ or {}).get("news_lane") == "social":
                    # Conversación social sin verificar: nunca entra en los
                    # clústeres de historia ni en el recuento «N fuentes».
                    item = (event, company)
                else:
                    # Misma historia reescrita por otro medio (o traducida): se
                    # agrupa en la fila más reciente y queda como cobertura
                    # («N fuentes») en vez de repetirse en portada. La dedup
                    # literal queda absorbida por la firma (Jaccard 1.0).
                    sig = event_signature(event, company)
                    group = story_index.find(event, company, sig)
                    if group is not None:
                        # Absorber a través del índice: la identidad de la
                        # copia queda localizable para la siguiente. Si
                        # era puente entre grupos visibles, find ya los
                        # fundió: retirar el fundido de las visibles
                        # para no pintarlo duplicado ni contarlo en el
                        # offset, y seguir barriendo hasta llenar página.
                        story_index.absorb(group, event, sig, company)
                        if story_index.merged_count != merged_seen:
                            merged_seen = story_index.merged_count
                            visible = [
                                it for it in visible
                                if not (
                                    isinstance(it[0], str)
                                    and it[0] == "story"
                                    and it[1].merged
                                )
                            ]
                        continue
                    group = StoryGroup(
                        event=event,
                        company=company,
                        signature=sig,
                        text_key=exact_key(original_headline(event)),
                        url_key=canonical_url_key(event.url),
                    )
                    story_index.add(group)
                    item = ("story", group)
                if item is None:
                    continue
                visible.append(item)
            if len(chunk) < chunk_size:
                break
            # Carril con muchos descartes: crecer hasta el chunk clasico
            # para no convertir el barrido profundo en decenas de consultas.
            chunk_size = min(_SCAN_CHUNK, chunk_size * 2)
        # Jerarquía de representante antes de cortar la página: el
        # hecho manda sobre la opinión/lista que lo republicó después.
        for item in visible:
            if isinstance(item[0], str) and item[0] == "story":
                _promote_material_representative(item[1], company_by_id)
        return visible[offset:offset + limit], clusters, story_index.groups

    # Frescura (solo carril macro): el carril se refresca cada hora
    # (macro_news_refresh); un titular macro de más de 72 h ya no es contexto
    # actual y ensuciaba el carril. Solo lectura: las filas no se borran.
    fresh_stmt = stmt
    if lane == "macro":
        macro_cutoff = datetime.now(UTC) - timedelta(hours=72)
        fresh_stmt = stmt.where(NewsEvent.date >= macro_cutoff)
    ordered = fresh_stmt.order_by(desc(NewsEvent.date), desc(NewsEvent.id))
    rows, clusters, _story_groups = _scan(ordered)
    archive_fallback = False
    if lane == "macro" and offset == 0 and not rows:
        # Sin frescura (fuente caída; medido en prod 30-oct-2026: GDELT
        # inalcanzable >72h y carril a 0): en vez de un vacío mudo se sirve
        # el archivo reciente marcado como ``archive`` y con su fecha real
        # visible. La UI lo anuncia; nunca se finge frescura.
        archive_fallback = True
        rows, clusters, _story_groups = _scan(stmt.order_by(desc(NewsEvent.date), desc(NewsEvent.id)))

    # La ingesta pública se persiste como una copia por tenant (ver
    # workers/dramatiq_app.py: refresh_ticker_news_universe ->
    # persist_ticker_news_universe). Un workspace nuevo, o uno cuya copia
    # aún no ha llegado, veía «sin noticias» en la ficha aunque otro
    # workspace ya tuviera la misma noticia pública en /research/news.
    # Fallback de SOLO LECTURA cuando este tenant no tiene NINGUNA fila
    # visible en la página: se sirven las públicas de otros tenants. El
    # análisis manual (privado) queda fuera por _public_news_predicate.
    shared_news = False
    if not rows and db.info.get("tenant_id") is not None:
        # Solo se comparte cuando el tenant no tiene NINGUNA fila propia para
        # esta consulta: una página 2 vacía de un feed propio no debe
        # rellenarse con el feed de otro workspace. La sonda es barata y solo
        # se ejecuta tras un vacío.
        tenant_has_rows = db.scalar(stmt.with_only_columns(NewsEvent.id).limit(1)) is not None
        if not tenant_has_rows:
            public_stmt = stmt.where(_public_news_predicate())
            rows, clusters, _story_groups = _scan(
                # nosemgrep: gerarai-tenant-include-all-in-api -- lectura compartida de solo lectura, cerrada por los tests de #6247
                public_stmt.order_by(desc(NewsEvent.date), desc(NewsEvent.id)).execution_options(
                    include_all_tenants=True
                )
            )
            shared_news = bool(rows)
            if shared_news and lane == "macro":
                # La lectura entre tenants no aplicó el corte de frescura de 72 h:
                # se declara archivo, nunca frescura.
                archive_fallback = True

    # Orden cronológico estricto en todos los carriles (auditoría
    # 2026-12-15: la portada salía 14, 29, 37, 51, 39 min porque dentro
    # de la hora mandaba la materialidad y el «hace X min» dejaba de
    # bajar; el lector no podía fiarse de qué era lo último). La
    # materialidad se sigue pintando por fila, no ordena el flujo.
    # El barrido ya viene (date DESC, id DESC) y el representante de
    # cada historia es su hecho (o su copia más reciente dentro del
    # mismo género); se reordena igual de
    # forma explícita para que agrupar nunca rompa la cronología.
    def _chronological(item):
        if isinstance(item[0], str) and item[0] == "cluster":
            ev = clusters[item[1]]["event"]
        elif isinstance(item[0], str) and item[0] == "story":
            ev = item[1].event
        else:
            ev = item[0]
        return (ev.date, ev.id)
    rows = sorted(rows, key=_chronological, reverse=True)

    events = []
    related_by_event = _related_tickers_for_rows(db, rows, clusters)
    for item in rows:
        cluster_count = 0
        cluster_kind = None
        story_coverage: list[dict] = []
        cluster_events: list[NewsEvent] = []
        if isinstance(item[0], str) and item[0] == "cluster":
            cluster = clusters[item[1]]
            event, company = cluster["event"], cluster["company"]
            cluster_count = cluster["count"]
            cluster_kind = cluster.get("kind")
            # La cobertura absorbida se declara igual que en historias:
            # «N fuentes» con fuente/URL/titular de cada nota agrupada.
            story_coverage = cluster.get("coverage") or []
            cluster_events = cluster.get("events") or [event]
        elif isinstance(item[0], str) and item[0] == "story":
            group = item[1]
            event, company = group.event, group.company
            story_coverage = group.coverage
            cluster_events = [group.event, *(member.event for member in group.members)]
        else:
            event, company = item
            cluster_events = [event]
        clustered = cluster_count > 1
        # Solo lo persistido en ingesta (F314): recomputar por peticion
        # costaba una evaluacion por noticia y podia divergir de lo
        # persistido. Eventos legacy sin assessment persistido -> nulls
        # honestos (la UI los muestra como N/D).
        persisted = (event.metadata_ or {}).get("assessment") or {}
        # Legacy rows predate the ingestion solicitation filter. A deterministic
        # read projection marks recruitment noise without rewriting provenance.
        solicitation = is_law_firm_solicitation(original_headline(event), event.summary)
        (
            served_materiality, served_impact, served_requires,
            served_event_type,
        ) = _cluster_served_fields(cluster_events)
        materiality_reasons = persisted.get("materiality_reasons")
        if (
            len(cluster_events) > 1
            and served_materiality is not None
            and served_materiality != _effective_materiality(event)
        ):
            # La cifra servida es la de la historia agrupada: la razón
            # lo declara en vez de dejar las razones de una sola copia
            # explicando un score que no es el suyo.
            materiality_reasons = [
                *(materiality_reasons or []),
                f"cluster: materialidad de la historia agrupada "
                f"({len(cluster_events)} copias, mismo género) = {served_materiality:g}/10",
            ]
        events.append(
            {
                "id": event.id,
                "ticker": company.ticker if company else None,
                "date": event.date.isoformat(),
                "title": (
                    (
                        f"{cluster_count} notas de analistas"
                        + (f" sobre {company.ticker}" if company else "")
                    )
                    if clustered and cluster_kind == "analyst"
                    else position_change_cluster_title(
                        company.ticker if company else None, event.source, cluster_count
                    )
                    if clustered
                    else event.title
                ),
                "original_headline": original_headline(event),
                "headline_translation": display_translation(event),
                # Resumen/cuerpo ingerido con su traduccion cacheada (Nico:
                # traducir cada noticia desde la ficha y el feed).
                "summary": event.summary,
                "summary_translation": display_summary_translation(event),
                "source": event.source,
                "url": event.url,
                "event_type": "legal_solicitation" if solicitation else served_event_type,
                "materiality_score": 1 if solicitation else served_materiality,
                "impact_direction": served_impact,
                "requires_update": False if solicitation else served_requires,
                "date_source": (event.metadata_ or {}).get("date_source"),
                # False solo en titulares de display generados por GerarAI
                # (ausente en filas legacy = titular real de la fuente).
                "headline_from_source": (
                    False
                    if clustered
                    else (event.metadata_ or {}).get("headline_from_source", True)
                ),
                "cluster_count": cluster_count if clustered else None,
                # Misma historia en otros medios, agrupada (portada). La fila
                # representante es el hecho (o la copia más reciente del
                # mismo género); coverage lista fuente/URL absorbidas.
                "coverage_count": len(story_coverage) + 1 if story_coverage else None,
                "coverage": story_coverage or None,
                # Carril macro GDELT (#564): None en eventos de empresa.
                # True solo en el fallback de archivo del carril macro (sin
                # frescura): la UI anuncia «archivo» y nunca finge frescura.
                "archive": archive_fallback,
                # true = fila pública servida desde la copia de otro tenant
                # porque este workspace aún no tenía la suya.
                "shared": shared_news,
                "news_lane": (event.metadata_ or {}).get("news_lane"),
                "macro_theme": (event.metadata_ or {}).get("macro_theme"),
                "source_tier": persisted.get("source_tier"),
                "source_trust_score": persisted.get("source_trust_score"),
                "portfolio_weight": persisted.get("portfolio_weight"),
                "materiality_reasons": materiality_reasons,
                "source_policy": persisted.get("source_policy"),
                "model_route": persisted.get("model_route"),
                # Tira de tickers relacionados (solo evidencia explicita en el
                # texto) con ultimo cierre y variacion; ausente si no hay.
                "related_tickers": related_by_event.get(event.id) or None,
                # Por qué la noticia está en esta empresa cuando no cita el
                # ticker: {ticker, tipo: «sobre»|«relacionada», via}. Ausente
                # (None) en las vinculadas por ticker o por el feed de la empresa.
                "vinculo": (event.metadata_ or {}).get("vinculo"),
                # Otras empresas relacionadas (socio, competidor...) que el
                # esquema actual no puede vincular a la vez (una por noticia).
                "relacionadas": (event.metadata_ or {}).get("relacionadas"),
            }
        )
    return events


@router.get("/{event_id}/second-order")
def second_order_hypotheses(
    event_id: int,
    use_llm: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict:
    event = db.get(NewsEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Noticia no encontrada")
    return analyze_second_order(db, event, use_llm=use_llm)


@router.post("/{event_id}/translation")
async def translate_news_headline(event_id: int, db: Session = Depends(get_db)) -> dict:
    try:
        return await translate_headline(db, event_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Tenant context required") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="News event not found") from exc


@router.post("/{event_id}/translation/summary")
async def translate_news_summary(event_id: int, db: Session = Depends(get_db)) -> dict:
    try:
        return await translate_summary(db, event_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="Tenant context required") from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="News event not found") from exc
