"""Listas compartibles y carteras modelo (P6), objetivos e informe mensual.

Privacidad: una cartera modelo publica solo símbolos y pesos en porcentaje
(foto congelada al crearla). Nunca importes, cantidades, costes ni la
identidad de cuenta del autor, solo su alias. El enlace es un secreto
portador (SHA-256 guardado, revocable) como el de tesis; con
``visibility=community`` la lista aparece además en la biblioteca de
Comunidad para miembros. Copiar una lista añade símbolos a la watchlist de
quien copia: nunca crea posiciones.

Objetivos: el progreso es declarado por el usuario, no deducido de la
cartera. Informe mensual: solo cifras que existen en snapshots/alertas/
objetivos del tenant; lo que falta se declara, no se rellena con ceros.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import secrets
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.local_date import USER_TIMEZONE, local_today
from app.models import (
    Company,
    FinancialGoal,
    PortfolioDailySnapshot,
    Position,
    ResearchAlert,
    SharedList,
    WatchItem,
)
from app.services import thesis_comments as community
from app.services.community_demo_visibility import (
    demo_visible,
    is_demo_author,
    is_demo_title,
    not_demo_author,
    not_demo_tenant,
    not_demo_title,
)
from app.services.community_thesis_rules import looks_like_ticker
from app.services.position_value import position_base_value
from app.services.thesis_comments import CommentError
from app.services.thesis_social_copy import public_alias
from app.valuation.currency import normalize_currency

TOKEN_PREFIX = "gls_"
MAX_ITEMS = 100
MAX_LISTS_PER_USER = 50
MAX_GOALS_PER_USER = 50
COMMUNITY_PAGE = 30


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _actor(db: Session) -> tuple[int, str]:
    tenant_id, user_id = community._identity(db)
    return tenant_id, str(user_id)


def _watchlist_items(db: Session) -> list[dict]:
    rows = db.scalars(select(WatchItem).order_by(WatchItem.symbol)).all()
    return [{"symbol": row.symbol, "company": row.company, "weight_pct": None}
            for row in rows[:MAX_ITEMS]]


class MixedValuationBases(CommentError):
    def __init__(self) -> None:
        super().__init__(422, "No se pueden calcular pesos conjuntos: las posiciones están valoradas en distintas divisas base.")


def _model_items(db: Session, tenant_id: int | None = None,
                 *, raise_on_empty: bool = True) -> list[dict]:
    items, _total = _model_items_with_total(
        db, tenant_id, raise_on_empty=raise_on_empty)
    return items


def _model_items_with_total(db: Session, tenant_id: int | None = None,
                            *, raise_on_empty: bool = True,
                            ) -> tuple[list[dict], int]:
    """Pesos por posición sobre la exposición bruta en posiciones.

    Base bruta, no patrimonio neto: el denominador es la suma de valores
    absolutos de las posiciones valoradas, así un largo pesa positivo y un
    corto negativo y la suma de pesos es el neto entre el bruto (100 % si
    todo es largo, menos con cortos). El efectivo y la deuda de margen
    quedan fuera a propósito: ni su importe ni su porcentaje salen por la
    cartera pública, y con margen un peso sobre el neto daría cifras por
    encima del 100 % que se leen como si no hubiera apalancamiento.

    Sin valor fiable no hay peso: ``position_base_value`` excluye la
    valoración suspendida y el nativo en otra divisa sin tipo de cambio
    (antes se sumaba tal cual, mezclando unidades). Si las posiciones
    valoradas están en bases distintas, los pesos conjuntos no están
    disponibles: no se suman ni comparan las magnitudes de distintas
    divisas. Si no queda ninguna, crear la cartera modelo es un 422
    honesto, no pesos a partes iguales. Con ``tenant_id`` lee la cartera
    de otro tenant (cartera pública opt-in: el llamador ya comprobó el
    interruptor) cruzando el guard con filtro explícito por ese tenant;
    ``raise_on_empty=False`` devuelve [] para pintar «sin posiciones con
    valor» en vez de un error. Se devuelven como mucho las ``MAX_ITEMS``
    posiciones de mayor peso absoluto, junto al total real: quien pinta o
    copia una cartera pública debe declarar el truncado en vez de
    presentar 100 posiciones como si fueran toda la cartera.
    """
    stmt = (
        select(Company.ticker, Company.name, Position)
        .join(Company, Company.id == Position.company_id)
        .where(Position.quantity != 0)
    )
    if tenant_id is not None:
        stmt = stmt.where(Position.tenant_id == tenant_id).execution_options(
            include_all_tenants=True)
    by_base: dict[str, dict[str, tuple[str | None, Decimal]]] = {}
    gross_by_base: dict[str, Decimal] = {}
    for ticker, name, position in db.execute(stmt).all():
        if not position.base_currency:
            continue
        amount = position_base_value(position)
        if amount is None or amount == 0:
            continue
        # Unidad principal (GBp -> GBP dividiendo): agrupar por el código
        # tal cual mezclaría peniques con libras a x100.
        major, divisor = normalize_currency(position.base_currency)
        if major is None:
            continue
        base, amount = major, amount / divisor
        values = by_base.setdefault(base, {})
        prev_name, prev = values.get(ticker, (name, Decimal("0")))
        values[ticker] = (prev_name or name, prev + amount)
        # Bruto por posición, no por ticker neto: un largo y un corto del
        # mismo valor se compensan en el numerador, no en el denominador.
        gross_by_base[base] = gross_by_base.get(base, Decimal("0")) + abs(amount)
    if not by_base:
        if not raise_on_empty:
            return [], 0
        raise CommentError(
            422, "Tu cartera no tiene valores de mercado para calcular pesos.")
    if len(by_base) > 1:
        raise MixedValuationBases()
    base = next(iter(by_base))
    values = by_base[base]
    gross = gross_by_base[base]
    if gross == 0:
        if not raise_on_empty:
            return [], 0
        raise CommentError(
            422, "Tu cartera no tiene valores de mercado para calcular pesos.")
    items = [
        {"symbol": ticker, "company": name,
         "weight_pct": round(float(amount / gross * 100), 2)}
        for ticker, (name, amount) in values.items() if amount != 0
    ]
    items.sort(key=lambda item: -abs(item["weight_pct"]))
    return items[:MAX_ITEMS], len(items)


def _public(row: SharedList, *, mine: bool = False) -> dict:
    return {
        "id": row.id, "kind": row.kind, "title": row.title,
        "description": row.description, "visibility": row.visibility,
        # Alias aparcado («~…»): interno; sin nombre público viaja vacío.
        "author": public_alias(row.author_username) or "", "items": row.items or [],
        "created_at": community._aware(row.created_at),
        "revoked": row.revoked_at is not None, "mine": mine,
    }


def create(db: Session, kind: str, title: str, description: str,
           visibility: str) -> dict:
    tenant_id, user_id = _actor(db)
    username = db.info.get("username")
    if not username:
        raise CommentError(403, "Elige un nombre de usuario para compartir listas.")
    if kind not in ("watchlist", "model") or visibility not in ("link", "community"):
        raise CommentError(422, "Tipo o visibilidad no válidos.")
    title = (title or "").strip()
    description = (description or "").strip()
    if not title or len(title) > 120 or len(description) > 280:
        raise CommentError(422, "Título o descripción no válidos.")
    count = db.scalar(select(func.count(SharedList.id)).where(
        SharedList.tenant_id == tenant_id, SharedList.user_id == user_id,
        SharedList.revoked_at.is_(None))) or 0
    if count >= MAX_LISTS_PER_USER:
        raise CommentError(429, "Demasiadas listas activas: revoca alguna antes.")
    items = _watchlist_items(db) if kind == "watchlist" else _model_items(db)
    if not items:
        raise CommentError(422, "No hay símbolos que compartir todavía.")
    if kind == "watchlist":
        # Un símbolo inventado en tu watchlist («ZZZZNOPE») no se
        # comparte a la comunidad ni acaba en la watchlist de quien
        # copie la lista: se dice cuál es para que lo quites.
        invalid = [item["symbol"] for item in items
                   if not looks_like_ticker(item["symbol"])]
        if invalid:
            shown = ", ".join(invalid[:5])
            raise CommentError(
                422, f"Tu lista contiene símbolos que no parecen tickers: "
                     f"{shown}. Quítalos de tu lista de seguimiento y "
                     f"vuelve a compartirla.")
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = SharedList(user_id=user_id, author_username=username, kind=kind,
                     title=title, description=description,
                     visibility=visibility, items=items, token_hash=_hash(token))
    db.add(row)
    db.commit()
    db.refresh(row)
    # El token en claro solo viaja en esta respuesta, una vez.
    return {**_public(row, mine=True), "token": token}


def mine(db: Session) -> dict:
    tenant_id, user_id = _actor(db)
    # Sin opt-in tampoco salen tus listas de prueba/E2E: el usuario
    # real veía en «Tus listas» las que se crearon probando. No se
    # borran; con COMMUNITY_DEMO_VISIBLE vuelven (y se revocan).
    visible = (() if demo_visible() else (
        not_demo_author(SharedList.author_username),
        not_demo_title(SharedList.title),
        not_demo_title(SharedList.description),
        not_demo_tenant(SharedList.tenant_id),
    ))
    rows = db.scalars(
        select(SharedList).where(SharedList.tenant_id == tenant_id,
                                 SharedList.user_id == user_id, *visible)
        .order_by(SharedList.id.desc()).limit(MAX_LISTS_PER_USER)).all()
    return {"lists": [_public(row, mine=True) for row in rows]}


def revoke(db: Session, list_id: int) -> dict:
    tenant_id, user_id = _actor(db)
    row = db.scalar(select(SharedList).where(
        SharedList.id == list_id, SharedList.tenant_id == tenant_id,
        SharedList.user_id == user_id).with_for_update())
    if row is None:
        raise CommentError(404, "Lista no disponible.")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        db.commit()
    return {"id": row.id, "revoked": True}


def _by_token(db: Session, token: str) -> SharedList | None:
    if not token.startswith(TOKEN_PREFIX) or not token.isascii() or len(token) > 80:
        return None
    digest = _hash(token)
    row = db.scalar(select(SharedList).where(SharedList.token_hash == digest)
                    .execution_options(include_all_tenants=True))
    if row is None or row.revoked_at is not None or not hmac.compare_digest(row.token_hash, digest):
        return None
    return row


def _is_test_list(db: Session, row: SharedList) -> bool:
    """Lista de prueba por autor, título, descripción o tenant demo."""
    if (is_demo_author(row.author_username) or is_demo_title(row.title)
            or is_demo_title(row.description)):
        return True
    return db.scalar(select(SharedList.id).where(
        SharedList.id == row.id,
        not_demo_tenant(SharedList.tenant_id),
    ).execution_options(include_all_tenants=True)) is None


def public_payload(db: Session, token: str) -> dict | None:
    """Lista para quien tiene el enlace; None = 404 idéntico si no existe,
    está revocada o el token no tiene forma válida. Sin opt-in, una
    lista de prueba tampoco sale por enlace directo a un usuario real."""
    row = _by_token(db, token)
    if row is None or (not demo_visible() and _is_test_list(db, row)):
        return None
    return _public(row)


def _library_visible(tenant_id: int, user_id: str):
    """Lo que la biblioteca puede enseñar a esta persona.

    Sin opt-in demo, ni listas del seed/cuentas de prueba, ni de un
    tenant demo, ni títulos/descripciones de prueba creados probando
    con una cuenta real: eran la biblioteca que veía un usuario nuevo.
    Tampoco lo propio de prueba: no se borra, vuelve con el opt-in.
    ``tenant_id``/``user_id`` se quedan en la firma por los llamadores.
    """
    if demo_visible():
        return True
    return and_(not_demo_author(SharedList.author_username),
                not_demo_title(SharedList.title),
                not_demo_title(SharedList.description),
                not_demo_tenant(SharedList.tenant_id))


def community_library(db: Session) -> dict:
    """Biblioteca comunitaria: listas/carteras modelo que su autor decidió
    mostrar a miembros. Las de solo enlace nunca aparecen aquí."""
    tenant_id, user_id = _actor(db)
    rows = db.scalars(
        select(SharedList).where(SharedList.visibility == "community",
                                 SharedList.revoked_at.is_(None),
                                 _library_visible(tenant_id, user_id))
        .order_by(SharedList.id.desc()).limit(COMMUNITY_PAGE)
        .execution_options(include_all_tenants=True)).all()
    return {"lists": [
        {**_public(row, mine=(row.tenant_id, row.user_id) == (tenant_id, user_id)),
         "items": (row.items or [])[:10], "items_total": len(row.items or [])}
        for row in rows]}


def copy_to_watchlist(db: Session, token: str) -> dict:
    """Añade los símbolos a tu watchlist. Idempotente: los que ya sigues
    cuentan como ya presentes, no duplican ni fallan."""
    _actor(db)
    row = _by_token(db, token)
    if row is None or (not demo_visible() and _is_test_list(db, row)):
        raise CommentError(404, "Lista no disponible.")
    return _copy_row(db, row)


def copy_community_list(db: Session, list_id: int) -> dict:
    """Copia una lista de la biblioteca de Comunidad por su id.

    La biblioteca no expone el token (solo viaja una vez al crearla), así
    que sin esta vía las listas públicas se veían pero no se podían
    copiar sin pedir el enlace al autor. Solo listas con visibilidad
    community y no revocadas: las de solo enlace siguen exigiendo token
    y un id ajeno responde el mismo 404 que uno inexistente."""
    tenant_id, user_id = _actor(db)
    row = db.scalar(select(SharedList).where(
        SharedList.id == list_id, SharedList.visibility == "community",
        SharedList.revoked_at.is_(None),
        _library_visible(tenant_id, user_id),
    ).execution_options(include_all_tenants=True))
    if row is None:
        raise CommentError(404, "Lista no disponible.")
    return _copy_row(db, row)


def _copy_row(db: Session, row: SharedList) -> dict:
    symbols = []
    for item in row.items or []:
        symbol = str(item.get("symbol") or "").strip().upper()
        # Listas antiguas con símbolos inventados: no se copian a la
        # watchlist de nadie.
        if symbol and looks_like_ticker(symbol) and symbol not in symbols:
            symbols.append(symbol)
    # Insensible a mayúsculas: seguir «nvda» ya es seguir NVDA, no un alta.
    existing = {symbol.upper()
                for symbol in db.scalars(select(WatchItem.symbol)).all()}
    added = 0
    companies = {item.get("symbol"): item.get("company") for item in row.items or []}
    for symbol in symbols[:MAX_ITEMS]:
        if symbol in existing:
            continue
        existing.add(symbol)
        db.add(WatchItem(symbol=symbol, company=companies.get(symbol)))
        added += 1
    if added:
        try:
            db.commit()
        except IntegrityError:
            # Carrera con otra copia simultánea: la unique manda y el
            # resultado es el mismo que copiar dos veces seguidas.
            db.rollback()
            added = 0
    return {"added": added, "already": len(symbols[:MAX_ITEMS]) - added,
            "title": row.title}


# --- Objetivos financieros -------------------------------------------------

def _goal(row: FinancialGoal) -> dict:
    target = float(row.target_amount)
    current = float(row.current_amount)
    return {
        "id": row.id, "title": row.title, "target_amount": target,
        "current_amount": current, "currency": row.currency,
        "target_date": row.target_date.isoformat() if row.target_date else None,
        "progress_pct": round(current / target * 100, 1) if target > 0 else None,
        "created_at": community._aware(row.created_at),
    }


def goals(db: Session) -> dict:
    tenant_id, user_id = _actor(db)
    rows = db.scalars(
        select(FinancialGoal).where(FinancialGoal.tenant_id == tenant_id,
                                    FinancialGoal.user_id == user_id)
        .order_by(FinancialGoal.id.desc()).limit(MAX_GOALS_PER_USER)).all()
    return {"goals": [_goal(row) for row in rows]}


def create_goal(db: Session, title: str, target_amount: float,
                current_amount: float, currency: str,
                target_date: date | None) -> dict:
    tenant_id, user_id = _actor(db)
    title = (title or "").strip()
    currency = (currency or "EUR").strip().upper()
    if (not title or len(title) > 120 or not math.isfinite(target_amount)
            or not math.isfinite(current_amount) or target_amount <= 0 or current_amount < 0
            or len(currency) != 3 or not currency.isalpha()):
        raise CommentError(422, "Objetivo no válido.")
    count = db.scalar(select(func.count(FinancialGoal.id)).where(
        FinancialGoal.tenant_id == tenant_id,
        FinancialGoal.user_id == user_id)) or 0
    if count >= MAX_GOALS_PER_USER:
        raise CommentError(429, "Demasiados objetivos.")
    row = FinancialGoal(user_id=user_id, title=title,
                        target_amount=Decimal(str(target_amount)),
                        current_amount=Decimal(str(current_amount)),
                        currency=currency, target_date=target_date)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _goal(row)


def update_goal(db: Session, goal_id: int, current_amount: float) -> dict:
    tenant_id, user_id = _actor(db)
    if not math.isfinite(current_amount) or current_amount < 0:
        raise CommentError(422, "El progreso debe ser un importe finito y no negativo.")
    row = db.scalar(select(FinancialGoal).where(
        FinancialGoal.id == goal_id, FinancialGoal.tenant_id == tenant_id,
        FinancialGoal.user_id == user_id).with_for_update())
    if row is None:
        raise CommentError(404, "Objetivo no disponible.")
    row.current_amount = Decimal(str(current_amount))
    db.commit()
    return _goal(row)


def delete_goal(db: Session, goal_id: int) -> dict:
    tenant_id, user_id = _actor(db)
    row = db.scalar(select(FinancialGoal).where(
        FinancialGoal.id == goal_id, FinancialGoal.tenant_id == tenant_id,
        FinancialGoal.user_id == user_id).with_for_update())
    if row is None:
        raise CommentError(404, "Objetivo no disponible.")
    db.delete(row)
    db.commit()
    return {"deleted": True}


# --- Informe mensual exportable --------------------------------------------

_DECIMAL_ES = str.maketrans(",.", ".,")


def _report_number_es(value: Decimal | int | float | None, *, digits: int = 2, signed: bool = False) -> str:
    if value is None:
        return "N/D"
    amount = Decimal(str(value))
    if not amount.is_finite():
        return "N/D"
    sign = "+" if signed else ""
    spec = f"{sign},.{digits}f"
    return format(amount, spec).translate(_DECIMAL_ES)


def _report_partial_snapshot_label(snapshot: PortfolioDailySnapshot) -> str | None:
    metadata = snapshot.metadata_ if isinstance(snapshot.metadata_, dict) else {}
    if metadata.get("positions_only"):
        return "Valor de posiciones (sin caja)"
    # La cobertura cero por sí sola no distingue un corte vacío o antiguo
    # de un fallo total de valoración; la lista de faltantes sí lo declara.
    coverage = snapshot.pricing_coverage
    if metadata.get("missing_pricing") or (coverage is not None and coverage.is_finite() and 0 < coverage < 1):
        return "Valor parcial"
    return None


def monthly_report(db: Session, month: str) -> dict:
    """Markdown del mes desde snapshots, alertas y objetivos del tenant.

    Sin snapshot del mes no se inventa rentabilidad: se declara la ausencia.
    La variación compara el primer y último snapshot del mes y se etiqueta
    como variación de valor (incluye aportaciones), nunca como rentabilidad.
    Solo se comparan dos cortes distintos de la misma cartera y con la misma moneda base.
    """
    tenant_id, user_id = _actor(db)
    try:
        year, mon = (int(part) for part in month.split("-"))
        start = date(year, mon, 1)
        end = date(year + (mon == 12), mon % 12 + 1, 1)
    except (ValueError, AttributeError):
        raise CommentError(422, "Mes no válido (AAAA-MM).") from None
    snapshots = db.scalars(
        select(PortfolioDailySnapshot).where(
            PortfolioDailySnapshot.snapshot_date >= start,
            PortfolioDailySnapshot.snapshot_date < end)
        .order_by(PortfolioDailySnapshot.snapshot_date,
                  PortfolioDailySnapshot.id)).all()
    # El mes de los snapshots es civil. Para comparar timestamps UTC, cada
    # medianoche local se convierte por separado (puede cambiar el offset).
    alert_start = datetime.combine(start, datetime.min.time(), USER_TIMEZONE).astimezone(UTC)
    alert_end = datetime.combine(end, datetime.min.time(), USER_TIMEZONE).astimezone(UTC)
    alerts = db.scalar(select(func.count(ResearchAlert.id)).where(
        ResearchAlert.created_at >= alert_start,
        ResearchAlert.created_at < alert_end)) or 0
    goal_rows = db.scalars(
        select(FinancialGoal).where(FinancialGoal.tenant_id == tenant_id,
                                    FinancialGoal.user_id == user_id)
        .order_by(FinancialGoal.id)).all()
    lines = [f"# Informe mensual GerarAI — {month}", ""]
    if snapshots:
        first, last = snapshots[0], snapshots[-1]
        first_partial = _report_partial_snapshot_label(first)
        last_partial = _report_partial_snapshot_label(last)
        lines += [
            "## Cartera",
            f"- {first_partial or 'Valor'} al {first.snapshot_date.isoformat()}: "
            f"{_report_number_es(first.total_value_base)} {first.base_currency}",
        ]
        if len(snapshots) > 1:
            lines.append(
                f"- {last_partial or 'Valor'} al {last.snapshot_date.isoformat()}: "
                f"{_report_number_es(last.total_value_base)} {last.base_currency}",
            )
        if len(snapshots) == 1:
            lines.append("- No se calcula la variación: solo hay un corte del mes.")
        elif first.portfolio_id != last.portfolio_id:
            lines.append("- No se calcula la variación: los cortes son de carteras distintas.")
        elif first.base_currency != last.base_currency:
            lines.append("- No se calcula la variación: los cortes tienen distinta moneda base.")
        elif first_partial is not None or last_partial is not None:
            lines.append("- No se calcula la variación: al menos un corte no incluye toda la cartera.")
        else:
            change = _report_number_es(last.total_value_base - first.total_value_base, signed=True)
            lines.append(
                "- Variación de valor en el mes (incluye aportaciones y retiradas, "
                f"no es rentabilidad): {change} {last.base_currency}",
            )
        lines += [f"- Snapshots del mes: {len(snapshots)}", ""]
    else:
        lines += ["## Cartera",
                  "- Sin snapshots de cartera en este mes: no se calcula variación.",
                  ""]
    lines += ["## Alertas", f"- Alertas creadas en el mes: {alerts}", ""]
    lines += [
        f"## Objetivos vigentes (consulta: {local_today().isoformat()})",
        "- No hay un histórico de objetivos por mes.",
    ]
    if goal_rows:
        for row in goal_rows:
            progress = _goal(row)["progress_pct"]
            percentage = _report_number_es(progress, digits=1)
            if percentage != "N/D":
                percentage += " %"
            lines.append(
                f"- {row.title}: {_report_number_es(row.current_amount)} / "
                f"{_report_number_es(row.target_amount)} {row.currency} ({percentage})")
    else:
        lines.append("- Sin objetivos vigentes.")
    lines += ["", "_Investigación personal, no asesoramiento financiero._", ""]
    return {"month": month, "markdown": "\n".join(lines),
            "snapshots": len(snapshots), "alerts": int(alerts)}
