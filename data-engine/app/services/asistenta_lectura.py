"""Lectura de Asistenta: tesis, cartera, alertas y resumen (solo lectura).

El cliente de Asistenta existia contra un contrato de papel: estos payloads
son la contraparte. Reglas, todas fail-closed:

- APAGADO por defecto: sin ASISTENTA_LECTURA_ENABLED no se sirve nada (404,
  como si el endpoint no existiera; Asistenta lo distingue de "sin datos").
- Secreto PROPIO de lectura (ASISTENTA_LECTURA_SECRET, >=32), distinto del
  de vinculacion Telegram y del de resumen (ASISTENTA_RESUMEN_SECRET). Sin
  secreto, 503. La activacion (flags + secretos en ambos lados) la ordena
  el dueno; este modulo no activa nada.
- Firma v2 que ata metodo y ruta: HMAC-SHA256(secreto,
  f"{timestamp}.GET.{ruta}.") con ventana de +-120 s. Una firma capturada
  para /tesis no vale para /cartera, y la firma vieja de /link (solo
  timestamp) no vale aqui.
- Los datos son los del dueno del chat vinculado y confirmado
  (TelegramChatBinding). Sin vinculo, o con mas de uno (ambiguo para un
  secreto unico), 403: nunca se adivina de quien es la cartera.
- Solo tesis PUBLICADAS, ultima version por empresa; topes 50/200/20/5
  como los del cliente. Lo que no se sabe en EUR no se inventa: sin
  market_value_base no hay valor_eur ni peso ni total.
"""
import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.entities import (
    Company,
    Position,
    ResearchAlert,
    TelegramChatBinding,
    ThesisVersion,
)

from app.services.position_value import position_base_value, weight_pct_from_gross

WINDOW_SECONDS = 120
MAX_TESIS = 50
MAX_POSICIONES = 200
MAX_ALERTAS = 20
MAX_RESUMEN = 5

_SEVERIDAD = {"critical": "critical", "high": "critical", "medium": "warn", "low": "info"}


def verify_read_proof(secret: str | None, method: str, path: str,
                      timestamp: str, signature: str) -> None:
    if not secret or len(secret) < 32:
        raise HTTPException(503, "Lectura de Asistenta sin configurar")
    try:
        seconds = int(timestamp)
    except (TypeError, ValueError) as exc:
        raise HTTPException(401, "Firma de lectura no valida") from exc
    if abs(datetime.now(UTC).timestamp() - seconds) > WINDOW_SECONDS:
        raise HTTPException(401, "Firma de lectura caducada")
    expected = hmac.new(
        secret.encode(),
        f"{timestamp}.{method.upper()}.{path}.".encode(),
        hashlib.sha256,
    ).hexdigest()
    # compare en bytes: una cabecera no-ASCII no debe dar 500 (ver telegram_link).
    if not hmac.compare_digest(signature.encode("utf-8", "replace"), expected.encode()):
        raise HTTPException(401, "Firma de lectura no valida")


def owner_tenant(db: Session) -> int:
    bindings = db.scalars(select(TelegramChatBinding)).all()
    if len(bindings) != 1 or bindings[0].tenant_id is None:
        raise HTTPException(403, "Sin chat vinculado confirmado para la lectura")
    return bindings[0].tenant_id


def _latest_published(db: Session, tenant: int) -> list[tuple[ThesisVersion, Company]]:
    rows = db.execute(
        select(ThesisVersion, Company)
        .join(Company, Company.id == ThesisVersion.company_id)
        .where(ThesisVersion.tenant_id == tenant, ThesisVersion.status == "published")
        .order_by(ThesisVersion.company_id, ThesisVersion.version.desc())
    ).all()
    seen: set[int] = set()
    out: list[tuple[ThesisVersion, Company]] = []
    for thesis, company in rows:
        if company.id in seen:
            continue
        seen.add(company.id)
        out.append((thesis, company))
    out.sort(key=lambda tc: tc[0].updated_at or tc[0].created_at, reverse=True)
    return out


def _iso(value) -> str | None:
    return value.isoformat() if value is not None else None


def tesis_payload(db: Session, tenant: int) -> dict:
    items = []
    for thesis, company in _latest_published(db, tenant)[:MAX_TESIS]:
        item = {
            "id": str(thesis.id),
            "titulo": f"{company.name} ({company.ticker})",
            "ticker": company.ticker,
            "estado": thesis.status,
            "actualizada_en": _iso(thesis.updated_at),
        }
        resumen = " ".join((thesis.executive_summary or "").split())[:600]
        if resumen:
            item["resumen"] = resumen
        items.append(item)
    return {"version": 1, "tesis": items}


