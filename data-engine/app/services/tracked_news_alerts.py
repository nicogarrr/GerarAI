"""Dated sourced article alerts for tenant-held and watched companies.

An article mentioning a company is not proof that its headline is true or that
it caused a price move. The alert is a pointer to a source for user review.
"""
from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import and_, desc, func, select, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.i18n import generation_language
from app.core.local_date import local_today
from app.models import AlertAnalysis, Company, NewsEvent, Position, ResearchAlert, WatchItem
from app.services.date_format import readable_date
from app.services.news_relevance import (
    distinctive_terms,
    is_promotional_noise,
    opinion_list_rumor_reason,
)
from app.services.notification_service import NotificationService
from app.services.ticker_news_lane import VERIFIED_ALIASES

VERSION = "tracked-news-v1"
MAX_AGE = timedelta(hours=48)
COOLDOWN = timedelta(hours=6)
# Deterministic title-only gate, not the potentially LLM-augmented materiality
# score or an inferred causal claim. Multilingual terms include ITU spectrum
# filings as an area of interest, not as an assertion of official approval.
EVENT_TERMS = re.compile(
    r"\b(?:filing|filed|register(?:ed|s)?|registration|sec|fda|fcc|itu|spectrum|"
    r"earnings|guidance|results|merger|acquisition|contract|award|launch|"
    r"bankruptcy|default|offering|dilution|recall|investigation|approval|"
    r"presenta(?:do|ción)?|registro|espectro|resultados|contrato|"
    r"adquisición|fusión|quiebra|investigación|aprobación)\b",
    re.IGNORECASE,
)


