"""Referencia normalizada de instrumentos (seed FinanceDatabase + OpenFIGI).

El resolver la consulta primero: un ticker pedido se normaliza
(strip().upper()) y se busca en ``instrument_references``. Si hay fila con
FIGI, se expande a todos los tickers que comparten ese FIGI (o el
compositeFIGI): asi un renombre por corporate action (ticker viejo y nuevo
con el mismo FIGI) resuelve a la misma Company. Si no hay fila, el caller
sigue con el fallback de sufijos exacto igual que hoy.

Honestidad: un instrumento desconocido sigue siendo desconocido (None /
lista vacia) con motivo explicito; ningun campo se inventa. Los campos que
FinanceDatabase no trae se guardan como NULL, nunca como "Unknown". El ISIN
solo se guarda si es canonico ISO 6166 (``app.services.isin``); un ISIN
truncado o con el digito de control cambiado es desconocido, no identidad.

Calidad entre proveedores: una identidad ya conocida (ISIN/FIGI/CUSIP/
SEDOL) nunca se sobrescribe en silencio cuando otro proveedor discrepa, y
un snapshot con ``as_of`` mas antiguo nunca pisa uno mas nuevo. Ambas
cosas se devuelven como discrepancias con procedencia (fuente y fecha de
cada lado) para revision; el dato canonico guardado no se toca.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import InstrumentReference
from app.services.isin import canonical_isin

# Campos de identidad: si dos proveedores discrepan, manda revision, no
# la ultima ingesta. El resto (nombre, sector...) si se actualiza.
IDENTITY_FIELDS: tuple[str, ...] = (
    "isin",
    "figi",
    "composite_figi",
    "shareclass_figi",
    "cusip",
    "sedol",
)


# Clase de accion US: el master/Finnhub la nombra con punto (BRK.B, BF.B),
# FinanceDatabase/Yahoo/EDGAR con guion (BRK-B) y NYSE/prensa con barra
# (BRK/B). Son la MISMA seguridad; la letra es la identidad, el separador
# no. Sin canonicalizar, la fila de referencia BRK-B nunca casaba con la
# Company BRK.B y el cruce 13F por CUSIP quedaba sin identificador (o, si
# alguien «arreglaba» quitando el sufijo, casaba con la clase contraria).
# Solo A/B, como company_resolver: un sufijo de una letra tras punto puede
# ser bolsa (ABC.L Londres) y no debe reescribirse.
_SHARE_CLASS_TICKER = re.compile(r"^([A-Z0-9]{1,5})[-./]([AB])$")


def share_class_key(ticker: str | None) -> tuple[str, str] | None:
    """(base, letra) si el ticker nombra una clase A/B con separador, o None."""
    match = _SHARE_CLASS_TICKER.fullmatch((ticker or "").strip().upper())
    return (match.group(1), match.group(2)) if match else None


def normalize_ticker(ticker: str) -> str:
    """Normaliza un ticker: strip + upper y clase US a la forma del master.

    BRK-B y BRK/B -> BRK.B (misma clase, otro separador). BRK.A sigue
    siendo otra seguridad: la letra nunca se toca ni se descarta.
    """
    normalized = ticker.strip().upper()
    key = share_class_key(normalized)
    return f"{key[0]}.{key[1]}" if key else normalized


def reference_ticker_candidates(ticker: str) -> list[str]:
    """Formas con las que una fila de referencia puede nombrar este ticker.

    Exacta/canonical primero y despues las variantes de separador de la
    MISMA clase (filas ya ingeridas con guion antes de canonicalizar).
    Nunca incluye la clase contraria: BRK.B no prueba BRK-A.
    """
    raw = (ticker or "").strip().upper()
    if not raw:
        return []
    candidates = [normalize_ticker(raw)]
    key = share_class_key(raw)
    if key:
        for separator in (".", "-", "/"):
            form = f"{key[0]}{separator}{key[1]}"
            if form not in candidates:
                candidates.append(form)
    if raw not in candidates:
        candidates.append(raw)
    return candidates


def same_share_class_ticker(left: str | None, right: str | None) -> bool:
    """True si ambos tickers nombran la misma seguridad (separador aparte)."""
    if not left or not right:
        return False
    return normalize_ticker(left) == normalize_ticker(right)


def normalize_text(value: object) -> str | None:
    """'' / 'nan' / 'none' / 'unknown' -> None. Todo lo demas: strip o None si vacio.

    FinanceDatabase deja celdas vacias y placeholders de curacion ("nan",
    "Unknown"); guardarlos tal cual afirmaria un dato que la fuente no da.
    NULL = "la fuente no lo declara".
    """
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "null", "unknown", "n/a", "-"}:
        return None
    return text


def normalize_row(raw: dict, *, as_of: date, source: str = "financedatabase") -> dict | None:
    """Normaliza una fila cruda de FinanceDatabase a columnas del modelo.

    Devuelve None si no hay simbolo utilizable (fila inservible, se salta
    con motivo, nunca se inventa un ticker). Los FIGI/CUSIP se normalizan
    a upper sin espacios; vacios -> None. El ISIN ademas debe ser canonico
    ISO 6166: si el proveedor trae uno truncado o con checksum invalido,
    la fila sigue valiendo por ticker pero el ISIN queda None.
    """
    symbol = normalize_text(raw.get("symbol") or raw.get("ticker"))
    if not symbol:
        return None
    ticker = normalize_ticker(symbol)
    if not ticker or len(ticker) > 40:
        return None

    def _code(key: str, width: int) -> str | None:
        val = normalize_text(raw.get(key))
        if not val:
            return None
        cleaned = val.strip().upper().replace(" ", "")
        if not cleaned or len(cleaned) > width:
            return None
        return cleaned

    return {
        "ticker_normalized": ticker,
        "figi": _code("figi", 12),
        "composite_figi": _code("composite_figi", 12),
        "shareclass_figi": _code("shareclass_figi", 12),
        "isin": canonical_isin(normalize_text(raw.get("isin"))),
        "cusip": _code("cusip", 9),
        "sedol": _code("sedol", 7),
        "name": normalize_text(raw.get("name")),
        "exchange": normalize_text(raw.get("exchange")),
        "mic": normalize_text(raw.get("mic") or raw.get("mic_code")),
        "sector": normalize_text(raw.get("sector")),
        "industry": normalize_text(raw.get("industry")),
        "country": normalize_text(raw.get("country")),
        "currency": normalize_text(raw.get("currency")),
        "as_of": as_of,
        "source": source,
    }


def names_by_cusip(db: Session, cusips: list[str]) -> dict[str, str]:
    """Nombre legible del emisor por CUSIP exacto (referencia registrada).

    El nameOfIssuer del 13F viene truncado por la SEC («TAIWAN SEMICONDUCTOR
    MANUFAC»); la referencia de instrumentos trae el nombre completo. Solo se
    sustituye por CUSIP exacto, nunca por parecido de nombre; sin referencia,
    el llamador conserva el nombre tal cual del filing.
    """
    wanted = sorted({c.strip().upper() for c in cusips if c and c.strip()})
    if not wanted:
        return {}
    try:
        rows = db.scalars(
            select(InstrumentReference).where(InstrumentReference.cusip.in_(wanted))
        ).all()
    except Exception:
        # Tabla aun sin migrar (DB anterior a 0047): sin referencia, fallback intacto.
        return {}
    out: dict[str, str] = {}
    for row in rows:
        if row.cusip and row.name:
            out.setdefault(row.cusip.strip().upper(), row.name)
    return out


def get_by_ticker(db: Session, ticker: str) -> InstrumentReference | None:
    """Fila de referencia por ticker normalizado, o None si es desconocido."""
    candidates = reference_ticker_candidates(ticker)
    if not candidates:
        return None
    try:
        rows = {
            row.ticker_normalized: row
            for row in db.scalars(
                select(InstrumentReference).where(
                    InstrumentReference.ticker_normalized.in_(candidates)
                )
            ).all()
        }
        # La forma canonica/exacta manda; la variante con guion es la fila
        # ya ingerida de la misma clase, nunca la clase contraria.
        for candidate in candidates:
            if candidate in rows:
                return rows[candidate]
        return None
    except Exception:
        # Tabla aun sin migrar (DB anterior a 0047): el seam degrada a
        # "sin referencia" y el resolver sigue con el fallback intacto.
        return None


def get_by_figi(db: Session, figi: str) -> list[InstrumentReference]:
    """Todas las filas que comparten un FIGI (historial de renombres)."""
    normalized = figi.strip().upper()
    if not normalized:
        return []
    try:
        return list(
            db.scalars(
                select(InstrumentReference).where(InstrumentReference.figi == normalized)
            ).all()
        )
    except Exception:
        return []


def get_by_isin(db: Session, isin: str) -> list[InstrumentReference]:
    """Todas las filas con ese ISIN canonico (listados de la misma seguridad).

    Un ISIN no canonico (truncado, checksum invalido) no consulta la BD:
    no puede identificar nada y devolver filas por parecido seria inventar
    identidad. Sin filas -> [] (desconocido honesto).
    """
    canonical = canonical_isin(isin)
    if canonical is None:
        return []
    try:
        return list(
            db.scalars(
                select(InstrumentReference).where(
                    InstrumentReference.isin == canonical
                )
            ).all()
        )
    except Exception:
        return []


def figi_sibling_tickers(db: Session, row: InstrumentReference):
    """Generador de tickers que comparten figi o composite_figi con ``row``.

    Nucleo compartido de la expansion por identidad FIGI (antes copiada en
    company_resolver). Es un generador a proposito: si la base falla a mitad,
    el caller conserva lo ya emitido (politica "parcial" de sibling_tickers)
    o descarta todo (politica "todo o nada" de company_resolver) sin duplicar
    las dos consultas.
    """
    if row.figi:
        for sib in db.scalars(
            select(InstrumentReference).where(InstrumentReference.figi == row.figi)
        ).all():
            yield sib.ticker_normalized
    if row.composite_figi:
        for sib in db.scalars(
            select(InstrumentReference).where(
                InstrumentReference.composite_figi == row.composite_figi
            )
        ).all():
            yield sib.ticker_normalized


def sibling_tickers(db: Session, ticker: str) -> list[str]:
    """Tickers candidatos para un pedido via identidad FIGI estable.

    - Sin fila de referencia -> [] (desconocido; el caller usa el fallback).
    - Fila sin FIGI -> [propio ticker] (solo normalizacion de caja/espacios).
    - Fila con FIGI -> todos los tickers que comparten figi o composite_figi
      (renombre por corporate action: viejo y nuevo apuntan al mismo FIGI).
    """
    row = get_by_ticker(db, ticker)
    if row is None:
        return []
    candidates: set[str] = {row.ticker_normalized}
    figis = {f for f in (row.figi, row.composite_figi) if f}
    if not figis:
        return sorted(candidates)
    try:
        candidates.update(figi_sibling_tickers(db, row))
    except Exception:
        return sorted(candidates)
    return sorted(candidates)


def _discrepancy(
    ticker: str,
    kind: str,
    field: str,
    existing: InstrumentReference | None,
    incoming_value: Any,
    payload: dict,
) -> dict[str, Any]:
    """Discrepancia auditable: que discrepa, con fuente y fecha de cada lado."""
    incoming_as_of = payload.get("as_of")
    return {
        "ticker": ticker,
        "kind": kind,
        "field": field,
        "existing": getattr(existing, field, None) if existing is not None else None,
        "incoming": incoming_value,
        "existing_source": existing.source if existing is not None else None,
        "incoming_source": payload.get("source"),
        "existing_as_of": (
            existing.as_of.isoformat()
            if existing is not None and existing.as_of is not None
            else None
        ),
        "incoming_as_of": (
            incoming_as_of.isoformat()
            if isinstance(incoming_as_of, date)
            else incoming_as_of
        ),
    }


def upsert_rows(
    db: Session, rows: list[dict], *, commit: bool = True
) -> dict[str, Any]:
    """Inserta/actualiza filas ya normalizadas. Idempotente por ticker.

    Devuelve {"inserted", "updated", "skipped", "skipped_stale",
    "discrepancies"}. Nunca inventa: las filas sin ticker_normalized se
    cuentan como skipped. Reglas de calidad entre proveedores:

    - ISIN entrante no canonico: no se guarda (queda el conocido o NULL)
      y se reporta como discrepancia ``isin_no_canonico``.
    - Identidad conocida que otro proveedor contradice: se conserva la
      guardada y se reporta ``identidad_discrepante`` con la procedencia
      de ambos lados; el resto de campos si se actualiza.
    - Snapshot con ``as_of`` anterior al guardado: no pisa nada (ni
      nombre ni sector), se cuenta en ``skipped_stale`` y se reporta
      ``snapshot_antiguo``. Sin ``as_of`` entrante no hay antiguedad que
      comparar y se aplica la regla historica.
    """
    inserted = 0
    updated = 0
    skipped = 0
    skipped_stale = 0
    discrepancies: list[dict[str, Any]] = []
    for raw_payload in rows:
        payload = dict(raw_payload)
        ticker = payload.get("ticker_normalized")
        if not ticker:
            skipped += 1
            continue
        # Filas que entran por otra via que normalize_row (BRK-B) se guardan
        # en la forma del master (BRK.B) para que el cruce exacto case.
        ticker = normalize_ticker(str(ticker))
        payload["ticker_normalized"] = ticker
        existing = db.scalar(
            select(InstrumentReference).where(
                InstrumentReference.ticker_normalized == ticker
            )
        )
        if payload.get("isin") is not None:
            canonical = canonical_isin(payload["isin"])
            if canonical is None:
                discrepancies.append(
                    _discrepancy(
                        ticker, "isin_no_canonico", "isin", existing,
                        payload["isin"], payload,
                    )
                )
            payload["isin"] = canonical
        if existing is None:
            db.add(InstrumentReference(**payload))
            inserted += 1
            continue
        incoming_as_of = payload.get("as_of")
        if (
            isinstance(incoming_as_of, date)
            and existing.as_of is not None
            and incoming_as_of < existing.as_of
        ):
            skipped_stale += 1
            discrepancies.append(
                _discrepancy(
                    ticker, "snapshot_antiguo", "as_of", existing,
                    incoming_as_of.isoformat(), payload,
                )
            )
            continue
        # Pre-deteccion: con discrepancia de identidad, la procedencia
        # guardada (source/as_of) sigue siendo la de la identidad canonica,
        # no la del proveedor que discrepa, aunque otros campos se actualicen.
        identity_discrepancy = any(
            payload.get(field) is not None
            and getattr(existing, field) is not None
            and getattr(existing, field) != payload[field]
            for field in IDENTITY_FIELDS
        )
        changed = False
        for key, value in payload.items():
            if key == "ticker_normalized":
                continue
            if identity_discrepancy and key in {"source", "as_of"}:
                continue
            # Una ausencia en la fuente nunca borra un dato ya conocido:
            # que esta ingesta no traiga FIGI/ISIN/sector no significa que
            # el instrumento lo haya perdido.
            if value is None:
                continue
            current = getattr(existing, key)
            if current == value:
                continue
            if key in IDENTITY_FIELDS and current is not None:
                # Discrepancia de identidad entre proveedores: la cifra
                # canonica guardada no se sustituye en silencio. Un cambio
                # legitimo (corporate action) entra por revision, no por
                # ser la ultima ingesta en llegar.
                discrepancies.append(
                    _discrepancy(
                        ticker, "identidad_discrepante", key, existing,
                        value, payload,
                    )
                )
                continue
            setattr(existing, key, value)
            changed = True
        if changed:
            updated += 1
    if commit:
        db.commit()
    else:
        db.flush()
    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "skipped_stale": skipped_stale,
        "discrepancies": discrepancies,
    }