def cartera_payload(db: Session, tenant: int) -> dict:
    # Una sola lectura por tandas para calcular EUR sobre todas las posiciones;
    # el tope del cliente limita el detalle, no el saldo ni el denominador.
    statement = (
        select(Position, Company.ticker, Company.name)
        .join(Company, Company.id == Position.company_id)
        .where(Position.tenant_id == tenant, Position.quantity != 0)
        .order_by(Position.id)
        .execution_options(yield_per=MAX_POSICIONES)
    )
    detalle: list[tuple[dict, Decimal | None]] = []
    total = bruto = Decimal(0)
    completo = True
    count = 0
    actualizado: datetime | None = None
    thesis_id = {
        company.id: str(thesis.id)
        for thesis, company in _latest_published(db, tenant)
    }
    for pos, ticker, nombre in db.execute(statement):
        count += 1
        valor = position_base_value(pos, "EUR")
        if valor is None:
            completo = False
        else:
            total += valor
            bruto += abs(valor)
        if pos.updated_at and (actualizado is None or pos.updated_at > actualizado):
            actualizado = pos.updated_at
        if count > MAX_POSICIONES:
            continue
        item: dict = {"ticker": ticker, "nombre": nombre, "cantidad": float(pos.quantity)}
        if valor is not None:
            item["valor_eur"] = float(round(valor, 2))
        if pos.company_id in thesis_id:
            item["tesis_id"] = thesis_id[pos.company_id]
        detalle.append((item, valor))

    # Aunque el valor desconocido no se muestre, no se publica un total ni
    # pesos parciales. El total es neto firmado; los pesos usan el bruto.
    if completo:
        for item, valor in detalle:
            if valor is not None and (peso := weight_pct_from_gross(valor, bruto)) is not None:
                item["peso_pct"] = peso
    payload: dict = {"version": 1, "posiciones": [item for item, _ in detalle]}
    if completo and count:
        payload["valor_total_eur"] = float(round(total, 2))
    if count > MAX_POSICIONES:
        payload.update({"posiciones_truncadas": True, "posiciones_totales": count})
    if actualizado is not None:
        payload["actualizado_en"] = _iso(actualizado)
    return payload


def _open_alerts(db: Session, tenant: int, limit: int) -> list[ResearchAlert]:
    return list(db.scalars(
        select(ResearchAlert)
        .where(ResearchAlert.tenant_id == tenant, ResearchAlert.status == "open")
        .order_by(
            func.coalesce(ResearchAlert.last_triggered_at, ResearchAlert.created_at).desc(),
            ResearchAlert.id.desc(),
        )
        .limit(limit)
    ))


def alertas_payload(db: Session, tenant: int) -> dict:
    items = []
    for alert in _open_alerts(db, tenant, MAX_ALERTAS):
        item = {
            "id": str(alert.id),
            "titulo": alert.title,
            "severidad": _SEVERIDAD.get(alert.severity, "info"),
            "fecha": _iso(alert.last_triggered_at or alert.created_at),
        }
        texto = " ".join((alert.message or "").split())[:800]
        if texto:
            item["texto"] = texto
        items.append(item)
    return {"version": 1, "alertas": items}


def resumen_payload(db: Session, tenant: int) -> dict:
    """Solo novedades: alertas abiertas graves y tesis publicadas esta semana."""
    items: list[dict] = []
    for alert in _open_alerts(db, tenant, MAX_RESUMEN):
        if _SEVERIDAD.get(alert.severity) != "critical":
            continue
        items.append({
            "title": alert.title,
            "kind": "alerta",
            "note": " ".join((alert.message or "").split())[:160],
        })
    desde = datetime.now(UTC) - timedelta(days=7)
    for thesis, company in _latest_published(db, tenant):
        if len(items) >= MAX_RESUMEN:
            break
        cuando = thesis.updated_at or thesis.created_at
        if cuando is None:
            continue
        if cuando.tzinfo is None:
            cuando = cuando.replace(tzinfo=UTC)
        if cuando < desde:
            continue
        items.append({
            "title": f"{company.name} ({company.ticker})",
            "kind": "novedad",
            "note": " ".join((thesis.executive_summary or "").split())[:160],
            "ticker": company.ticker,
        })
    return {"version": 1, "items": items[:MAX_RESUMEN]}
