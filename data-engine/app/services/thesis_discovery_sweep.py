"""Descubrimiento automático de completitud de la tesis (barrido por empresa).

Orden de Nicolás 2026-12-12: «No puedo estar pendiente yo de esto, debe ser
así con todas las empresas». La v8 de ASTS omitió Brasil, la JV de Japón en
su mapa completo, la sede de Barcelona y la última noticia del handoff de
AT&T porque nadie barrió las fuentes ya ingeridas buscando geografía,
acuerdos y actualidad antes de declarar la tesis completa. Este módulo es
ese barrido, genérico para cualquier empresa (sin plantilla por ticker):

- Fuentes YA ingeridas, ninguna llamada externa: documentos/filings con sus
  chunks (SEC y demás), noticias (``news_events``), RAG de conocimiento
  (``knowledge_documents``/``knowledge_chunks`` por ticker), eventos de la
  tesis viva (``thesis_watch_events``), catalizadores y evidencias de
  afirmaciones. Todo acotado por tenant y con límites de lectura declarados.
- Descubre, con cita exacta por hecho (frase literal, título, fecha y URL
  si consta): geografía (sede, oficinas/plantas/filiales/gateways),
  joint ventures y acuerdos por país/socio, y últimas noticias relevantes
  con fecha y fuente. Extracción determinista por patrones es/en sobre el
  texto ingerido: no hay modelo generativo ni se afirma nada que la frase
  citada no diga; país y socio se extraen de la propia frase y, si no
  constan en ella, quedan vacíos (no se completan de memoria).
- Lo no encontrado es un hueco declarado con dónde se buscó (familias y
  conteos), nunca un relleno. La puerta de completitud suma el bloque
  ``discovery_sweep``: sin barrido ejecutado sobre fuentes ingeridas (o con
  categorías núcleo sin buscar) la tesis sale «borrador incompleto»; un
  hueco buscado y no encontrado se declara en el barrido y no se disfraza
  de hecho, pero tampoco bloquea por sí solo: lo que bloquea es no buscar.

Tras flag encendido por defecto (``THESIS_DISCOVERY_SWEEP_ENABLED``, 2026-12-15): apagado,
memo, PDF y prompt del generador son byte a byte los de antes. Encendido,
enciende la puerta de completitud aunque su flag esté apagado (mismo patrón
que el estándar profesional), imprime el barrido en el memo, alimenta el
paquete de hechos de la narrativa profunda y exige en su prompt integrar
geografía/acuerdos/últimas noticias o declarar el hueco.

Límites honestos: el barrido lee lo ingerido en ESTE tenant; si una fuente
no se ingirió (p. ej. la web corporativa de oficinas), no la inventa y el
hueco queda declarado. La extracción por patrones puede perder frases con
otra redacción y puede citar una frase donde el patrón aparece de paso: por
eso cada hecho lleva su cita literal y su fuente, para que se pueda auditar
sin confiar en el clasificador. No se persiste con la versión: se ejecuta
al generar (narrativa) y al exportar (memo/PDF) sobre lo ingerido entonces.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import tenant_filters
from app.models import (
    Catalyst,
    Claim,
    ClaimEvidence,
    Company,
    Document,
    DocumentChunk,
    KnowledgeChunk,
    KnowledgeDocument,
    NewsEvent,
    ThesisWatchEvent,
)
from app.services.thesis_completeness import CompletenessBlock

# Categorías núcleo del barrido: todas se buscan siempre, para toda empresa.
CATEGORY_GEOGRAPHY = "geography"
CATEGORY_AGREEMENTS = "agreements_jv"
CATEGORY_LATEST_NEWS = "latest_news"
CORE_CATEGORIES = (CATEGORY_GEOGRAPHY, CATEGORY_AGREEMENTS, CATEGORY_LATEST_NEWS)

_CATEGORY_LABELS = {
    CATEGORY_GEOGRAPHY: (
        "Geografía: sede, oficinas, plantas y filiales",
        "Geography: headquarters, offices, plants and subsidiaries",
    ),
    CATEGORY_AGREEMENTS: (
        "Joint ventures y acuerdos por país/socio",
        "Joint ventures and agreements by country/partner",
    ),
    CATEGORY_LATEST_NEWS: (
        "Últimas noticias relevantes",
        "Latest relevant news",
    ),
}

# Límites de lectura por familia: el barrido no puede escanear un tenant
# entero en cada exportación. Si se alcanza el límite se declara truncado.
_MAX_DOC_CHUNKS = 3000
_MAX_NEWS = 300
_MAX_RAG_CHUNKS = 1000
_MAX_EVENTS = 200
_MAX_FINDINGS_PER_CATEGORY = 25
_MAX_LATEST_NEWS = 10
_MAX_QUOTE_CHARS = 420

# Tipos de documento que NO son fuente externa ingerida (notas propias,
# semilla, pruebas): citarlos como descubrimiento sería circular.
_PRIVATE_SOURCE_TYPES = frozenset({
    "seed", "manual", "test", "dummy", "placeholder", "chat",
    "external_thesis", "inferred", "manual_transcript", "manual_upload",
    "own_thesis", "personal_note", "user",
})


def discovery_sweep_enabled() -> bool:
    """Flag del barrido; apagado = comportamiento actual idéntico."""
    return bool(getattr(get_settings(), "thesis_discovery_sweep_enabled", False))


@dataclass(frozen=True)
class SweepFinding:
    """Un hecho descubierto: cita literal y su procedencia, sin reescribir."""

    category: str
    quote: str
    source_kind: str  # filing/document/news/rag/event/catalyst/evidence
    source_title: str
    source_url: str | None
    published_at: str | None  # ISO (fecha) si la fuente la trae; si no, None
    places: tuple[str, ...] = ()
    partners: tuple[str, ...] = ()
    is_joint_venture: bool = False
    is_headquarters: bool = False

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "quote": self.quote,
            "source_kind": self.source_kind,
            "source_title": self.source_title,
            "source_url": self.source_url,
            "published_at": self.published_at,
            "places": list(self.places),
            "partners": list(self.partners),
            "is_joint_venture": self.is_joint_venture,
            "is_headquarters": self.is_headquarters,
        }


@dataclass(frozen=True)
class SweepGap:
    """Categoría núcleo buscada y no encontrada: hueco declarado, no relleno."""

    category: str
    searched_es: str
    searched_en: str

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "searched_es": self.searched_es,
            "searched_en": self.searched_en,
        }


@dataclass(frozen=True)
class SweepFamily:
    """Una familia de fuentes ingeridas barrida, con su conteo real."""

    key: str
    label_es: str
    label_en: str
    scanned: int
    truncated: bool = False

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label_es": self.label_es,
            "label_en": self.label_en,
            "scanned": self.scanned,
            "truncated": self.truncated,
        }


@dataclass(frozen=True)
class DiscoverySweep:
    """Resultado estructurado del barrido de una empresa."""

    ticker: str
    executed: bool
    families: tuple[SweepFamily, ...] = ()
    findings: tuple[SweepFinding, ...] = ()
    gaps: tuple[SweepGap, ...] = ()
    searched_categories: tuple[str, ...] = field(default=CORE_CATEGORIES)

    @property
    def total_scanned(self) -> int:
        return sum(f.scanned for f in self.families)

    def findings_for(self, category: str) -> tuple[SweepFinding, ...]:
        return tuple(f for f in self.findings if f.category == category)

    def to_dict(self) -> dict:
        return {
            "ticker": self.ticker,
            "executed": self.executed,
            "searched_categories": list(self.searched_categories),
            "families": [f.to_dict() for f in self.families],
            "findings": [f.to_dict() for f in self.findings],
            "gaps": [g.to_dict() for g in self.gaps],
        }

    def to_metadata(self) -> dict:
        """Resumen para la portada del PDF (claves estables, sin prosa)."""
        return {
            "executed": self.executed,
            "scanned": {f.key: f.scanned for f in self.families},
            "truncated": [f.key for f in self.families if f.truncated],
            "findings": {
                category: len(self.findings_for(category))
                for category in CORE_CATEGORIES
            },
            "gaps": [g.category for g in self.gaps],
        }


def _norm(text: object) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in raw if not unicodedata.combining(ch)).lower()


# Patrones es/en sobre texto normalizado (sin acentos). Son patrones de
# DESCUBRIMIENTO, no de afirmación: la frase citada es el hecho; si el
# patrón aparece de paso, la cita lo muestra y el lector lo juzga.
_HEADQUARTERS_PATTERNS = (
    "headquarters", "principal executive offices", "registered office",
    "sede central", "sede ejecutiva", "sede principal", "domicilio social",
    "oficina central", "head office",
)
_GEOGRAPHY_PATTERNS = _HEADQUARTERS_PATTERNS + (
    "office in", "offices in", "oficina en", "oficinas en",
    "manufacturing facility", "manufacturing facilities",
    "planta de fabricacion", "fabrica en", "facility in", "facilities in",
    "instalaciones en", "subsidiary", "subsidiaries", "filial", "filiales",
    "branch in", "sucursal en", "gateway", "gateways",
    "laboratorio en", "laboratory in", "engineering center",
    "engineering centre", "centro de ingenieria", "centro de operaciones",
    "operations center", "operations centre", "warehouse in", "almacen en",
    "centro de produccion", "production center", "production centre",
    "oficina de", "sede en", "headquartered in", "con sede en",
    "office space in", "manufacturing and office", "espacio de oficinas",
    "opening of", "apertura de", "opened an office", "abrio una oficina",
    "new office", "nueva oficina", "new facility", "nueva planta",
)
_JOINT_VENTURE_PATTERNS = (
    "joint venture", "empresa conjunta", "sociedad conjunta",
    "joint-venture", " jv ", "empresa mixta",
)
_AGREEMENT_PATTERNS = _JOINT_VENTURE_PATTERNS + (
    "definitive agreement", "acuerdo definitivo", "commercial agreement",
    "acuerdo comercial", "strategic agreement", "acuerdo estrategico",
    "partnership with", "alianza con", "alianza estrategica",
    "strategic partnership", "distribution agreement",
    "acuerdo de distribucion", "license agreement", "licence agreement",
    "acuerdo de licencia", "memorandum of understanding",
    "signed an agreement", "firmo un acuerdo", "firma un acuerdo",
    "agreement with", "acuerdo con", "collaboration agreement",
    "acuerdo de colaboracion", "supply agreement", "acuerdo de suministro",
)

# Países es/en frecuentes en filings y noticias: solo se afirma el país si
# su nombre aparece literal en la frase citada.
_COUNTRIES = (
    "España", "Spain", "Brasil", "Brazil", "Japón", "Japan", "México",
    "Mexico", "Chile", "Argentina", "Colombia", "Perú", "Peru",
    "Estados Unidos", "United States", "Canadá", "Canada", "Reino Unido",
    "United Kingdom", "Francia", "France", "Alemania", "Germany",
    "Italia", "Italy", "Portugal", "Países Bajos", "Netherlands",
    "Luxemburgo", "Luxembourg", "Irlanda", "Ireland", "Suiza",
    "Switzerland", "India", "China", "Corea del Sur", "South Korea",
    "Australia", "Israel", "Arabia Saudí", "Saudi Arabia",
    "Emiratos Árabes Unidos", "United Arab Emirates", "Qatar", "Catar",
    "Turquía", "Turkey", "Polonia", "Poland", "Suecia", "Sweden",
    "Noruega", "Norway", "Dinamarca", "Denmark", "Finlandia", "Finland",
    "Bélgica", "Belgium", "Austria", "Grecia", "Greece", "Hungría",
    "Hungary", "Rumania", "Romania", "Bulgaria", "Croacia", "Croatia",
    "Indonesia", "Vietnam", "Tailandia", "Thailand", "Malasia",
    "Malaysia", "Filipinas", "Philippines", "Sudáfrica", "South Africa",
    "Nigeria", "Egipto", "Egypt", "Marruecos", "Morocco", "Ucrania",
    "Ukraine", "Rusia", "Russia", "Taiwán", "Taiwan", "Singapur",
    "Singapore", "Hong Kong", "Nueva Zelanda", "New Zealand",
)
_COUNTRY_NORM = {_norm(c): c for c in _COUNTRIES}

# Secuencia capitalizada (entidad/lugar candidato) en la frase original.
_CAP_SEQ = r"[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ&.-]*(?:\s+(?:de|del|of|the|&)\s+[\wÁÉÍÓÚÑáéíóúñ&.-]+|\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ&.-]*)*"
_PLACE_RE = re.compile(rf"\b(?:in|en|at|near|cerca de)\s+({_CAP_SEQ})")
_PARTNER_RE = re.compile(
    rf"\b(?:with|con|between|entre)\s+({_CAP_SEQ})"
)
_GENERIC_CAPS = frozenset({
    "the", "a", "an", "el", "la", "los", "las", "un", "una", "in", "en",
    "at", "de", "del", "of", "and", "y", "for", "para", "on", "con",
    "with", "agreement", "acuerdo", "joint", "venture", "empresa",
    "conjunta", "commercial", "comercial", "definitive", "definitivo",
    "strategic", "estrategico", "partnership", "alianza", "subsidiary",
    "filial", "headquarters", "sede", "office", "oficina", "gateway",
    "gateways", "inc", "corp", "ltd", "llc", "plc", "sa", "s.a",
    # Meses: «in November» no es un lugar.
    "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december", "enero",
    "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre",
})


def _clean_cap_seq(raw: str, company: Company) -> str | None:
    words = [w.strip(".,;:()«»\"'") for w in raw.split()]
    words = [w for w in words if w]
    while words and _norm(words[0]) in _GENERIC_CAPS:
        words.pop(0)
    while words and _norm(words[-1]) in _GENERIC_CAPS:
        words.pop()
    if not words:
        return None
    name = " ".join(words)
    # La propia empresa no es su socio ni su lugar.
    if _norm(name) in {_norm(company.ticker), _norm(company.name)}:
        return None
    return name


def _places_in(sentence: str, company: Company) -> tuple[str, ...]:
    found: list[str] = []
    norm = _norm(sentence)
    for country_norm, country in _COUNTRY_NORM.items():
        if re.search(rf"\b{re.escape(country_norm)}\b", norm):
            found.append(country)
    for match in _PLACE_RE.finditer(sentence):
        place = _clean_cap_seq(match.group(1), company)
        if place and place not in found:
            found.append(place)
    return tuple(found[:6])


def _partners_in(sentence: str, company: Company) -> tuple[str, ...]:
    found: list[str] = []
    for match in _PARTNER_RE.finditer(sentence):
        partner = _clean_cap_seq(match.group(1), company)
        if partner and _norm(partner) not in _COUNTRY_NORM and partner not in found:
            found.append(partner)
    return tuple(found[:4])


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+|;\s+", str(text or ""))
    out = []
    for part in parts:
        sentence = " ".join(part.split()).strip(" -•\t")
        if 25 <= len(sentence) <= 1200:
            out.append(sentence)
    return out


def _iso_day(value: object) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    return text[:10] if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", text) else None


def _classify(sentence_norm: str) -> tuple[str, bool, bool] | None:
    """(categoría, es_jv, es_sede) o None si la frase no descubre nada."""
    is_jv = any(p in sentence_norm for p in _JOINT_VENTURE_PATTERNS)
    if is_jv or any(p in sentence_norm for p in _AGREEMENT_PATTERNS):
        return CATEGORY_AGREEMENTS, is_jv, False
    if any(p in sentence_norm for p in _GEOGRAPHY_PATTERNS):
        is_hq = any(p in sentence_norm for p in _HEADQUARTERS_PATTERNS)
        return CATEGORY_GEOGRAPHY, False, is_hq
    return None


def _has_table(db: Session, model: type) -> bool:
    try:
        return sa_inspect(db.bind).has_table(model.__tablename__)  # type: ignore[attr-defined]
    except Exception:
        return False


@dataclass
class _Collector:
    company: Company
    findings: list[SweepFinding]
    seen: set[tuple[str, str]]

    def add_text(
        self, text: str, *, source_kind: str, source_title: str,
        source_url: str | None, published_at: str | None,
    ) -> None:
        for sentence in _sentences(text):
            classified = _classify(_norm(sentence))
            if classified is None:
                continue
            category, is_jv, is_hq = classified
            quote = sentence[:_MAX_QUOTE_CHARS].strip()
            key = (category, _norm(quote))
            if key in self.seen:
                continue
            self.seen.add(key)
            self.findings.append(SweepFinding(
                category=category,
                quote=quote,
                source_kind=source_kind,
                source_title=(source_title or "").strip()[:300],
                source_url=source_url,
                published_at=published_at,
                places=_places_in(sentence, self.company),
                partners=(
                    _partners_in(sentence, self.company)
                    if category == CATEGORY_AGREEMENTS else ()
                ),
                is_joint_venture=is_jv,
                is_headquarters=is_hq,
            ))


def run_discovery_sweep(db: Session, company: Company) -> DiscoverySweep:
    """Barre las fuentes ingeridas de la empresa; no escribe ni llama fuera.

    Todas las categorías núcleo se buscan siempre (``searched_categories``);
    si una familia no existe como tabla en esta BD cuenta como buscada con
    0 filas, igual que los hitos de la tesis viva en la puerta #8390.
    """
    collector = _Collector(company=company, findings=[], seen=set())
    families: list[SweepFamily] = []

    # 1. Documentos/filings ingeridos con sus chunks (SEC y demás fuentes).
    scanned = 0
    truncated = False
    if _has_table(db, Document) and _has_table(db, DocumentChunk):
        rows = db.execute(
            select(Document, DocumentChunk)
            .join(DocumentChunk, DocumentChunk.document_id == Document.id)
            .where(
                Document.company_id == company.id,
                Document.retention_tombstoned_at.is_(None),
                *tenant_filters(db, Document, DocumentChunk),
            )
            .order_by(Document.published_at.desc(), Document.id.desc(),
                      DocumentChunk.chunk_index)
            .limit(_MAX_DOC_CHUNKS + 1)
        ).all()
        truncated = len(rows) > _MAX_DOC_CHUNKS
        for document, chunk in rows[:_MAX_DOC_CHUNKS]:
            if _norm(document.source_type) in _PRIVATE_SOURCE_TYPES:
                continue
            scanned += 1
            kind = (
                "filing"
                if any(t in _norm(document.source_type) for t in ("sec", "filing", "esef", "cnmv"))
                else "document"
            )
            collector.add_text(
                chunk.text, source_kind=kind, source_title=document.title,
                source_url=document.source_url,
                published_at=_iso_day(document.published_at),
            )
    families.append(SweepFamily(
        "documents", "documentos/filings ingeridos (chunks)",
        "ingested documents/filings (chunks)", scanned, truncated,
    ))

    # 2. Noticias ingeridas: texto para geografía/acuerdos y últimas relevantes.
    news_rows: list[NewsEvent] = []
    truncated = False
    if _has_table(db, NewsEvent):
        news_rows = list(db.scalars(
            select(NewsEvent)
            .where(
                NewsEvent.company_id == company.id,
                *tenant_filters(db, NewsEvent),
            )
            .order_by(NewsEvent.date.desc(), NewsEvent.id.desc())
            .limit(_MAX_NEWS + 1)
        ).all())
        truncated = len(news_rows) > _MAX_NEWS
        news_rows = news_rows[:_MAX_NEWS]
        for event in news_rows:
            if _norm(event.source) in _PRIVATE_SOURCE_TYPES:
                continue
            collector.add_text(
                f"{event.title}. {event.summary or ''}",
                source_kind="news", source_title=event.title,
                source_url=event.url, published_at=_iso_day(event.date),
            )
    families.append(SweepFamily(
        "news", "noticias ingeridas", "ingested news",
        len(news_rows), truncated,
    ))

    # Últimas noticias relevantes: materialidad o afectación a la tesis;
    # si ninguna marca relevancia, las últimas igualmente, sin inventar
    # relevancia que la ingesta no registró (queda en la cita/fuente).
    relevant = [
        e for e in news_rows
        if _norm(e.source) not in _PRIVATE_SOURCE_TYPES
        and ((e.materiality_score or 0) >= 5 or e.affected_thesis
             or e.requires_update)
    ]
    latest = (relevant or [
        e for e in news_rows if _norm(e.source) not in _PRIVATE_SOURCE_TYPES
    ])[:_MAX_LATEST_NEWS]
    for event in latest:
        quote = " ".join(str(event.title or "").split()).strip()
        if not quote:
            continue
        key = (CATEGORY_LATEST_NEWS, _norm(quote))
        if key in collector.seen:
            continue
        collector.seen.add(key)
        collector.findings.append(SweepFinding(
            category=CATEGORY_LATEST_NEWS,
            quote=quote[:_MAX_QUOTE_CHARS],
            source_kind="news",
            source_title=quote[:300],
            source_url=event.url,
            published_at=_iso_day(event.date),
            places=_places_in(f"{event.title} {event.summary or ''}", company),
            partners=_partners_in(f"{event.title} {event.summary or ''}", company),
        ))

    # 3. RAG de conocimiento por ticker (documentos de la biblioteca).
    scanned = 0
    truncated = False
    if _has_table(db, KnowledgeDocument) and _has_table(db, KnowledgeChunk):
        rows = db.execute(
            select(KnowledgeDocument, KnowledgeChunk)
            .join(
                KnowledgeChunk,
                KnowledgeChunk.knowledge_document_id == KnowledgeDocument.id,
            )
            .where(
                KnowledgeDocument.ticker == (company.ticker or "").strip().upper(),
                *tenant_filters(db, KnowledgeDocument, KnowledgeChunk),
            )
            .order_by(KnowledgeDocument.publication_date.desc(),
                      KnowledgeDocument.id.desc(), KnowledgeChunk.chunk_index)
            .limit(_MAX_RAG_CHUNKS + 1)
        ).all()
        truncated = len(rows) > _MAX_RAG_CHUNKS
        for document, chunk in rows[:_MAX_RAG_CHUNKS]:
            scanned += 1
            collector.add_text(
                chunk.content, source_kind="rag",
                source_title=document.title,
                source_url=document.source_url,
                published_at=_iso_day(document.publication_date),
            )
    families.append(SweepFamily(
        "rag", "RAG de conocimiento (chunks por ticker)",
        "knowledge RAG (chunks by ticker)", scanned, truncated,
    ))

    # 4. Eventos de la tesis viva y catalizadores (acuerdos/hitos fechados).
    scanned = 0
    truncated = False
    if _has_table(db, ThesisWatchEvent):
        events = list(db.scalars(
            select(ThesisWatchEvent)
            .where(
                ThesisWatchEvent.company_id == company.id,
                *tenant_filters(db, ThesisWatchEvent),
            )
            .order_by(ThesisWatchEvent.id.desc())
            .limit(_MAX_EVENTS + 1)
        ).all())
        truncated = len(events) > _MAX_EVENTS
        for event in events[:_MAX_EVENTS]:
            scanned += 1
            collector.add_text(
                event.quote, source_kind="event",
                source_title="Evento de la tesis viva",
                source_url=event.source_url,
                published_at=_iso_day(event.observed_date),
            )
    families.append(SweepFamily(
        "watch_events", "eventos de la tesis viva",
        "live-thesis events", scanned, truncated,
    ))

    scanned = 0
    truncated = False
    if _has_table(db, Catalyst):
        catalysts = list(db.scalars(
            select(Catalyst)
            .where(
                Catalyst.company_id == company.id,
                *tenant_filters(db, Catalyst),
            )
            .order_by(Catalyst.id.desc())
            .limit(_MAX_EVENTS + 1)
        ).all())
        truncated = len(catalysts) > _MAX_EVENTS
        for catalyst in catalysts[:_MAX_EVENTS]:
            scanned += 1
            collector.add_text(
                catalyst.title, source_kind="catalyst",
                source_title=catalyst.title, source_url=None,
                published_at=_iso_day(catalyst.due_date),
            )
    families.append(SweepFamily(
        "catalysts", "catalizadores", "catalysts", scanned, truncated,
    ))

    # 5. Evidencias de afirmaciones ya registradas para la empresa.
    scanned = 0
    truncated = False
    if _has_table(db, Claim) and _has_table(db, ClaimEvidence):
        rows = db.execute(
            select(ClaimEvidence)
            .join(Claim, ClaimEvidence.claim_id == Claim.id)
            .where(
                Claim.company_id == company.id,
                *tenant_filters(db, Claim, ClaimEvidence),
            )
            .order_by(ClaimEvidence.id.desc())
            .limit(_MAX_EVENTS + 1)
        ).scalars().all()
        truncated = len(rows) > _MAX_EVENTS
        for evidence in rows[:_MAX_EVENTS]:
            scanned += 1
            collector.add_text(
                evidence.quote or evidence.summary or "",
                source_kind="evidence",
                source_title="Evidencia de afirmación registrada",
                source_url=evidence.source_url, published_at=None,
            )
    families.append(SweepFamily(
        "claim_evidence", "evidencias de afirmaciones",
        "claim evidence", scanned, truncated,
    ))

    # Orden estable y auditable: sede primero en geografía, JV primero en
    # acuerdos, noticias por fecha; dentro, fecha descendente y cita.
    def rank(finding: SweepFinding) -> tuple:
        category_order = CORE_CATEGORIES.index(finding.category)
        priority = 0
        if finding.category == CATEGORY_GEOGRAPHY and finding.is_headquarters:
            priority = -1
        if finding.category == CATEGORY_AGREEMENTS and finding.is_joint_venture:
            priority = -1
        return (category_order, priority, _neg_day(finding.published_at),
                _norm(finding.quote))

    findings: list[SweepFinding] = []
    for category in CORE_CATEGORIES:
        in_category = sorted(
            (f for f in collector.findings if f.category == category), key=rank
        )
        findings.extend(in_category[:_MAX_FINDINGS_PER_CATEGORY])

    searched_es = "; ".join(
        f"{f.label_es}: {f.scanned}" + (" (truncado)" if f.truncated else "")
        for f in families
    )
    searched_en = "; ".join(
        f"{f.label_en}: {f.scanned}" + (" (truncated)" if f.truncated else "")
        for f in families
    )
    gaps = tuple(
        SweepGap(category, searched_es, searched_en)
        for category in CORE_CATEGORIES
        if not any(f.category == category for f in findings)
    )
    return DiscoverySweep(
        ticker=company.ticker,
        executed=True,
        families=tuple(families),
        findings=tuple(findings),
        gaps=gaps,
        searched_categories=CORE_CATEGORIES,
    )


def _neg_day(iso_day: str | None) -> tuple[int, str]:
    """Fecha descendente sin fecha al final, en clave de ordenación."""
    return (0, _invert(iso_day)) if iso_day else (1, "")


def _invert(iso_day: str) -> str:
    return "".join(chr(255 - ord(ch)) if ch.isdigit() else ch for ch in iso_day)


def discovery_sweep_block(sweep: DiscoverySweep) -> CompletenessBlock:
    """Bloque de puerta: sin barrido sobre fuentes, borrador incompleto.

    Presente solo si el barrido se ejecutó, buscó todas las categorías
    núcleo y leyó al menos una fuente ingerida. Un hueco buscado y no
    encontrado se declara en el detalle (y en la sección del memo); no se
    presenta como hecho ni se rellena.
    """
    searched_all = set(CORE_CATEGORIES) <= set(sweep.searched_categories)
    present = sweep.executed and searched_all and sweep.total_scanned > 0
    counts_es = ", ".join(
        f"{_CATEGORY_LABELS[c][0].split(':')[0].lower()}: "
        f"{len(sweep.findings_for(c))} hechos con cita"
        for c in CORE_CATEGORIES
    )
    counts_en = ", ".join(
        f"{_CATEGORY_LABELS[c][1].split(':')[0].lower()}: "
        f"{len(sweep.findings_for(c))} cited facts"
        for c in CORE_CATEGORIES
    )
    if not sweep.executed:
        detail_es = "barrido de descubrimiento no ejecutado"
        detail_en = "discovery sweep not executed"
    elif not searched_all:
        detail_es = "categorías núcleo sin buscar en el barrido"
        detail_en = "core categories not searched in the sweep"
    elif sweep.total_scanned == 0:
        detail_es = (
            "barrido ejecutado sin ninguna fuente ingerida para la empresa: "
            "geografía, acuerdos/JV y últimas noticias quedan sin buscar "
            "en la práctica"
        )
        detail_en = (
            "sweep executed with no ingested source for the company: "
            "geography, agreements/JVs and latest news remain effectively "
            "unsearched"
        )
    else:
        gap_labels_es = [
            _CATEGORY_LABELS[g.category][0] for g in sweep.gaps
        ]
        gap_labels_en = [
            _CATEGORY_LABELS[g.category][1] for g in sweep.gaps
        ]
        detail_es = (
            f"barrido ejecutado sobre {sweep.total_scanned} fuentes "
            f"ingeridas; {counts_es}"
            + ("; huecos declarados tras buscar: " + ", ".join(gap_labels_es)
               if gap_labels_es else "; sin huecos núcleo")
        )
        detail_en = (
            f"sweep executed over {sweep.total_scanned} ingested sources; "
            f"{counts_en}"
            + ("; gaps declared after searching: " + ", ".join(gap_labels_en)
               if gap_labels_en else "; no core gaps")
        )
    searched_es = "; ".join(
        f"{f.label_es}: {f.scanned}" + (" (truncado)" if f.truncated else "")
        for f in sweep.families
    ) or "sin familias de fuentes registradas"
    searched_en = "; ".join(
        f"{f.label_en}: {f.scanned}" + (" (truncated)" if f.truncated else "")
        for f in sweep.families
    ) or "no source families recorded"
    return CompletenessBlock(
        key="discovery_sweep",
        label_es="Barrido automático de completitud (geografía, acuerdos/JV, últimas noticias)",
        label_en="Automatic completeness sweep (geography, agreements/JVs, latest news)",
        present=present,
        applicable=True,
        detail_es=detail_es,
        detail_en=detail_en,
        searched_es=searched_es,
        searched_en=searched_en,
    )


def discovery_sweep_lines(sweep: DiscoverySweep, *, en: bool = False) -> list[str]:
    """Sección del memo: hechos con cita por categoría y huecos declarados."""
    def tr(es: str, english: str) -> str:
        return english if en else es

    out = [
        tr("## Barrido automático de completitud",
           "## Automatic completeness sweep"),
        "",
        tr(
            "Barrido determinista sobre las fuentes ya ingeridas de la "
            "empresa (filings/documentos, noticias, RAG, eventos y "
            "evidencias), sin llamadas externas: cada hecho es la cita "
            "literal de su fuente con fecha y enlace si consta. Lo que no "
            "aparece en lo ingerido se declara hueco con dónde se buscó; "
            "no se completa de memoria ni se inventa.",
            "Deterministic sweep over the company's already-ingested "
            "sources (filings/documents, news, RAG, events and evidence), "
            "with no external calls: each fact is the literal quote from "
            "its source with date and link where recorded. What does not "
            "appear in the ingested material is declared a gap with where "
            "it was looked for; it is not completed from memory or invented.",
        ),
        "",
        tr("Fuentes barridas: ", "Sources swept: ")
        + "; ".join(
            f"{f.label_en if en else f.label_es}: {f.scanned}"
            + (tr(" (truncado por límite de lectura)",
                  " (truncated by read limit)") if f.truncated else "")
            for f in sweep.families
        )
        + ".",
        "",
    ]
    for category in CORE_CATEGORIES:
        label = _CATEGORY_LABELS[category][1 if en else 0]
        out.append(f"### {label}")
        out.append("")
        found = sweep.findings_for(category)
        if not found:
            gap = next((g for g in sweep.gaps if g.category == category), None)
            searched = (gap.searched_en if en else gap.searched_es) if gap else ""
            out.append(tr(
                f"- Hueco declarado: ningún hecho de esta categoría en las "
                f"fuentes ingeridas. Buscado en: {searched}.",
                f"- Declared gap: no fact in this category in the ingested "
                f"sources. Looked for in: {searched}.",
            ))
            out.append("")
            continue
        for finding in found:
            marks = []
            if finding.is_headquarters:
                marks.append(tr("sede", "headquarters"))
            if finding.is_joint_venture:
                marks.append("joint venture")
            if finding.places:
                marks.append(
                    tr("lugares citados: ", "places cited: ")
                    + ", ".join(finding.places)
                )
            if finding.partners:
                marks.append(
                    tr("socios citados: ", "partners cited: ")
                    + ", ".join(finding.partners)
                )
            citation = finding.source_title or finding.source_kind
            if finding.published_at:
                citation += f", {finding.published_at}"
            if finding.source_url:
                citation += f" — {finding.source_url}"
            suffix = f" ({'; '.join(marks)})" if marks else ""
            out.append(f"- «{finding.quote}»{suffix} [{citation}]")
        out.append("")
    return out


def discovery_sweep_prompt_block() -> str:
    """Instrucción para el generador narrativo (tras flag).

    No cambia el esquema de salida: exige integrar geografía, JV/acuerdos
    y últimas noticias del paquete de hechos (donde el barrido los aporta
    como hechos citables) o declarar el hueco concreto.
    """
    return (
        " BARRIDO AUTOMÁTICO DE COMPLETITUD: antes de dar la empresa por "
        "descrita, integra en el relato la geografía que conste en los "
        "hechos del paquete (sede, oficinas, plantas, filiales y presencia "
        "por país), las joint ventures y acuerdos por país y socio, y las "
        "últimas noticias relevantes con su fecha, dentro de la situación "
        "actual y no como lista de titulares sueltos. Si el paquete no "
        "sostiene alguna de esas tres cosas para esta empresa, nómbrala "
        "como hueco concreto en lo_que_no_sabemos (qué se buscó y no "
        "consta en las fuentes ingeridas) en vez de omitirla en silencio "
        "o completarla de memoria: una tesis profesional no deja fuera un "
        "país, una sede, una joint venture o la noticia más reciente por "
        "no haberlos buscado."
    )
