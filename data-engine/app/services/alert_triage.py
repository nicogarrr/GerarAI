"""Triaje de alertas visibles: severidad que discrimina y dedup real.

Auditoría 2026-12-14 19:02 CET: 4.953 alertas abiertas, 491 «críticas»,
la mayoría sin titular verificable. La severidad guardada nace de reglas
muy distintas (materialidad de revisión, nivel DCA/valoración, regla del
usuario) y no es comparable entre sí; pintarlas tal cual convierte
«crítica» en ruido y el badge en un número increíble.

Este módulo es la proyección de LECTURA (no reescribe filas ni reglas del
usuario):

- «critical» solo si es accionable HOY: estado abierto/reconocido (o
  snooze caducado), disparo reciente (<=14 días), titular concreto,
  fuente verificable (URL de la fuente u observación con fuente y fecha)
  y fecha del hecho. Sin esa evidencia baja a high/medium según lo que
  conste; nunca se inventa la fuente que falta.
- Las oportunidades y resúmenes (DCA, valoración, screener, digest…)
  nunca son «critical»: una oportunidad de compra no invalida una tesis.
  Solo hechos negativos/de riesgo o la regla explícita del usuario
  pueden serlo.
- Decaimiento por edad: abierta sin re-disparo >30 días => como mucho
  low; >90 días => info. Sigue abierta y agrupada, no se borra ni se
  resuelve por la cuenta del sistema.
- Máximo una «critical» por empresa (la más reciente con evidencia);
  el resto de esa empresa baja a high. 491 críticas no son creíbles;
  una por empresa sí es una lista de trabajo.
- Dedup real: mismo hecho disparado por varias reglas (misma empresa,
  familia de alerta y URL fuente, o mismo titular normalizado) se pliega
  en un representante con ``grouped_count``. El badge y la lista cuentan
  representantes, así que ambos cuadran.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlparse

SEVERITIES = ("critical", "high", "medium", "low", "info")
_RANK = {name: index for index, name in enumerate(SEVERITIES)}

CRITICAL_MAX_AGE = timedelta(days=14)
HIGH_MAX_AGE = timedelta(days=30)
LOW_MAX_AGE = timedelta(days=90)

# Tipos que son oportunidad/resumen/seguimiento: jamás «critical» aunque
# su motor los puntúe al máximo (nivel 4 de DCA/valoración = oportunidad).
_NEVER_CRITICAL_PREFIXES = (
    "dca", "valuation", "daily_digest", "session_briefing", "screener",
    "screen_", "savings", "portfolio_data", "earnings_reminder",
    "macro_reminder", "entry_level", "watchlist_digest",
)

_GENERIC_TITLES = frozenset({
    "alerta", "alert", "revision necesaria", "revisión necesaria",
    "noticia material", "sin titulo", "sin título",
})


@dataclass
class TriageRow:
    """Fila mínima para triar; el llamador aporta la evidencia que conoce."""

    id: int
    severity: str
    status: str
    alert_type: str
    title: str
    company_id: int | None = None
    ticker: str | None = None
    headline: str | None = None
    event_form: str | None = None
    source_url: str | None = None
    source_name: str | None = None
    event_date: datetime | None = None
    triggered_at: datetime | None = None
    created_at: datetime | None = None
    snoozed_until: datetime | None = None
    user_rule: bool = False
    observation_source: str | None = None
    observation_date: datetime | None = None
    news_event_id: int | None = None
    # Salida del triaje.
    effective_severity: str = field(default="info")
    grouped_count: int = field(default=0)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _tokens(text: str | None) -> list[str]:
    folded = unicodedata.normalize("NFD", (text or "").casefold())
    plain = "".join(ch for ch in folded if unicodedata.category(ch) != "Mn")
    return re.findall(r"[a-z0-9]+", plain)


def normalize_headline(text: str | None) -> str:
    """Titular comparable: sin tildes, sin prefijo de ticker ni medio final."""
    value = (text or "").strip()
    # «NVDA: titular» / «NVDA titular» es etiqueta del feed, no identidad.
    value = re.sub(r"^\$?[A-Z][A-Z0-9.\-]{0,9}\s*[:\-–]\s+", "", value)
    # Sufijo « - Medio» de agregadores: la misma historia, otro medio.
    value = re.sub(r"\s+-\s+[^-]{2,60}$", "", value)
    return " ".join(_tokens(value))


def _safe_url(value: str | None) -> str | None:
    if not value or not str(value).strip():
        return None
    try:
        parsed = urlparse(str(value).strip())
        host = parsed.hostname
        # Evaluar también el puerto aquí: urllib lo valida al acceder.
        if parsed.port == 0:
            return None
    except ValueError:
        return None
    if parsed.scheme in ("http", "https") and host:
        return str(value).strip()
    return None


def _canonical_url(value: str | None) -> str | None:
    url = _safe_url(value)
    if not url:
        return None
    parsed = urlparse(url)
    # La SEC usa /ix?doc=... para documentos distintos. Solo se ignoran
    # parámetros de campaña, no el identificador ni las mayúsculas de la ruta.
    params = [
        (key, val) for key, val in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in ("gclid", "fbclid", "msclkid")
    ]
    query = urlencode(sorted(params, key=lambda pair: pair[0]))
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.hostname}{port}{parsed.path.rstrip('/')}?{query}"


def _evidence_headline(row: TriageRow) -> str:
    if row.headline and row.headline.strip():
        return row.headline.strip()
    if "news" not in row.alert_type.lower():
        return row.title.strip()
    # En noticias el título genérico de la regla no es el del hecho.
    # Las antiguas sí podían llevarlo incrustado (igual que la tarjeta).
    if row.alert_type != "tracked_news":
        return ""
    match = re.match(r"^(?:Noticia sobre|News about) [^:]+:\s*(.+)$", row.title.strip(), re.I)
    return match.group(1).strip() if match else ""


def _headline_ok(row: TriageRow) -> bool:
    if row.event_form:
        return True
    text = _evidence_headline(row)
    if normalize_headline(text) in _GENERIC_TITLES:
        return False
    return len(_tokens(text)) >= 3


def _evidence(row: TriageRow) -> tuple[bool, bool]:
    """(fuente verificable, alguna fuente declarada)."""
    if _safe_url(row.source_url):
        return True, True
    if row.observation_source and (row.observation_date or row.triggered_at):
        return True, True
    if row.source_name and str(row.source_name).strip():
        return False, True
    return False, False


def _age(row: TriageRow, now: datetime) -> timedelta | None:
    at = _aware(row.event_date) or _aware(row.triggered_at) or _aware(row.created_at)
    if at is None:
        return None
    return now - at


def _cap(severity: str, cap: str) -> str:
    return severity if _RANK[severity] >= _RANK[cap] else cap


def effective_severity(row: TriageRow, now: datetime) -> str:
    """Severidad visible de una alerta; nunca sube la guardada."""
    severity = row.severity if row.severity in _RANK else "info"
    if severity == "info":
        return "info"
    actionable = row.status == "acknowledged" or is_open(row, now)
    if not actionable:
        # Resuelta/silenciada: historial, no urgencia. Se conserva salvo
        # desconocida (ya info); el badge ni la cuenta.
        return severity
    age = _age(row, now)
    if age is None or age < timedelta(0):
        # Sin fecha del hecho (o futura) no hay urgencia afirmable.
        severity = _cap(severity, "low")
    elif age > LOW_MAX_AGE:
        severity = _cap(severity, "info")
    elif age > HIGH_MAX_AGE:
        severity = _cap(severity, "low")
    elif age > CRITICAL_MAX_AGE:
        severity = _cap(severity, "high")

    if severity == "critical":
        alert_type = (row.alert_type or "").lower()
        verifiable, declared = _evidence(row)
        never = alert_type.startswith(_NEVER_CRITICAL_PREFIXES) and not row.user_rule
        if never or not _headline_ok(row) or not verifiable:
            # Sin titular/fuente verificable no es crítica accionable:
            # high si al menos hay fuente declarada y titular; si no,
            # medium de seguimiento.
            severity = "high" if (declared and _headline_ok(row) and not never) else "medium"
            if never:
                severity = "high"
            # La edad ya aplicada arriba no se pierde al bajar de crítica.
            if age is not None and age > HIGH_MAX_AGE:
                severity = _cap(severity, "low")
            if age is not None and age > LOW_MAX_AGE:
                severity = "info"
    if severity == "high" and not _headline_ok(row):
        severity = "medium"
    if row.status == "acknowledged":
        severity = _cap(severity, "medium")
    return severity


def _family(alert_type: str) -> str:
    value = (alert_type or "").lower()
    if value in ("tracked_news", "news_material_update", "news", "news_alert"):
        return "news"
    if value.startswith("insider"):
        return "insider"
    if "filing" in value or value in ("new_filing", "earnings_release"):
        return "filing"
    return value


def dedup_key(row: TriageRow) -> tuple:
    """Identidad del hecho, no de la fila: varias reglas, un aviso."""
    company = row.company_id if row.company_id is not None else (row.ticker or "")
    family = _family(row.alert_type)
    url = _canonical_url(row.source_url)
    if url:
        # Solo productores del mismo hecho documental comparten identidad.
        # Dos condiciones de precio o una valoración pueden enlazar la
        # misma ficha de cotización y exigir acciones independientes.
        kind = row.alert_type.lower()
        document = family == "news" or kind == "thesis_invalidation"
        return (company, "url", "news" if document else kind, url)
    if row.news_event_id is not None:
        return (company, "news", row.news_event_id)
    headline = normalize_headline(_evidence_headline(row))
    if headline:
        return (company, family, "headline", headline)
    return (company, family, "id", row.id)


def is_open(row: TriageRow, now: datetime) -> bool:
    until = _aware(row.snoozed_until)
    return row.status == "open" or (row.status == "snoozed" and until is not None and until <= now)


def triage(rows: list[TriageRow], now: datetime | None = None) -> list[TriageRow]:
    """Representantes deduplicados, ordenados por severidad efectiva.

    Dentro de un duplicado se prioriza una copia abierta. Entre las
    abiertas manda la severidad efectiva más alta y, a
    igualdad, el disparo más reciente: el representante es el que el
    usuario debe leer, y ``grouped_count`` dice cuántas copias plegó.
    """
    now = _aware(now) or datetime.now(UTC)
    for row in rows:
        row.effective_severity = effective_severity(row, now)
        row.grouped_count = 0

    def sort_key(row: TriageRow) -> tuple:
        at = _aware(row.triggered_at) or _aware(row.created_at)
        return (_RANK[row.effective_severity], -(at.timestamp() if at else 0), -row.id)

    representatives: dict[tuple, TriageRow] = {}
    for row in sorted(rows, key=lambda item: (not is_open(item, now), sort_key(item))):
        key = dedup_key(row)
        existing = representatives.get(key)
        if existing is None:
            representatives[key] = row
        else:
            existing.grouped_count += 1

    result = sorted(representatives.values(), key=sort_key)
    # Una crítica por empresa: las demás bajan a high (siguen visibles y
    # agrupadas bajo su empresa, pero no inflan el recuento crítico).
    seen_critical: set[object] = set()
    for row in result:
        if row.effective_severity != "critical" or not is_open(row, now):
            continue
        company = row.company_id if row.company_id is not None else (row.ticker or f"row:{row.id}")
        if company in seen_critical:
            row.effective_severity = "high"
        else:
            seen_critical.add(company)
    return sorted(result, key=sort_key)
