"""Tesis viva al dia: hitos operativos por tesis, para TODAS las empresas.

Objeto central que faltaba: cada tesis publicada declara sus cuellos/hitos
(produccion, lanzamiento, permiso, capacidad, cliente, financiacion,
guidance, metrica) y este servicio los sigue con evidencia nueva.

Reglas (Nicolas, 2026-12-12):
- Derivacion determinista SOLO desde lo ya declarado en la version publicada
  (claims de esa version, catalizadores, reglas de invalidacion). Si la tesis
  no declara hitos, cero items: nunca se inventa un supuesto.
- Contraste acotado a la ultima version final/published, nunca a borradores
  ni a versiones superadas.
- Sin cita exacta de la evidencia no hay evento (fail-closed).
- Identidad de evidencia unica por item: la misma prueba reingerida por otra
  via no crea segundo evento ni reabre un aviso cerrado; solo evidencia
  distinta crea evento nuevo.
- La decision (mantener/actualizar/descartar) queda en journal con cita,
  supuesto/version y peso en cartera de la misma fuente que Cartera
  (posiciones); sin posicion se dice «sin posicion», nunca 0 inventado.
- «Actualizar» deja borrador vN+1 pendiente de aprobacion humana; nunca
  autopublica por esta via.
- Todo tras el flag thesis_watch_enabled (apagado = comportamiento actual).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.entities import (
    Claim,
    Company,
    DecisionJournalEntry,
    Position,
    ResearchAlert,
    ResearchReview,
    ThesisChange,
    ThesisVersion,
    ThesisWatchEvent,
    ThesisWatchItem,
)
from app.services.news_relevance import is_generic_market_headline
from app.services.position_value import position_base_value
from app.valuation.currency import normalize_currency

WATCH_KINDS = (
    "produccion", "lanzamiento", "permiso", "capacidad", "cliente",
    "financiacion", "guidance", "metrica", "otro",
)

# Plantillas deterministas por kind (es/en) sobre el texto YA publicado.
KIND_TERMS: dict[str, tuple[str, ...]] = {
    "produccion": (
        "produccion", "fabrica", "fabricacion", "manufacturing", "production",
        "factory", "planta de produccion", "linea de produccion", "output",
        "satelites por mes", "units per month", "unidades por mes",
    ),
    "lanzamiento": (
        "lanzamiento", "launch", "despegue", "liftoff", "lift-off",
        "puesta en orbita", "in orbit", "en orbita", "cohete", "rocket",
    ),
    "permiso": (
        "permiso", "licencia", "autorizacion", "aprobacion regulatoria",
        "permit", "license", "licence", "regulatory approval", "fda approval",
        "concesion", "homologacion",
    ),
    "capacidad": (
        "capacidad", "capacity", "capacidad instalada", "nameplate",
        "gigavatios", "megavatios", "gw de capacidad", "mw de capacidad",
        "throughput", "utilizacion de planta",
    ),
    "cliente": (
        "cliente", "clientes", "customer", "customers", "contrato firmado",
        "backlog", "cartera de pedidos", "adjudicacion", "contract award",
    ),
    "financiacion": (
        "financiacion", "financiamiento", "financing", "deuda", "credito",
        "linea de credito", "credit facility", "capital raise",
        "ampliacion de capital", "emision de deuda", "bond offering",
    ),
    "guidance": (
        "guidance", "prevision de ingresos", "previsiones", "outlook",
        "objetivo de ingresos", "revenue target", "meta de ingresos",
    ),
}

# Cadena de dependencia por defecto entre kinds declarados en la misma tesis:
# si produccion se retrasa, lanzamiento (que depende de ella) queda marcado.
DEPENDS_ON: dict[str, str] = {
    "lanzamiento": "produccion",
    "cliente": "capacidad",
    "guidance": "produccion",
}

_DELAY = (
    "retraso", "retrasado", "retrasada", "se retrasa", "delay", "delayed",
    "delays", "postpone", "postponed", "aplaza", "aplazado", "desliza",
    "slip", "slipped", "waiting", "esperando", "awaiting", "launch-constrained",
    "constrained", "cuello de botella", "bottleneck",
)
_CONTRADICT = (
    "cancela", "cancelado", "cancelled", "canceled", "deniega", "denied",
    "rechaza", "rejected", "revoca", "revoked", "suspende", "suspended",
    "abandona", "abandoned", "no seguira", "will not proceed",
)
_CONFIRM = (
    "completado", "completada", "completed", "confirmado", "confirmed",
    "en plazo", "on schedule", "on track", "cumplido", "achieved",
    "shipped", "enviado", "llego", "arrived", "lanzado", "launched",
    "aprobado", "approved", "en operacion", "in operations",
)

_WINDOW_RE = re.compile(
    r"((?:Q[1-4]|T[1-4])\s*(?:de\s*)?20\d{2}|"
    r"(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|"
    r"octubre|noviembre|diciembre|january|february|march|april|may|june|"
    r"july|august|september|october|november|december)\s+(?:de\s+)?20\d{2}|"
    r"20\d{2}-\d{2}-\d{2}|mediados de 20\d{2}|finales de 20\d{2}|"
    r"principios de 20\d{2}|early Q[1-4] 20\d{2}|mid-20\d{2})",
    re.IGNORECASE,
)


def watch_enabled() -> bool:
    return bool(getattr(get_settings(), "thesis_watch_enabled", False))


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _has_term(norm_text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(_norm(term))}(?![a-z0-9])", norm_text) is not None


def kinds_in_text(text: str) -> list[str]:
    norm = _norm(text)
    return [kind for kind, terms in KIND_TERMS.items() if any(_has_term(norm, t) for t in terms)]


def _slug(text: str, limit: int = 60) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", _norm(text)).strip("-")
    return slug[:limit].strip("-") or "hito"


def _window_in(text: str) -> str | None:
    match = _WINDOW_RE.search(text or "")
    return match.group(1) if match else None


def published_thesis(db: Session, company_id: int) -> ThesisVersion | None:
    """Ultima version final/published: la unica contra la que se contrasta."""
    return db.scalar(
        select(ThesisVersion)
        .where(
            ThesisVersion.company_id == company_id,
            ThesisVersion.status.in_(("final", "published")),
        )
        .order_by(desc(ThesisVersion.version))
    )


def derive_watch_items(
    db: Session, thesis: ThesisVersion, *, force: bool = False
) -> list[ThesisWatchItem]:
    """Deriva hitos de lo declarado en ESA version. Idempotente por watch_key."""
    if not force and not watch_enabled():
        return []
    if thesis.status not in ("final", "published"):
        return []
    declared: list[dict] = []
    claims = list(
        db.scalars(
            select(Claim).where(Claim.thesis_version_id == thesis.id)
            .order_by(desc(Claim.materiality_score))
        ).all()
    )
    for claim in claims:
        for kind in kinds_in_text(claim.statement):
            declared.append({
                "kind": kind,
                "label": claim.statement.strip()[:300],
                "quote": claim.statement.strip(),
                "claim_id": claim.id,
                "materiality": int(claim.materiality_score or 5),
                "window": _window_in(claim.statement),
            })
    for catalyst in thesis.catalysts or []:
        if not isinstance(catalyst, dict):
            continue
        # A24: el generador persiste catalizadores con claves distintas
        # segun la via (title/label/description/name, due_date/date/when);
        # leer solo title+due_date dejaba hitos declarados sin derivar.
        title = str(
            catalyst.get("title") or catalyst.get("label")
            or catalyst.get("description") or catalyst.get("name") or ""
        ).strip()
        if not title:
            continue
        kinds = kinds_in_text(title) or ["otro"]
        for kind in kinds:
            declared.append({
                "kind": kind,
                "label": title[:300],
                "quote": title,
                "claim_id": None,
                "materiality": 6,
                "window": str(
                    catalyst.get("due_date") or catalyst.get("date")
                    or catalyst.get("when") or ""
                ) or _window_in(title),
            })
    # A24: los criterios de invalidacion en texto libre tambien son
    # supuestos publicados que vigilar; solo se derivaban las reglas
    # estructuradas y una tesis sin reglas quedaba sin hito de metrica.
    for criterion in thesis.invalidation_criteria or []:
        text = (
            str(criterion.get("description") or criterion.get("metric") or "")
            if isinstance(criterion, dict) else str(criterion or "")
        ).strip()
        if not text:
            continue
        declared.append({
            "kind": "metrica",
            "label": text[:300],
            "quote": text,
            "claim_id": None,
            "materiality": 7,
            "window": _window_in(text),
            "driver_key": None,
        })
    for rule in thesis.invalidation_rules or []:
        if not isinstance(rule, dict):
            continue
        description = str(rule.get("description") or "").strip()
        metric = str(rule.get("metric") or "").strip()
        if not description and not metric:
            continue
        declared.append({
            "kind": "metrica",
            "label": (description or metric)[:300],
            "quote": description or metric,
            "claim_id": None,
            "materiality": 7,
            "window": None,
            "driver_key": metric or None,
        })

    existing = {
        item.watch_key: item
        for item in db.scalars(
            select(ThesisWatchItem).where(
                ThesisWatchItem.thesis_version_id == thesis.id
            )
        ).all()
    }
    kinds_declared = {entry["kind"] for entry in declared}
    items: list[ThesisWatchItem] = []
    seen_keys: set[str] = set()
    for entry in declared:
        watch_key = f"{entry['kind']}:{_slug(entry['label'])}"
        if watch_key in seen_keys:
            continue
        seen_keys.add(watch_key)
        item = existing.get(watch_key)
        if item is None:
            depends = DEPENDS_ON.get(entry["kind"])
            item = ThesisWatchItem(
                tenant_id=thesis.tenant_id,
                company_id=thesis.company_id,
                thesis_version_id=thesis.id,
                watch_key=watch_key,
                kind=entry["kind"],
                label=entry["label"],
                expected_window=entry.get("window"),
                state="en_plazo" if entry.get("window") else "sin_datos",
                claim_id=entry.get("claim_id"),
                driver_key=entry.get("driver_key"),
                depends_on_watch_key=depends if depends in kinds_declared else None,
                source_quote=entry["quote"],
                materiality_score=entry["materiality"],
                metadata_={"derived_from": "published_thesis", "thesis_version": thesis.version},
            )
            db.add(item)
            db.flush()
        items.append(item)
    return items


def evidence_identity(
    *, quote: str, source_url: str | None = None,
    accession: str | None = None, checksum: str | None = None,
) -> str:
    """Identidad estable de la prueba, no de la via de ingesta.

    La cita normalizada manda y es TODA la identidad: la misma frase
    sindicada en otra URL, o reingerida despues como documento con
    accession/checksum, es la misma evidencia y no duplica ni reabre.
    Antes el prefijo accession:/checksum: cambiaba la identidad segun la
    via, asi que la misma cita primero por noticia y luego por filing
    creaba un segundo evento. Accession/checksum se conservan como
    metadato del evento, no como identidad. Un restatement con el valor
    corregido cambia la cita y por tanto la identidad: evidencia nueva.
    """
    normalized_quote = re.sub(r"\s+", " ", _norm(quote)).strip()
    digest = hashlib.sha256(normalized_quote.encode("utf-8")).hexdigest()[:32]
    return f"quote:{digest}"


#: Tokens que aparecen en casi cualquier supuesto: no prueban relevancia.
_GENERIC_TOKENS = frozenset({
    "esta", "este", "esto", "para", "sobre", "entre", "desde", "hasta",
    "cuando", "donde", "forma", "tesis", "empresa", "actual", "actuales",
    "that", "with", "from", "this", "will", "have", "been",
})


def _content_tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]{4,}", _norm(text))
        if token not in _GENERIC_TOKENS
    }


# Una categoría compartida («producción», «guidance»…) no identifica
# el comunicado al que se refiere la tesis. Se reconocen también los
# guiones no separables habituales en documentos y titulares.
_FILING = re.compile(
    r"\b(8-k|6-k|10-[kq]|20-f|40-f)\b"
    r"(?:\s*(?:[(:,]|del?|dated|of)?\s*(20\d\d-\d\d-\d\d))?"
)
_DASHES = str.maketrans("‑‐–", "---")
_SIGNAL_TOKENS = _content_tokens(" ".join((
    *(term for terms in KIND_TERMS.values() for term in terms),
    *_DELAY, *_CONFIRM, *_CONTRADICT, "form filing informe trimestre quarter",
)))


def _filing_matches(label: str, sentence: str, shared_tokens: set[str]) -> bool:
    filing = _FILING.search(_norm(label).translate(_DASHES))
    if filing is None:
        return True
    form, day = filing.groups()
    references = _FILING.findall(_norm(sentence).translate(_DASHES))
    if references:
        dates = {date_ref for ref, date_ref in references if ref == form}
        if not dates or (day and day not in dates and "" not in dates):
            return False
        if day and day in dates:
            return True
    # Una actualización puede citar el proyecto sin repetir «8-K».
    # Exigir dos términos del asunto, no el año ni las palabras que
    # ya se usaron para asignar la categoría o la dirección del cambio.
    return len({
        token for token in shared_tokens
        if not token.isdigit() and token not in _SIGNAL_TOKENS
    }) >= 2


def watch_match_score(
    kind: str,
    label: str,
    driver_key: str | None,
    sentence: str,
    sentence_kinds: set[str],
) -> int | None:
    """Puntuacion de relevancia frase↔hito, o None si no hay evidencia del hito.

    Los kinds con terminos (produccion, lanzamiento…) casan por kind, como
    hasta ahora. ``metrica`` (criterios/reglas de invalidacion) y ``otro``
    (catalizadores sin kind) no tienen terminos en KIND_TERMS: antes el
    primero no podia casar NUNCA (hito muerto, justo el de invalidacion) y
    el segundo casaba con cualquier frase con relacion, incluso con cero
    solape (aviso por evidencia ajena). Ahora ambos exigen solape lexico
    real con lo declarado (etiqueta o metrica): 2 tokens, o 1 si el
    supuesto apenas declara tokens.
    """
    label_tokens = _content_tokens(label) | _content_tokens(
        (driver_key or "").replace("_", " ")
    )
    shared = label_tokens & _content_tokens(sentence)
    if not _filing_matches(label, sentence, shared):
        return None
    overlap = len(shared)
    if kind in sentence_kinds:
        return overlap * 2 + 3
    if kind in ("metrica", "otro"):
        needed = 1 if len(label_tokens) <= 2 else 2
        if overlap >= needed:
            return overlap * 2
    return None


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text or "")
    return [part.strip() for part in parts if len(part.strip()) >= 25]


#: Negación inmediatamente anterior a un término de relación: «no se
#: retrasa», «sin retraso», «not delayed», «no ha sido cancelado» NO son
#: un retraso ni una cancelación. Sin esto, la tesis viva marcaba
#: retrasado/contradicho justo cuando la evidencia decía lo contrario.
_NEGATORS = frozenset({
    "no", "not", "sin", "never", "nunca", "jamas", "ni", "without",
    "ningun", "ninguna", "ninguno", "tampoco", "hardly",
    "descarta", "descartan", "niega", "niegan", "denies", "denied",
    "ruled", "rules",
})


def _has_unnegated_term(norm_text: str, term: str) -> bool:
    """El término aparece sin negación en las 4 palabras previas.

    Los términos que ya llevan la negación dentro («no seguira»,
    «will not proceed») casan tal cual: su negador es parte del término,
    no del contexto previo.
    """
    pattern = re.compile(rf"(?<![a-z0-9]){re.escape(_norm(term))}(?![a-z0-9])")
    for match in pattern.finditer(norm_text):
        before = re.findall(r"[a-z0-9]+", norm_text[: match.start()])[-4:]
        if not any(word in _NEGATORS for word in before):
            return True
    return False


def _relation(sentence: str) -> str:
    # «sin embargo» es un conector, no una negación del término siguiente.
    norm = _norm(sentence).replace("sin embargo", "pero")
    if any(_has_unnegated_term(norm, term) for term in _CONTRADICT):
        return "contradice"
    if any(_has_unnegated_term(norm, term) for term in _DELAY):
        return "retrasa"
    if any(_has_unnegated_term(norm, term) for term in _CONFIRM):
        return "confirma"
    return "actualiza"


_STATE_BY_RELATION = {
    "retrasa": "retrasado",
    "contradice": "contradicho",
    "confirma": "confirmado",
    "actualiza": None,  # actualiza sin cambiar estado salvo que no hubiera datos
}


def evaluate_watch_evidence(
    db: Session,
    company: Company,
    *,
    text: str,
    source_url: str | None = None,
    news_event_id: int | None = None,
    document_id: int | None = None,
    financial_fact_id: int | None = None,
    accession: str | None = None,
    checksum: str | None = None,
    observed_date: date | None = None,
    force: bool = False,
) -> list[ThesisWatchEvent]:
    """Contrasta evidencia nueva contra los hitos de la version vigente.

    Un solo gancho para noticia/documento/hecho (y CNMV OIR, que ya entra
    como noticia). Devuelve los eventos NUEVOS creados (la misma evidencia
    devuelve []: ni duplicado ni reapertura).
    """
    if not force and not watch_enabled():
        return []
    thesis = published_thesis(db, company.id)
    if thesis is None:
        return []
    items = derive_watch_items(db, thesis, force=force)
    if not items or not (text or "").strip():
        return []

    # Mejor frase por item: relevancia segun watch_match_score y relacion.
    # Sin gate de kinds en la frase: una frase de metrica/otro puede no
    # traer ningun termino de kind y aun asi ser la evidencia del hito.
    best: tuple[int, ThesisWatchItem, str, str] | None = None
    for sentence in _sentences(text):
        if is_generic_market_headline(sentence):
            continue
        relation = _relation(sentence)
        if relation == "actualiza":
            continue  # sin senal operativa no se abre revision
        sentence_kinds = set(kinds_in_text(sentence))
        for item in items:
            score = watch_match_score(
                item.kind, item.label, item.driver_key, sentence, sentence_kinds
            )
            if score is None:
                continue
            if best is None or score > best[0]:
                best = (score, item, sentence, relation)
    if best is None:
        return []
    _score, item, quote, relation = best
    identity = evidence_identity(
        quote=quote, source_url=source_url, accession=accession, checksum=checksum
    )
    # Identidades legadas con prefijo accession:/checksum: terminan en el
    # mismo digest: tambien son la misma evidencia y no reabren.
    digest = identity.rsplit(":", 1)[-1]
    existing = next(
        (
            prior
            for prior in db.scalars(
                select(ThesisWatchEvent).where(
                    ThesisWatchEvent.watch_item_id == item.id
                )
            ).all()
            if prior.evidence_identity.rsplit(":", 1)[-1] == digest
        ),
        None,
    )
    if existing is not None:
        return []  # misma evidencia: terminal, aunque el aviso este cerrado

    state_before = item.state
    state_after = _STATE_BY_RELATION.get(relation) or (
        "en_plazo" if state_before == "sin_datos" else state_before
    )
    item.state = state_after
    # Dependientes: si el cuello se retrasa, lo que depende de el queda marcado.
    if relation in ("retrasa", "contradice"):
        for dependent in items:
            if dependent.depends_on_watch_key == item.kind and dependent.id != item.id:
                dependent.state = "retrasado" if relation == "retrasa" else "contradicho"
                dependent.metadata_ = {
                    **(dependent.metadata_ or {}),
                    "last_dependency_signal": {
                        "from_watch_key": item.watch_key,
                        "relation": relation,
                        "quote": quote,
                    },
                }

    change = ThesisChange(
        tenant_id=thesis.tenant_id,
        company_id=company.id,
        from_version_id=thesis.id,
        to_version_id=thesis.id,
        change_type=f"watch_{relation}",
        impact_direction=(
            "negative" if relation in ("retrasa", "contradice")
            else "positive" if relation == "confirma" else "neutral"
        ),
        materiality_score=item.materiality_score,
        summary=(
            f"Hito «{item.label}» (tesis v{thesis.version}): {relation}. "
            f"Cita: «{quote}»"
        ),
        affected_claim_ids=[item.claim_id] if item.claim_id else [],
        affected_metrics=[item.kind],
        requires_review=True,
    )
    db.add(change)
    db.flush()

    from app.services.review_alert_service import ReviewAlertService

    reviews = ReviewAlertService()
    # emit=False: el unico aviso es el de abajo, con huella anclada a la
    # identidad de evidencia (create_from_change emitiria un segundo aviso
    # con huella por thesis_change_id, reabrible por otra via).
    review = reviews.create_review(
        db,
        review_type=change.change_type,
        title=f"Hito {relation}: {item.label[:160]}",
        summary=change.summary,
        company_id=company.id,
        materiality_score=item.materiality_score,
        impact_direction=change.impact_direction,
        thesis_change_id=change.id,
        claim_id=item.claim_id,
        news_event_id=news_event_id,
        metadata={"watch_item_id": item.id, "evidence_identity": identity},
        emit=False,
    )
    # Importe/peso en el propio aviso (no solo al decidir): la misma foto
    # que Cartera, o «sin posicion»/«sin valorar» declarados, nunca 0.
    snapshot = position_snapshot(db, company.id)
    alert = reviews.emit_alert(
        db,
        company_id=company.id,
        alert_type="thesis_watch",
        severity="high" if relation in ("retrasa", "contradice") else "medium",
        title=f"{company.ticker}: hito {relation} — {item.label[:120]}",
        message=(
            f"Supuesto publicado (v{thesis.version}): «{item.source_quote}»\n"
            f"Evidencia nueva: «{quote}»\n"
            f"Estado del hito: {state_before} → {state_after}.\n"
            f"Posicion: {snapshot['label']}."
        ),
        fingerprint_parts=["thesis_watch", str(item.id), identity],
        review_id=review.id if review else None,
        metadata={
            "evidence_identity": identity,
            "watch_item_id": item.id,
            "thesis_version": thesis.version,
            "quote": quote,
            "source_url": source_url,
            "state_before": state_before,
            "state_after": state_after,
            "position": snapshot,
            # Dirección/evento para el triaje: sin ellos el aviso no
            # podía distinguir un hito adverso de uno favorable.
            "impact_direction": change.impact_direction,
            **({"news_event_id": news_event_id} if news_event_id is not None else {}),
        },
    )
    event = ThesisWatchEvent(
        tenant_id=thesis.tenant_id,
        company_id=company.id,
        watch_item_id=item.id,
        evidence_identity=identity,
        relation=relation,
        quote=quote,
        source_url=source_url,
        news_event_id=news_event_id,
        document_id=document_id,
        financial_fact_id=financial_fact_id,
        thesis_change_id=change.id,
        review_id=review.id if review else None,
        alert_id=alert.id if alert else None,
        observed_date=observed_date,
        observed_value=_window_in(quote),
        state_before=state_before,
        state_after=state_after,
        metadata_={
            "thesis_version": thesis.version,
            "kind": item.kind,
            "accession": accession,
            "checksum": checksum,
            "position": snapshot,
        },
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return [event]


def position_snapshot(db: Session, company_id: int) -> dict:
    """Importe/peso desde las mismas posiciones que lee Cartera.

    Una cifra, sin silencios: una posicion en suspension de valoracion
    (market_value=0 es centinela interno, no precio) o sin valor en divisa
    base NO entra en numerador ni denominador como cero; queda excluida y
    declarada, y el peso se rotula sobre la cartera valorada. Si la
    posicion propia no esta valorada, importe/peso N/D, nunca 0,00 %.
    Bases mezcladas entre posiciones valoradas: peso N/D (no se suman
    monedas distintas), como en la prevision de cartera.
    """
    positions = list(db.scalars(select(Position)).all())
    mine = [p for p in positions if p.company_id == company_id]
    if not mine:
        return {"held": False, "value": None, "currency": None, "weight": None,
                "total": None, "excluded_positions": 0, "complete": True,
                "label": "sin posicion"}
    # Regla canonica de cifra unica (la de Inicio/Cartera): el valor va en
    # la divisa base de cada posicion, con la subunidad convertida exacta
    # (GBp/100 = GBP sin market_value_base) y comparacion insensible a
    # mayusculas (eur = EUR). La version anterior comparaba codigos tal
    # cual: una posicion GBp con base GBP o eur con base EUR quedaba
    # «sin valorar» aqui mientras Cartera la valoraba, y con una sola
    # divisa nativa el importe se rotulaba en nativa, no en la base.
    def value_of(p: Position) -> Decimal | None:
        return position_base_value(p)

    valued = [(p, value_of(p)) for p in positions]
    excluded = sum(1 for _p, v in valued if v is None)
    mine_values = [value_of(p) for p in mine]
    currency = normalize_currency(mine[0].base_currency)[0] or mine[0].base_currency
    if any(v is None for v in mine_values):
        return {
            "held": True, "value": None, "currency": currency, "weight": None,
            "total": None, "excluded_positions": excluded, "complete": False,
            "label": "posicion sin valorar (peso N/D)",
        }
    mine_value = sum((v for v in mine_values if v is not None), Decimal("0"))
    base_currencies = {
        normalize_currency(p.base_currency)[0]
        for p, v in valued
        if v is not None and p.base_currency
    }
    if len(base_currencies) > 1:
        return {
            "held": True, "value": float(mine_value), "currency": currency,
            "weight": None, "total": None,
            "excluded_positions": excluded, "complete": False,
            "label": f"{float(mine_value):,.2f} (peso N/D: monedas base mezcladas)",
        }
    total = sum((v for _p, v in valued if v is not None), Decimal("0"))
    weight = float(mine_value / total) if total > 0 else None
    if weight is None:
        label = f"{float(mine_value):,.2f}"
    elif excluded:
        label = (
            f"{float(mine_value):,.2f} ({weight:.2%} de la cartera valorada; "
            f"{excluded} posicion(es) sin valorar fuera del denominador)"
        )
    else:
        label = f"{float(mine_value):,.2f} ({weight:.2%} de la cartera)"
    return {
        "held": True,
        "value": float(mine_value),
        "currency": currency,
        "weight": weight,
        "total": float(total) if total > 0 else None,
        "excluded_positions": excluded,
        "complete": excluded == 0,
        "label": label,
    }


def decide_watch_event(
    db: Session,
    event_id: int,
    *,
    decision: str,
    actor: str | None = None,
    company_id: int | None = None,
) -> dict:
    """Decision auditable: journal + cierre de aviso/revision (+ borrador vN+1).

    ``company_id`` acota el evento a la compania de la URL: un evento de
    otra compania (o inexistente) es LookupError, nunca una decision sobre
    la tesis equivocada. Sin ``company_id`` (llamadas internas) el
    comportamiento es el de siempre, salvo que el evento inexistente
    tambien es LookupError y no un error de validacion.
    """
    if decision not in ("mantener", "actualizar", "descartar"):
        raise ValueError(f"decision desconocida: {decision!r}")
    event = db.get(ThesisWatchEvent, event_id)
    if event is None or (company_id is not None and event.company_id != company_id):
        raise LookupError(f"evento desconocido: {event_id}")
    if event.decision is not None:
        # Decision cerrada: repetir la misma es idempotente (doble clic o
        # reintento no duplica journal ni borrador); cambiarla sobre la
        # misma evidencia no reabre: solo evidencia nueva crea otro aviso.
        if event.decision != decision:
            raise ValueError(
                f"evento ya decidido ({event.decision}); la misma evidencia "
                "no reabre la decision"
            )
        return {
            "event_id": event.id,
            "decision": event.decision,
            "journal_id": (event.metadata_ or {}).get("decision_journal_id"),
            "draft_version_id": (event.metadata_ or {}).get("draft_version_id"),
            "draft_version": (event.metadata_ or {}).get("draft_version"),
            "position": position_snapshot(db, event.company_id),
            "already_decided": True,
        }
    item = db.get(ThesisWatchItem, event.watch_item_id)
    thesis = db.get(ThesisVersion, item.thesis_version_id) if item else None
    company = db.get(Company, event.company_id)
    snapshot = position_snapshot(db, event.company_id)
    now = datetime.now(UTC)
    event.decision = decision
    event.decided_at = now
    event.decided_by = actor
    if event.alert_id:
        alert = db.get(ResearchAlert, event.alert_id)
        if alert is not None:
            alert.status = "resolved"
            alert.resolved_at = now
    if event.review_id:
        review = db.get(ResearchReview, event.review_id)
        if review is not None:
            review.status = "resolved"
            review.resolved_at = now
            review.resolution_notes = f"Decision tesis viva: {decision}"
    draft = None
    if decision == "actualizar" and thesis is not None:
        draft = db.scalar(
            select(ThesisVersion).where(
                ThesisVersion.company_id == thesis.company_id,
                ThesisVersion.version == thesis.version + 1,
                ThesisVersion.status == "draft",
            )
        )
        if draft is None:
            draft = ThesisVersion(
                tenant_id=thesis.tenant_id,
                company_id=thesis.company_id,
                version=thesis.version + 1,
                status="draft",
                thesis_markdown=(
                    f"{thesis.thesis_markdown}\n\n## Cambio pendiente de incorporar\n\n"
                    f"- Hito: {item.label if item else ''}\n"
                    f"- Supuesto publicado (v{thesis.version}): «{item.source_quote if item else ''}»\n"
                    f"- Evidencia nueva ({event.relation}): «{event.quote}»\n"
                    f"- Fuente: {event.source_url or 'sin URL'}\n"
                    "- Borrador propuesto por tesis viva; requiere aprobacion humana.\n"
                ),
                executive_summary=thesis.executive_summary,
                rating=thesis.rating,
                hypothesis=thesis.hypothesis,
                catalysts=thesis.catalysts,
                invalidation_criteria=thesis.invalidation_criteria,
                invalidation_rules=thesis.invalidation_rules,
            )
            db.add(draft)
            db.flush()
    journal = DecisionJournalEntry(
        tenant_id=event.tenant_id,
        company_id=event.company_id,
        thesis_version_id=thesis.id if thesis else None,
        decision_date=now.date(),
        decision=f"tesis_viva_{decision}",
        rationale=(
            f"Hito «{item.label if item else ''}» de la tesis "
            f"v{thesis.version if thesis else '?'} de "
            f"{company.ticker if company else event.company_id}: {event.relation}. "
            f"Supuesto publicado: «{item.source_quote if item else ''}». "
            f"Cita exacta: «{event.quote}» ({event.source_url or 'sin URL'}). "
            f"Estado {event.state_before} → {event.state_after}. "
            f"Posicion: {snapshot['label']}. Decision: {decision}."
        ),
        what_must_be_true=[item.source_quote] if item and item.source_quote else [],
        status="open",
        metadata_={
            "watch_event_id": event.id,
            "evidence_identity": event.evidence_identity,
            "position": snapshot,
            "draft_version_id": draft.id if draft else None,
        },
    )
    db.add(journal)
    db.flush()
    event.metadata_ = {
        **(event.metadata_ or {}),
        "decision_journal_id": journal.id,
        "draft_version_id": draft.id if draft else None,
        "draft_version": draft.version if draft else None,
    }
    db.commit()
    return {
        "event_id": event.id,
        "decision": decision,
        "journal_id": journal.id,
        "draft_version_id": draft.id if draft else None,
        "draft_version": draft.version if draft else None,
        "position": snapshot,
        "already_decided": False,
    }


def watch_reading(item: ThesisWatchItem, event: ThesisWatchEvent) -> str | None:
    """Matiz de lectura, nunca una nueva decisión ni una corrección de la BD.

    Antes del filtro de formularios, «production was delayed» podía asignarse
    a cualquier 8-K. Una URL o coincidir en la categoría no verifica el hito.
    No se consulta el estado de hoy para juzgar un aviso del pasado.
    """
    quote = (event.quote or "").strip()
    if (
        not quote or not event.state_before or not event.state_after
        or is_generic_market_headline(quote)
        or (event.observed_date and event.created_at and event.observed_date > event.created_at.date())
    ):
        return "unverified"
    if _FILING.search(_norm(item.label).translate(_DASHES)):
        tokens = _content_tokens(item.label) | _content_tokens((item.driver_key or "").replace("_", " "))
        if (
            not _filing_matches(item.label, quote, tokens & _content_tokens(quote))
            or _relation(quote) != event.relation
            or _STATE_BY_RELATION.get(event.relation) != event.state_after
        ):
            return "unverified"
    return "unchanged" if event.state_before == event.state_after else None


def _watch_history(db: Session, items: list[ThesisWatchItem]) -> dict:
    """La ficha y el apéndice leen los mismos eventos de la versión elegida."""
    by_id = {item.id: item for item in items}
    events = list(
        db.scalars(
            select(ThesisWatchEvent)
            .where(ThesisWatchEvent.watch_item_id.in_(by_id.keys()))
            .order_by(ThesisWatchEvent.created_at, ThesisWatchEvent.id)
        ).all()
    ) if items else []
    readings = {event.id: watch_reading(by_id[event.watch_item_id], event) for event in events}
    # Una cita antigua sin acreditar no invalida una actualización posterior.
    latest = {event.watch_item_id: event for event in events}
    needs_review = {
        key for key, event in latest.items()
        if event.state_after == by_id[key].state and readings[event.id] == "unverified"
    }
    return {
        "items": [
            {
                "id": item.id, "watch_key": item.watch_key, "kind": item.kind,
                "label": item.label, "expected_window": item.expected_window,
                "needs_review": item.id in needs_review,
                "state": item.state, "source_quote": item.source_quote,
                "source_url": item.source_url,
                "depends_on": item.depends_on_watch_key,
                "materiality_score": item.materiality_score,
            }
            for item in items
        ],
        "events": [
            {
                "id": event.id, "watch_item_id": event.watch_item_id,
                "kind": by_id[event.watch_item_id].kind if event.watch_item_id in by_id else None,
                "label": by_id[event.watch_item_id].label if event.watch_item_id in by_id else None,
                "assumption": by_id[event.watch_item_id].source_quote if event.watch_item_id in by_id else None,
                "reading": readings[event.id],
                "relation": event.relation, "quote": event.quote,
                "source_url": event.source_url,
                "observed_date": event.observed_date.isoformat() if event.observed_date else None,
                "state_before": event.state_before, "state_after": event.state_after,
                "decision": event.decision,
                "created_at": event.created_at.isoformat() if event.created_at else None,
            }
            for event in events
        ],
    }


def watch_timeline(db: Session, company: Company, *, force: bool = False) -> dict:
    """Hitos + «que cambio desde la publicacion de la vN» para ficha/PDF."""
    thesis = published_thesis(db, company.id)
    if thesis is None:
        return {"ticker": company.ticker, "thesis_version": None,
                "items": [], "events": [], "pending_change": False,
                "note": "sin tesis publicada"}
    items = derive_watch_items(db, thesis, force=force) if (force or watch_enabled()) else list(
        db.scalars(
            select(ThesisWatchItem).where(ThesisWatchItem.thesis_version_id == thesis.id)
        ).all()
    )
    history = _watch_history(db, items)
    return {
        "ticker": company.ticker,
        "thesis_version": thesis.version,
        "published_at": thesis.created_at.isoformat() if thesis.created_at else None,
        **history,
        "pending_change": any(event["decision"] is None for event in history["events"]),
        "note": None if items else f"sin hitos declarados en la v{thesis.version}",
        "position": position_snapshot(db, company.id),
    }


def watch_appendix_markdown(db: Session, company: Company, thesis: ThesisVersion) -> str:
    """Apendice memo/PDF: hitos y que cambio desde la publicacion.

    Lee los hitos de ESTA version (la del memo), no de otra: el contraste de
    evidencia sigue acotado a la publicada vigente en evaluate_watch_evidence.
    """
    items = list(
        db.scalars(
            select(ThesisWatchItem).where(
                ThesisWatchItem.thesis_version_id == thesis.id
            )
        ).all()
    )
    if not items:
        return (
            f"## Hitos de la tesis y qué cambió desde la publicación de la v{thesis.version}\n\n"
            f"Sin hitos declarados en la v{thesis.version}.\n"
        )
    timeline = _watch_history(db, items)
    lines = [
        f"## Hitos de la tesis y qué cambió desde la publicación de la v{thesis.version}",
        "",
    ]
    lines += ["| Hito | Tipo | Ventana esperada | Estado | Supuesto publicado |",
              "|---|---|---|---|---|"]
    for item in timeline["items"]:
        lines.append(
            f"| {item['label']} | {item['kind']} | {item['expected_window'] or 'no declarada'} "
            f"| {'Por revisar' if item['needs_review'] else item['state']} | «{item['source_quote']}» |"
        )
    lines += ["", "### Cambios registrados desde la publicación", ""]
    if not timeline["events"]:
        lines.append("Sin cambios registrados desde la publicación.")
    for event in timeline["events"]:
        if event["reading"] == "unverified":
            status = "Por revisar: la cita no acredita el cambio del hito"
        elif event["reading"] == "unchanged":
            status = f"Sin cambio de estado: {event['state_after']}"
        else:
            status = f"{event['relation']} ({event['state_before']} -> {event['state_after']})"
        lines.append(
            f"- {event['observed_date'] or (event['created_at'] or '')[:10]} · "
            f"{event['label']} · {status}"
            + (f": «{event['quote']}»" if event["quote"] else "")
            + (f" — [Abrir la fuente]({event['source_url']})" if event["source_url"] else "")
            + (f" · decisión: {event['decision']}" if event["decision"] else " · sin decisión")
        )
    return "\n".join(lines) + "\n"