def _valid_source_url(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    try:
        parsed = urlsplit(url.strip())
        if parsed.scheme.lower() not in ("https", "http") or not parsed.hostname or parsed.username or parsed.password:
            return None
    except ValueError:
        return None
    return url.strip()


def _headline_cites(company: Company, headline: str) -> bool:
    # Mismo criterio distintivo que el feed/triaje (news_relevance): una
    # palabra genérica del nombre («Banco» en Banco Santander) no cita a la
    # empresa; «Banco de España anuncia un filing» no puede alertar de SAN.
    # El ticker como sujeto («ASTS presenta resultados») sí cita: aquí el
    # titular es el original de la fuente, no la etiqueta que pega el feed.
    ticker = (company.ticker or "").upper()
    terms = [ticker, *distinctive_terms(ticker, company.name, VERIFIED_ALIASES.get(ticker, ()))]
    return any(re.search(rf"(?<![\w]){re.escape(t)}(?![\w])", headline, flags=re.IGNORECASE) for t in terms if t)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _copy(language: str, ticker: str, headline: str, source: str, day: str, gdelt: bool) -> tuple[str, str]:
    """(titulo, mensaje) del aviso en el idioma guardado del usuario; espanol por defecto."""
    # Fecha legible («3 nov 2026» / «Nov 3, 2026»): ISO crudo en un aviso es un bug (auditoría F1).
    day = readable_date(day, language)
    # La salvedad de la fecha de GDELT solo aplica a noticias detectadas por
    # GDELT: en un aviso de RSS/IR/SEC hablar de «la fecha de GDELT» era un
    # dato inventado sobre la procedencia (la fuente fechó el artículo).
    if language == "en":
        date_phrase = f"detected by GDELT on {day}" if gdelt else f"dated {day} by {source}"
        caveat = ("the GDELT date is not the publication date and "
                  if gdelt else "")
        return (f"News about {ticker}: {headline}"[:300],
                f"Article from {source}, {date_phrase}: {headline}. "
                f"Check the source; {caveat}the headline alone does not confirm the facts.")
    date_phrase = f"detectada por GDELT el {day}" if gdelt else f"fechada el {day} por {source}"
    caveat = ("la fecha de GDELT no es la fecha de publicación y "
              if gdelt else "")
    return (f"Noticia sobre {ticker}: {headline}"[:300],
            f"Artículo de {source}, {date_phrase}: {headline}. "
            f"Revisa la fuente; {caveat}el titular no confirma por sí solo los hechos.")


def _fingerprint(tenant_id: int, company_id: int, url: str) -> str:
    # Avoid mutable NewsEvent ID as dedup key: same URL can be re-ingested.
    return hashlib.sha256(f"{VERSION}|{tenant_id}|{company_id}|{url}".encode()).hexdigest()


def evaluate(db: Session, *, now: datetime | None = None, limit: int = 500) -> dict:
    """Only article links with reliable publication dates; tenant-isolated idempotent outbox."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        raise ValueError("Tenant context required")
    # Idioma guardado del usuario (Ajustes); sin preferencia, espanol como siempre.
    language = generation_language(db)
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        raise ValueError("Timezone-aware now required")
    held = set(
        db.scalars(
            select(Position.company_id).where(
                Position.quantity > 0,
                Position.tenant_id == tenant_id,
            )
        ).all()
    )
    symbols = {
        symbol.upper()
        for symbol in db.scalars(
            select(WatchItem.symbol).where(WatchItem.tenant_id == tenant_id)
        ).all()
        if symbol
    }
    watched = set(db.scalars(select(Company.id).where(Company.ticker.in_(symbols))).all()) if symbols else set()
    tracked = held | watched
    stats = {"eligible_companies": len(tracked), "examined": 0, "created": 0,
             "duplicates": 0, "cooldown_skips": 0, "unverified_skips": 0}
    if not tracked:
        return stats
    since = now - MAX_AGE
    # SQL filters cheap provenance before each bounded page. Keyset scans
    # across pages, so 500 old ineligible rows cannot starve new filings.
    # Preserve date ordering for per-ticker cooldown decisions.
    eligible = and_(
        NewsEvent.tenant_id == tenant_id,
        NewsEvent.company_id.in_(tracked),
        NewsEvent.date >= since,
        NewsEvent.date <= now,
        NewsEvent.url.is_not(None),
        NewsEvent.metadata_["connector"].as_string().in_(("gdelt", "rss", "ir", "sec", "cnmv")),
        NewsEvent.metadata_["date_source"].as_string().in_(("source", "gdelt_first_seen")),
        NewsEvent.metadata_["source_headline"].as_string().is_not(None),
    )
    companies = {c.id: c for c in db.scalars(select(Company).where(Company.id.in_(tracked))).all()}
    from app.services.alert_analysis_service import VERSION as ANALYSIS_VERSION

    cursor = None
    while True:
        query = select(NewsEvent).where(eligible)
        if cursor is not None:
            query = query.where(tuple_(NewsEvent.date, NewsEvent.id) > cursor)
        candidates = db.scalars(query.order_by(NewsEvent.date, NewsEvent.id).limit(limit)).all()
        if not candidates:
            break
        # Alertas ya emitidas de esta página en UNA consulta (fingerprint es
        # único por tenant: uq_research_alert_fingerprint) y, de ellas, las que
        # ya tienen su análisis. Antes eran tres consultas por noticia ya
        # avisada (alerta previa + evento + análisis dentro de queue_analysis)
        # en cada pasada de 15 min sobre la ventana de 48 h.
        page_urls = [(event.company_id, _valid_source_url(event.url)) for event in candidates]
        page_fps = {
            _fingerprint(tenant_id, company_id, url)
            for company_id, url in page_urls
            if company_id is not None and url
        }
        prior_by_fp = {
            alert.fingerprint: alert
            for alert in db.scalars(select(ResearchAlert).where(
                ResearchAlert.tenant_id == tenant_id, ResearchAlert.fingerprint.in_(page_fps),
            )).all()
        } if page_fps else {}
        analysed_ids = set(db.scalars(select(AlertAnalysis.alert_id).where(
            AlertAnalysis.tenant_id == tenant_id,
            AlertAnalysis.alert_id.in_([alert.id for alert in prior_by_fp.values()]),
            AlertAnalysis.version == ANALYSIS_VERSION,
        )).all()) if prior_by_fp else set()
        # Dedup cruzado (misma noticia avisada por otra via) precargado por
        # pagina: una consulta para TODAS las companias en vez de una por
        # candidata (con sus db.get de NewsEvent a continuacion).
        from app.services.news_identity import prefetch_news_alert_dedup

        alert_dedup = prefetch_news_alert_dedup(
            db, {event.company_id for event in candidates}, now
        )
        # Cooldown por compania precargado por pagina: una consulta con la
        # MISMA ordenacion (last_triggered_at DESC; mismo dialecto, misma
        # lectura de NULLs) via funcion ventana, en vez de un SELECT por
        # candidata superviviente.
        page_company_ids = {event.company_id for event in candidates if event.company_id is not None}
        if page_company_ids:
            rn = func.row_number().over(
                partition_by=ResearchAlert.company_id,
                order_by=desc(ResearchAlert.last_triggered_at),
            ).label("rn")
            sub = select(ResearchAlert.id.label("aid"), rn).where(
                ResearchAlert.tenant_id == tenant_id,
                ResearchAlert.company_id.in_(page_company_ids),
                ResearchAlert.alert_type == "tracked_news",
            ).subquery()
            recent_by_company = {
                alert.company_id: alert
                for alert in db.scalars(
                    select(ResearchAlert).where(
                        ResearchAlert.id.in_(select(sub.c.aid).where(sub.c.rn == 1))
                    )
                ).all()
            }
        else:
            recent_by_company = {}
        for event in candidates:
            stats["examined"] += 1
            url = _valid_source_url(event.url)
            published = _aware(event.date)
            # GDELT `seendate` is first-seen, not the publisher's publication
            # date. Both are usable recency evidence, but NEVER conflate them.
            provenance = event.metadata_ or {}
            date_source = provenance.get("date_source")
            # Old GDELT rows say `source` even though seendate is first-seen,
            # not publication. The fallback marker remains ineligible.
            if provenance.get("connector") == "gdelt" and date_source == "source":
                date_source = "gdelt_first_seen"
            # Only trusted ingestion connectors, not arbitrary manual inputs.
            # CNMV OIR es filing primario del propio emisor (identidad por
            # NIF verificada en la ingesta): no se le exige el gate de
            # términos/titular pensado para artículos que mencionan un ticker.
            is_cnmv = provenance.get("connector") == "cnmv"
            if (not url or not (event.source or "").strip() or
                    provenance.get("connector") not in {"gdelt", "rss", "ir", "sec", "cnmv"} or
                    date_source not in {"source", "gdelt_first_seen"} or
                    published < since or published > now or not isinstance(provenance.get("source_headline"), str) or
                    (not is_cnmv and not EVENT_TERMS.search(provenance["source_headline"]))):
                stats["unverified_skips"] += 1
                continue
            company = companies.get(event.company_id)
            if company is None:
                continue
            # Noticias ya ingestadas ligadas al ticker del feed sin citar a la empresa
            # (p. ej. un titular de Novo bajo NVDA): no generan alerta.
            if not is_cnmv and not _headline_cites(company, provenance["source_headline"]):
                stats["unverified_skips"] += 1
                continue
            # Clickbait promocional no crea alerta aunque cite a la empresa y
            # traiga término de evento («ASTS earnings: is it a buy now?»):
            # el feed y el triaje ya lo ocultan; crearlo solo inflaba las
            # abiertas invisibles. Fuentes primarias (SEC/IR/CNMV) exentas,
            # como en el gate de relevancia del feed.
            if provenance.get("connector") not in {"sec", "ir", "cnmv"} and is_promotional_noise(
                headline=provenance["source_headline"],
                text=event.summary or "",
                source=event.source,
            ):
                stats["unverified_skips"] += 1
                continue
            # Opinión/lista tampoco crea aviso (auditoría 2026-12-16):
            # cada artículo editorial sobre una empresa en cartera era
            # un hecho abierto «medium» más en el backlog. El rumor sí
            # avisa como puntero a la fuente (severity medium, nunca
            # crítica: eso lo capa el triaje), porque puede confirmarse.
            genre = opinion_list_rumor_reason(provenance["source_headline"])
            if (
                provenance.get("connector") not in {"sec", "ir", "cnmv"}
                and genre is not None and genre[0] in ("opinion", "list")
            ):
                stats["unverified_skips"] += 1
                continue
            fp = _fingerprint(tenant_id, company.id, url)
            prior_alert = prior_by_fp.get(fp)
            if prior_alert is not None:
                # A past queue_analysis commit may have failed after alert commit.
                # Repair on the next gated evaluation, without redispatching it.
                # Con su análisis ya creado, queue_analysis no escribe nada (lo
                # devuelve o descarta el evento): se ahorra la llamada.
                already_analysed = (
                    prior_alert.id in analysed_ids
                    and prior_alert.alert_type == "tracked_news"
                    and prior_alert.tenant_id == tenant_id
                )
                if not already_analysed:
                    from app.services.alert_analysis_service import queue_analysis

                    try:
                        queue_analysis(db, prior_alert)
                    except Exception:
                        db.rollback()
                stats["duplicates"] += 1
                continue
            from app.services.news_identity import equivalent_news_alert

            if equivalent_news_alert(
                db, company_id=company.id, url=url, title=event.title, now=now,
                _prefetched=alert_dedup,
            ) is not None:
                # La misma noticia ya avisó por otra vía (revisión de tesis o regla news).
                stats["duplicates"] += 1
                continue
            recent = recent_by_company.get(company.id)
            if recent is not None:
                last_triggered = _aware(recent.last_triggered_at or recent.created_at)
                # Cooldown-suppressed backlog cannot burst out six hours later.
                # A later alert only covers articles published after the last
                # notification, never previously skipped articles from that batch.
                if last_triggered > now - COOLDOWN or published <= last_triggered:
                    stats["cooldown_skips"] += 1
                    continue
            membership = [kind for kind, match in (("cartera", company.id in held), ("watchlist", company.id in watched)) if match]
            headline = provenance["source_headline"].strip()
            source_label = "detectada por GDELT" if date_source == "gdelt_first_seen" else "fechada por la fuente"
            title, message = _copy(language, company.ticker, headline, str(event.source),
                                   local_today(published).isoformat(), date_source == "gdelt_first_seen")
            alert = ResearchAlert(
                tenant_id=tenant_id, company_id=company.id, severity="medium", status="open",
                alert_type="tracked_news", title=title,
                message=message,
                fingerprint=fp, channels=["in_app"], last_triggered_at=now,
                metadata_={"news_event_id": event.id, "source_url": url, "source": event.source,
                           "published_at": published.isoformat(), "matching": membership,
                           "rule_version": VERSION, "date_source": date_source,
                           "date_label": source_label, "source_headline": headline,
                           **({"language": language} if language != "es" else {})},
            )
            try:
                # Savepoint protects the tenant-scoped unique fingerprint in a
                # concurrent run; never redeliver an existing alert.
                with db.begin_nested():
                    db.add(alert)
                    db.flush()
            except IntegrityError:
                stats["duplicates"] += 1
                continue
            db.commit()
            # Otra noticia de esta misma página con la misma URL y empresa la ve
            # como ya avisada, igual que con la consulta por fila.
            prior_by_fp[fp] = alert
            # Y el dedup cruzado precargado también (id más alto: va primero),
            # igual que la consulta por candidata que lo habría visto ya.
            alert_dedup.by_company.setdefault(company.id, []).insert(0, alert)
            alert_dedup.news_by_id[event.id] = event
            # Y el cooldown: la consulta por candidata la habria visto ya.
            recent_by_company[company.id] = alert
            # Persist baseline work before enqueue: a Redis failure must not
            # erase a valid alert. Only a newly gated alert gets one analysis.
            from app.services.alert_analysis_service import queue_analysis

            try:
                queue_analysis(db, alert)
            except Exception:  # background work cannot erase valid alert
                db.rollback()
            NotificationService().dispatch(db, alert)
            stats["created"] += 1
        cursor = (candidates[-1].date, candidates[-1].id)
    return stats
