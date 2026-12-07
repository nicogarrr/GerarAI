"""Aviso agregado cuando empresas entran en un screener guardado.

El descubrimiento hoy es pasivo: hay que abrir el screener y mirar. Pero el
trabajo ya esta hecho: ``ScreenerService.run_saved`` devuelve
``new_match_company_ids`` (primera entrada, con re-entrada tras salir; la
permanencia no cuenta) y el paso 5 del refresh lo ejecuta para cada
``SavedScreen`` activo. Este modulo convierte esa senal en UN aviso por
screener y dia de mercado, no uno por empresa: un screener amplio (p. ej.
35 large caps) no puede generar 35 avisos en un refresco.

La deduplicacion tiene dos capas, ambas ya existentes en el repo:

- Por pantalla+empresa: ``run_saved`` solo marca como nueva la primera
  entrada (``SavedScreenMatch`` inexistente o inactivo). Una empresa que
  sigue coincidiendo no vuelve a avisar; si sale y vuelve a entrar, si.
- Por pantalla+dia: la huella del aviso agregado es
  ``screen_new_matches:{saved_screen_id}:{as_of}``. Un segundo refresco el
  mismo dia con mas entradas nuevas actualiza EL MISMO aviso (los tickers
  se acumulan en ``metadata_["screen"]``) y Telegram no reenvia: el claim
  de ``AlertDelivery`` ya esta en ``delivered``.

El aviso se crea con ``ReviewAlertService.emit_alert`` (in-app, como las
alertas por empresa de ``run_saved``) y se despacha con
``NotificationService.dispatch`` (Telegram/correo/push segun la suscripcion
``screen_new_matches``, mismo canal que las alertas DCA). El despacho es
fail-soft: un canal roto nunca tumba el refresh ni pierde el aviso in-app,
que se commitea antes de despachar.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import generation_language
from app.models import Company, ResearchAlert, SavedScreen
from app.services import screener_alert_copy
from app.services.review_alert_service import ReviewAlertService

logger = logging.getLogger(__name__)

ALERT_TYPE = "screen_new_matches"


def _fingerprint_parts(screen: SavedScreen, as_of: date) -> list[str]:
    return ["screen_new_matches", str(screen.id), as_of.isoformat()]


def _screen_data(
    screen: SavedScreen,
    companies: list[Company],
    *,
    as_of: date,
    previous: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Datos del aviso agregado, acumulando los del mismo dia si los hay."""
    seen_ids: list[int] = list((previous or {}).get("company_ids") or [])
    seen_tickers: list[str] = list((previous or {}).get("tickers") or [])
    for company in companies:
        if company.id not in seen_ids:
            seen_ids.append(company.id)
            seen_tickers.append(company.ticker)
    return {
        "saved_screen_id": screen.id,
        "screen_name": screen.name,
        "company_ids": seen_ids,
        "tickers": seen_tickers,
        "total_new": len(seen_ids),
        "date": as_of.isoformat(),
    }


def notify_new_matches(
    db: Session,
    screen: SavedScreen,
    new_company_ids: list[int],
    *,
    as_of: date,
) -> ResearchAlert | None:
    """Emite (o actualiza) el aviso agregado del dia y lo despacha.

    Devuelve la alerta, o ``None`` si no hay nada que avisar (sin entradas
    nuevas, screener con avisos apagados, o ids sin empresa). Nunca lanza
    por el despacho: un canal roto se registra y el aviso in-app queda.
    """
    if not new_company_ids or not screen.alerts_enabled:
        return None
    companies = [
        company
        for company_id in new_company_ids
        if (company := db.get(Company, company_id)) is not None
    ]
    if not companies:
        return None
    service = ReviewAlertService()
    fingerprint = service.fingerprint_for(db, _fingerprint_parts(screen, as_of))
    existing = db.scalar(
        select(ResearchAlert).where(ResearchAlert.fingerprint == fingerprint)
    )
    previous = (existing.metadata_ or {}).get("screen") if existing else None
    data = _screen_data(screen, companies, as_of=as_of, previous=previous)
    language = generation_language(db)
    metadata: dict[str, Any] = {"screen": data}
    if language != "es":
        metadata["language"] = language
    alert = service.emit_alert(
        db,
        company_id=None,
        alert_type=ALERT_TYPE,
        severity="medium",
        title=screener_alert_copy.title(data, language),
        message=screener_alert_copy.message_text(data, language),
        fingerprint_parts=_fingerprint_parts(screen, as_of),
        metadata=metadata,
    )
    # El titulo no se actualiza en emit_alert cuando la huella ya existe
    # (mismo dia, mas empresas): se fija aqui para que cuente el total.
    alert.title = screener_alert_copy.title(data, language)[:300]
    # El aviso in-app se persiste ANTES de despachar: un Telegram caido no
    # lo pierde; el siguiente refresco lo reintentaria via dispatch_pending.
    db.commit()
    try:
        from app.services.notification_service import NotificationService

        NotificationService().dispatch(db, alert)
    except Exception:  # noqa: BLE001 - el aviso queda en la app aunque falle un canal
        logger.warning(
            "screen_new_matches dispatch failed screen_id=%s", screen.id, exc_info=True
        )
        db.rollback()
    return alert
