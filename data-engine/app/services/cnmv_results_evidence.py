"""Resultados BME desde la fuente oficial: CNMV Otra Información Relevante.

Hueco que cierra (oleada 2, equipo 8): el conector CNMV OIR
(:mod:`app.services.connectors.cnmv`) parsea los hechos relevantes pero
ningún llamante de producción lo consume, y el calendario de resultados
de emisores BME dependía solo de Yahoo/NASDAQ. Este módulo es la capa
pura que convierte un registro OIR en evidencia utilizable por el aviso
de tesis afectada y por el calendario, sin inventar nada:

- **Identidad de evidencia**: ``cnmv:<NIF>:<número de registro>``. El
  número de registro CNMV es el identificador oficial del documento;
  dos registros con la misma identidad son la misma evidencia aunque
  lleguen por vías distintas (dedup exacto, sin similitud). Sin número
  de registro se usa el hash de la URL oficial del documento; sin
  ninguna de las dos cosas el registro se rechaza (fail-closed).
- **Cita exacta**: el titular y la categoría tal cual los publica la
  CNMV, con enlace al documento oficial y atribución. Cita breve
  enlazada; nunca se reproduce el documento completo.
- **Clasificación**: resultados publicados / anuncio de fecha de
  resultados / otro hecho relevante, por categoría y titular en español.
- **Calendario**: una fecha futura solo entra si el propio anuncio la
  declara explícitamente («resultados … el 12 de febrero de 2027» o
  ``12/02/2027`` junto a «resultados»). Nunca se estima una fecha.
- **Emisor**: el ticker solo sale de la tabla revisada
  (:mod:`app.services.cnmv_mapping`); emisor no revisado → ``ticker``
  None, nunca adivinado por nombre.
- **Frescura visible**: edad del registro y marca ``stale`` pasadas
  72 h, para que la UI no presente como «en directo» algo viejo.
- **Reapertura de tesis**: un aviso ya decidido solo se reabre con una
  identidad de evidencia nueva; la misma evidencia no reabre.

Permisos: información pública oficial de la CNMV; su aviso legal
autoriza la reproducción fiel citando la fuente (verificado 2026-12-12,
sede.cnmv.gob.es nota legal). Se respeta el pacer existente del
conector (1 petición por llamada, cadencia diaria conservadora).
Investigación, no asesoramiento financiero.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.services.cnmv_mapping import issuer_for_nif

SOURCE_LABEL = "CNMV · Otra Información Relevante (hecho relevante oficial)"
ATTRIBUTION = "Fuente: Comisión Nacional del Mercado de Valores (CNMV)"
STALE_AFTER = timedelta(hours=72)

_RESULTS_RE = re.compile(
    r"\b(resultados|informaci[oó]n financiera|informe financiero|"
    r"cuentas (anuales|semestrales)|presentaci[oó]n de resultados)\b",
    re.IGNORECASE,
)
_CALENDAR_RE = re.compile(
    r"\b(calendario|fecha de (publicaci[oó]n|presentaci[oó]n)|"
    r"publicar[aá]|presentar[aá]|anuncia la fecha)\b",
    re.IGNORECASE,
)
_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}
_DATE_ES_RE = re.compile(
    r"\b(\d{1,2})\s+de\s+(" + "|".join(_MONTHS) + r")\s+de\s+(\d{4})\b",
    re.IGNORECASE,
)
_DATE_NUM_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def evidence_identity(filing: dict[str, Any]) -> str | None:
    """Identidad oficial de la evidencia; None si no hay ancla verificable."""
    nif = re.sub(r"[^A-Z0-9]", "", str(filing.get("nif") or "").upper())
    registration = str(filing.get("registration_number") or "").strip()
    if nif and registration.isdigit():
        return f"cnmv:{nif}:{registration}"
    url = str(filing.get("document_url") or "").strip()
    if nif and url.startswith("https://www.cnmv.es/"):
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        return f"cnmv:{nif}:url-{digest}"
    return None


def classify(filing: dict[str, Any]) -> str:
    """``resultados`` | ``calendario_resultados`` | ``otro`` (español oficial)."""
    text = f"{filing.get('category') or ''} {filing.get('title') or ''}"
    if not _RESULTS_RE.search(text):
        return "otro"
    if _CALENDAR_RE.search(text):
        return "calendario_resultados"
    return "resultados"


def announced_results_date(filing: dict[str, Any]) -> date | None:
    """Fecha de resultados solo si el anuncio la declara junto a «resultados».

    Fail-closed: sin fecha explícita en el titular, None. Una fecha en un
    hecho que no anuncia calendario (p. ej. recompra) nunca entra.
    """
    if classify(filing) != "calendario_resultados":
        return None
    title = str(filing.get("title") or "")
    match = _DATE_ES_RE.search(title)
    if match:
        day, month, year = int(match[1]), _MONTHS[_norm(match[2])], int(match[3])
    else:
        match = _DATE_NUM_RE.search(title)
        if not match:
            return None
        day, month, year = int(match[1]), int(match[2]), int(match[3])
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _published_at(filing: dict[str, Any]) -> datetime | None:
    raw = filing.get("published_at")
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def to_evidence(filing: dict[str, Any], *, now: datetime | None = None) -> dict[str, Any] | None:
    """Registro OIR → evidencia citable; None si falta ancla (fail-closed)."""
    identity = evidence_identity(filing)
    published = _published_at(filing)
    title = " ".join(str(filing.get("title") or "").split())
    if identity is None or published is None or not title:
        return None
    issuer = issuer_for_nif(str(filing.get("nif") or ""))
    moment = now or datetime.now(UTC)
    age = moment - published
    kind = classify(filing)
    announced = announced_results_date(filing)
    return {
        "evidence_id": identity,
        "kind": kind,
        "ticker": issuer.ticker if issuer else None,
        "isin": issuer.isin if issuer else None,
        "entity_name": filing.get("entity_name"),
        "nif": filing.get("nif"),
        "cita_exacta": title,
        "categoria": filing.get("category"),
        "document_url": filing.get("document_url"),
        "registration_number": filing.get("registration_number"),
        "published_at": published.isoformat(),
        "source": SOURCE_LABEL,
        "attribution": ATTRIBUTION,
        "age_hours": round(age.total_seconds() / 3600, 2),
        "stale": age > STALE_AFTER,
        "announced_results_date": announced.isoformat() if announced else None,
        "tambien_en": [],
    }


def dedup_evidence(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dedup por identidad de evidencia; conserva la primera y anota el resto."""
    seen: dict[str, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for item in items:
        identity = item.get("evidence_id")
        if not identity:
            continue
        representative = seen.get(identity)
        if representative is None:
            seen[identity] = item
            out.append(item)
            continue
        url = item.get("document_url")
        if url and url != representative.get("document_url"):
            if url not in {e.get("url") for e in representative["tambien_en"]}:
                representative["tambien_en"].append(
                    {"url": url, "fuente": item.get("source"), "fecha": item.get("published_at")}
                )
    return out


def calendar_entries(
    filings: Iterable[dict[str, Any]], *, now: datetime | None = None
) -> list[dict[str, Any]]:
    """Entradas de calendario BME confirmadas por anuncio oficial CNMV.

    Solo anuncios de calendario con fecha explícita y emisor revisado;
    ``confirmed=True`` porque la fecha la declara el propio emisor ante
    la CNMV. Compatible con el modelo EarningsDate (source/cita/enlace).
    """
    entries: list[dict[str, Any]] = []
    for filing in filings:
        evidence = to_evidence(filing, now=now)
        if not evidence or not evidence["ticker"] or not evidence["announced_results_date"]:
            continue
        entries.append(
            {
                "ticker": evidence["ticker"],
                "event_date": evidence["announced_results_date"],
                "confirmed": True,
                "session": None,  # la CNMV no declara franja; nunca se inventa
                "source": "cnmv_oir",
                "source_label": SOURCE_LABEL,
                "source_url": evidence["document_url"],
                "cita_exacta": evidence["cita_exacta"],
                "evidence_id": evidence["evidence_id"],
            }
        )
    unique = {e["evidence_id"]: e for e in entries}
    return sorted(unique.values(), key=lambda e: (e["event_date"], e["ticker"]))


def should_reopen(decided_evidence_ids: Iterable[str], evidence: dict[str, Any]) -> bool:
    """El aviso de tesis solo se reabre con evidencia nueva, nunca la misma."""
    identity = evidence.get("evidence_id")
    return bool(identity) and identity not in set(decided_evidence_ids)
