import math
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import and_, case, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.tenancy import tenant_filters
from app.models import AlertDelivery, AlertSubscription, Company, NewsEvent, ResearchAlert
from app.services.email_delivery import generic_alert_content, send_email, smtp_configured
from app.services.owner_destination import NOT_OWNER_ERROR, may_use_global_destination

# Un claim 'sending' mas viejo que esto se considera abandonado (worker muerto
# entre el envio y el commit del resultado) y vuelve a ser reclamable. Es el
# unico residuo at-least-once: si el envio original si llego, la recuperacion
# puede repetir ESE canal una vez pasado el TTL.
STALE_CLAIM_SECONDS = 600

# Retry-After se honra hasta este cap: valores mayores se truncan (no se
# afirma cumplimiento del header por encima del cap). Se aplica fijando la
# elegibilidad del claim (updated_at en el futuro), sin columna dedicada.
RETRY_AFTER_CAP_SECONDS = 3600
RETRY_AFTER_FALLBACK_SECONDS = 600


def record_in_app_delivery(db: Session, alert: ResearchAlert) -> None:
    """Registra la entrega del canal in_app de una alerta creada sin dispatch.

    Una alerta in_app esta entregada en cuanto existe en la app: la fila deja el
    estado real y la UI no muestra "sin registro de entrega". No envia nada
    externo (telegram/correo/push siguen su propio camino) y es idempotente
    (UNIQUE alert_id+canal). No hace commit: va en la transaccion del creador.
    """
    if "in_app" not in (alert.channels or []):
        return
    if alert.id is None:
        db.flush()
    exists = db.scalar(
        select(AlertDelivery.id).where(
            AlertDelivery.alert_id == alert.id,
            AlertDelivery.channel == "in_app",
            *tenant_filters(db, AlertDelivery),
        )
    )
    if exists is not None:
        return
    try:
        with db.begin_nested():
            db.add(
                AlertDelivery(
                    tenant_id=alert.tenant_id,
                    alert_id=alert.id,
                    channel="in_app",
                    status="delivered",
                    attempts=1,
                )
            )
            db.flush()
    except IntegrityError:
        pass


class NotificationService:
    """Dispatch alert channels without coupling research logic to one vendor."""

    def dispatch(self, db: Session, alert: ResearchAlert) -> dict:
        settings = get_settings()
        deliveries: dict[str, dict] = {}
        # Score Jev adjuntado por el emisor (alert_rule_service, best-effort):
        # sin TYPESAFE_API_KEY no hay `jev_urgency` y el texto sale sin línea Jev.
        jev_urgency = (alert.metadata_ or {}).get("jev_urgency") or {}
        news_alert = alert.alert_type in ("tracked_news", "news_material_update")
        # La compania se resuelve para TODA alerta con company_id, no solo
        # noticias: sin ticker, el correo/Telegram de una alerta de tesis
        # salia sin enlace directo a la tesis afectada.
        company = (db.get(Company, alert.company_id) if alert.company_id is not None
                   and hasattr(db, "get") else None)
        event_id = (alert.metadata_ or {}).get("news_event_id")
        event = db.get(NewsEvent, event_id) if news_alert and event_id and hasattr(db, "get") else None
        payload = {
            "company_name": company.name if company else None,
            "ticker": company.ticker if company else None,
            "source_url": (alert.metadata_ or {}).get("source_url") or (event.url if event else None),
            "source_headline": (event.metadata_ or {}).get("source_headline") if event else None,
            "event_date": event.date if event and (event.metadata_ or {}).get("date_source") in ("source", "gdelt_first_seen") else None,
            "event_date_source": (event.metadata_ or {}).get("date_source") if event else None,
            "alert_id": alert.id,
            "tenant_id": alert.tenant_id,
            "company_id": alert.company_id,
            "severity": alert.severity,
            "type": alert.alert_type,
            "title": alert.title,
            "message": alert.message,
            "created_at": alert.created_at.isoformat(),
            # Idioma guardado al disparar (solo si no es espanol): Telegram y el
            # correo generico envuelven el aviso en ese idioma.
            **({"language": "en"} if (alert.metadata_ or {}).get("language") == "en" else {}),
            # El resumen diario tiene plantilla de correo propia: la lista
            # estructurada evita parsear el mensaje para pintar la tabla.
            "digest_items": (alert.metadata_ or {}).get("digest_items"),
            "digest_date": (alert.metadata_ or {}).get("digest_date"),
            "digest_generated_at": (alert.metadata_ or {}).get("digest_generated_at"),
            "digest_coverage": (alert.metadata_ or {}).get("coverage"),
            "app_url": str(getattr(settings, "app_url", "") or ""),
            "jev_urgency": jev_urgency,
            # Enlace directo al aviso: tesis afectada si la alerta es de
            # tesis y hay ticker; si no, la bandeja de alertas. Sin APP_URL
            # no se inventa dominio: queda None y el texto lo omite.
            "deep_link": self._deep_link(
                str(getattr(settings, "app_url", "") or ""),
                alert.alert_type,
                company.ticker if company else None,
                alert.id,
            ),
            # Cita exacta SOLO si el emisor la guardo en metadata; nunca se
            # fabrica ni se recorta de otro texto.
            "exact_quote": self._exact_quote(alert.metadata_ or {}),
            # Recorrido de tesis viva: cita exacta, supuesto/version e
            # importe/peso tal como los persistio el emisor. Sin dato, el
            # texto lo dice; nunca se inventa una cifra en el canal.
            "thesis": {
                key: (alert.metadata_ or {}).get(key)
                for key in (
                    "thesis_change_id", "evidence_quote", "exact_quote",
                    "assumption", "thesis_assumption", "thesis_version",
                    "position_amount", "position_currency",
                    "position_weight_pct", "source_url", "ticker",
                )
            },
        }
        from app.services.outbound_alerts import event_type, subscription_for

        category = event_type(db, alert)
        subscription = subscription_for(db, alert) if category else None
        from app.services import email_alerts, web_push

        push_pref = web_push.preference_for(db, alert) if category else None
        email_target = email_alerts.preference_for(db, alert) if category else None
        channels = list(alert.channels)
        added = [
            c
            for c, ok in (("telegram", subscription), ("push", push_pref), ("email", email_target))
            if ok and c not in channels
        ]
        if added:
            channels.extend(added)
            alert.channels = channels
            db.commit()
        for channel in channels:
            if channel == "telegram" and not subscription:
                self._retire_revoked_telegram(db, alert, category)
                deliveries[channel] = self._result("skipped", error="Sin consentimiento para este tipo de alerta")
                continue
            self._ensure_delivery_row(db, alert, channel)
            if channel == "telegram":
                deferred = self._telegram_deferral(db, alert, category, subscription)
                if deferred is not None:
                    deliveries[channel] = deferred
                    continue
            if not self._claim_delivery(db, alert, channel):
                # Otro worker la tiene ('sending') o ya esta entregada: nunca
                # reenviar lo que no se ha reclamado.
                row = self._get_delivery(db, alert, channel)
                deliveries[channel] = self._result(
                    row.status if row is not None else "pending",
                    error=row.last_error if row is not None else None,
                )
                continue
            # Silencio nocturno: el canal externo espera al fin de la ventana
            # (throttled con elegibilidad futura; el reconciliador del worker
            # lo envia entonces). Nunca se pierde ni se marca entregado.
            from app.services.quiet_hours import defer_seconds

            wait = defer_seconds(settings, channel, alert.severity)
            if wait is not None:
                self._finish_delivery(
                    db, alert, channel, "throttled",
                    "Silencio nocturno: entrega diferida", retry_after=wait,
                )
                deliveries[channel] = self._result(
                    "throttled", error="Silencio nocturno: entrega diferida",
                    retry_after=wait,
                )
                continue
            try:
                if channel == "in_app":
                    result = self._result("delivered")
                elif channel == "telegram":
                    result = self._dispatch_telegram(settings, {**payload, **({"chat_id": subscription.chat_id} if subscription else {})})
                elif channel == "push" and push_pref:
                    result = self._result(**web_push.send_to_user(db, settings, alert))
                elif channel == "email" and email_target is not None:
                    # Correo por usuario: la alerta sale a la direccion que el
                    # frontend firmo para ESTE usuario, nunca a la global ni a
                    # la de otro. No necesita ALERT_EMAIL_TO.
                    result = self._dispatch_user_email(
                        settings, alert, payload, email_target.binding.address
                    )
                elif channel == "email" and email_alerts.opted_out(db, alert):
                    # El usuario decidio sobre este tipo (apagado u opt-in
                    # posterior a la alerta): el correo se omite, nunca cae a
                    # la lista global.
                    result = self._result("skipped", error="Sin consentimiento para este tipo de alerta")
                elif (
                    channel in ("email", "push")
                    and self._global_destination_configured(settings, channel)
                    and not may_use_global_destination(db, alert.tenant_id, settings)
                ):
                    # Correo SMTP y webhooks de email/push van a UN destino
                    # global (el del propietario): otra cuenta no lo usa.
                    result = self._result("not_configured", error=NOT_OWNER_ERROR)
                elif channel == "email" and smtp_configured(settings):
                    result = self._dispatch_email(settings, alert, payload)
                else:
                    result = self._dispatch_webhook(settings, payload, channel)
            except Exception:
                # El commit del resultado tambien puede fallar: la fila queda
                # en 'sending' y un retry inmediato NO la reclama (sin
                # reenvio). Solo un claim expirado (> STALE_CLAIM_SECONDS)
                # vuelve a ser elegible.
                self._finish_delivery(db, alert, channel, "failed", "dispatch_error")
                deliveries[channel] = self._result("failed", error="dispatch_error")
                continue
            self._finish_delivery(
                db,
                alert,
                channel,
                result["status"],
                result["error"],
                retry_after=result.get("retry_after"),
            )
            deliveries[channel] = result
        # Espejo NO autoritativo en metadata_ para lectores antiguos; el
        # estado real vive en alert_deliveries.
        alert.metadata_ = {**(alert.metadata_ or {}), "deliveries": deliveries}
        db.commit()
        db.refresh(alert)
        return deliveries

    @staticmethod
    def _retire_revoked_telegram(db: Session, alert: ResearchAlert, category: str | None) -> None:
        """Cierra reintentos sin consentimiento, no la entrega de otro usuario.

        Una sesión sin identidad o sin vinculación no prueba una baja. Exigimos
        la suscripción del titular desactivada o un alta posterior al aviso.
        El mismo UPDATE protege un claim en curso y preserva los terminales.
        Se confirma junto al espejo de dispatch; no hubo un nuevo intento.
        """
        tenant, user = db.info.get("tenant_id"), db.info.get("user_id")
        if not tenant or tenant != alert.tenant_id or not user or not category:
            return

        revoked = select(AlertSubscription.id).where(
            AlertSubscription.tenant_id == tenant,
            AlertSubscription.user_id == user,
            AlertSubscription.event_type == category,
            or_(AlertSubscription.enabled.is_(False), AlertSubscription.enabled_at > alert.created_at),
        ).exists()
        stale_before = datetime.now(UTC) - timedelta(seconds=STALE_CLAIM_SECONDS)
        db.execute(
            update(AlertDelivery)
            .where(
                AlertDelivery.tenant_id == tenant,
                AlertDelivery.alert_id == alert.id,
                AlertDelivery.channel == "telegram",
                revoked,
                or_(
                    AlertDelivery.status.in_(("pending", "throttled")),
                    and_(
                        AlertDelivery.status.in_(("unknown", "sending")),
                        AlertDelivery.updated_at < stale_before,
                    ),
                ),
            )
            .values(
                status="skipped",
                last_error=case(
                    (
                        AlertDelivery.status.in_(("unknown", "sending")),
                        "Reintento omitido por baja; entrega previa sin confirmar",
                    ),
                    else_="Reintento omitido: sin consentimiento para este aviso",
                ),
            )
        )

    def reconcile_stale_deliveries(
        self,
        db: Session,
        *,
        tenant_id: int | None = None,
        limit: int = 100,
    ) -> dict:
        """Re-despacha entregas atascadas cuyo claim ya expiro.

        Sin este barrido, una fila 'sending'/'unknown'/'throttled' solo se
        reintenta si el emisor original vuelve a invocar dispatch para ESA
        alerta; el TTL solo ayuda si alguien re-entra. Es el cierre del
        residual at-least-once documentado: si el envio original llego, la
        reconciliacion puede repetir ESE canal una vez pasado el TTL.
        """
        cutoff = datetime.now(UTC) - timedelta(seconds=STALE_CLAIM_SECONDS)
        statement = (
            select(
                AlertDelivery.alert_id,
                func.max(case((AlertDelivery.channel == "telegram", 1), else_=0)),
            )
            .where(
                AlertDelivery.status.in_(("pending", "sending", "unknown", "throttled")),
                AlertDelivery.updated_at < cutoff,
            )
            .group_by(AlertDelivery.alert_id)
            .limit(limit)
        )
        if tenant_id is not None:
            statement = statement.where(AlertDelivery.tenant_id == tenant_id)
        candidates = db.execute(statement).all()
        redispatched = 0
        errors: list[str] = []
        for alert_id, has_telegram in candidates:
            alert = db.get(ResearchAlert, alert_id)
            if alert is None:
                continue
            try:
                # Si el titular retiró también el canal de la alerta, dispatch
                # no lo recorre. No dejar su entrega previa acaparando el lote.
                if has_telegram and "telegram" not in (alert.channels or []):
                    from app.services.outbound_alerts import event_type

                    self._retire_revoked_telegram(db, alert, event_type(db, alert))
                self.dispatch(db, alert)
                redispatched += 1
            except Exception:  # noqa: BLE001 - una alerta rota no frena el barrido
                db.rollback()
                errors.append(f"alert_id={alert_id}")
        return {
            "candidates": len(candidates),
            "redispatched": redispatched,
            "errors": errors,
        }

    def _telegram_deferral(self, db, alert, category, subscription) -> dict | None:
        """Silencio nocturno, techo horario y aviso ya cerrado.

        Diferir = 'throttled' con elegibilidad futura (el reconciliador
        reintenta con el mismo claim, sin duplicar). Cerrado con la misma
        evidencia = 'skipped' terminal: un aviso de tesis decidido no
        reaparece por Telegram aunque el emisor re-despache.
        """
        existing = self._get_delivery(db, alert, "telegram")
        if existing is not None and existing.status in ("delivered", "skipped", "failed"):
            return None  # el claim decide; nunca reescribir un terminal
        if existing is not None and existing.status == "sending":
            updated = existing.updated_at
            if updated is not None and updated.tzinfo is None:
                updated = updated.replace(tzinfo=UTC)
            if updated is not None and updated >= datetime.now(UTC) - timedelta(
                seconds=STALE_CLAIM_SECONDS
            ):
                return None  # otro worker lo esta enviando: no pisar su claim
        metadata = alert.metadata_ or {}
        closed = getattr(alert, "status", "open") in ("resolved", "acknowledged")
        if category == "thesis_broken" and (
            closed or metadata.get("decision_saved") or metadata.get("thesis_decision")
        ):
            self._finish_delivery(db, alert, "telegram", "skipped",
                                  "Aviso de tesis ya cerrado con esta evidencia")
            return self._result("skipped", error="Aviso de tesis ya cerrado con esta evidencia")
        evidence_key = metadata.get("evidence_identity") or metadata.get("thesis_evidence_key")
        if category == "thesis_broken" and evidence_key and self._evidence_already_sent(db, alert, evidence_key):
            self._finish_delivery(db, alert, "telegram", "skipped",
                                  "Misma evidencia ya avisada por Telegram")
            return self._result("skipped", error="Misma evidencia ya avisada por Telegram")
        from app.services import telegram_preferences

        user_id = getattr(subscription, "user_id", None) or db.info.get("user_id")
        pref = telegram_preferences.preference_for(db, alert.tenant_id, user_id)
        now = datetime.now(UTC)
        wait = telegram_preferences.quiet_seconds_remaining(pref, now)
        reason = "Silencio nocturno"
        if not wait:
            max_per_hour = pref.max_per_hour if pref else telegram_preferences.DEFAULT_MAX_PER_HOUR
            wait = telegram_preferences.rate_limit_seconds_remaining(
                db, tenant_id=alert.tenant_id, max_per_hour=max_per_hour, now=now)
            reason = "Techo horario de Telegram"
        if wait:
            self._finish_delivery(db, alert, "telegram", "throttled", reason,
                                  retry_after=wait)
            return self._result("throttled", error=reason, retry_after=wait)
        return None

    @staticmethod
    def _evidence_already_sent(db, alert, evidence_key) -> bool:
        """Otra alerta del tenant con la misma identidad de evidencia ya
        entregada por Telegram: no se repite el aviso (orden 14:36)."""
        rows = db.execute(
            select(ResearchAlert)
            .join(AlertDelivery, AlertDelivery.alert_id == ResearchAlert.id)
            .where(
                ResearchAlert.tenant_id == alert.tenant_id,
                ResearchAlert.id != alert.id,
                AlertDelivery.channel == "telegram",
                AlertDelivery.status == "delivered",
            )
            .order_by(ResearchAlert.id.desc())
            .limit(200)
        ).scalars()
        for other in rows:
            meta = other.metadata_ or {}
            if evidence_key in (meta.get("evidence_identity"), meta.get("thesis_evidence_key")):
                return True
        return False

    @staticmethod
    def _telegram_retry_after(body: dict) -> int:
        """Segundos de espera de un 429 de Telegram, saneados y con cap.

        El json de la API se parsea con json.loads, que acepta Infinity/NaN:
        int(inf) lanza OverflowError e int(nan) ValueError, y cualquiera de
        los dos caia en el except generico del dispatch -> 'unknown' ->
        reintento infinito del outbox (salvedad del FAV de #5033). Valor no
        entero o <=0: cooldown por defecto.
        """
        # parameters con forma no-dict (lista, string) haria .get lanzar
        # AttributeError hacia el except generico -> 'unknown' -> reintento
        # infinito (salvedad del FAV de #5039): se trata como ausente.
        params = body.get("parameters")
        raw = params.get("retry_after") if isinstance(params, dict) else None
        try:
            seconds = int(raw)
        except (TypeError, ValueError, OverflowError):
            seconds = RETRY_AFTER_FALLBACK_SECONDS
        if seconds <= 0:
            seconds = RETRY_AFTER_FALLBACK_SECONDS
        return min(seconds, RETRY_AFTER_CAP_SECONDS)

    @staticmethod
    def _extract_retry_after(exc: Exception) -> int | None:
        """Segundos de Retry-After de un 429 (entero o HTTP-date), con cap.

        None si no aplica o no se puede interpretar: el cooldown fijo ya
        cubre ese caso. Nunca devuelve mas que RETRY_AFTER_CAP_SECONDS.
        """
        if not isinstance(exc, httpx.HTTPStatusError):
            return None
        if exc.response.status_code != 429:
            return None
        raw = exc.response.headers.get("Retry-After")
        if not raw:
            try:
                raw = str((exc.response.json().get("parameters") or {}).get("retry_after") or "")
            except (ValueError, AttributeError, TypeError):
                return None
        if not raw:
            return None
        seconds: int | None = None
        try:
            seconds = int(raw)
        except ValueError:
            from email.utils import parsedate_to_datetime

            try:
                retry_at = parsedate_to_datetime(raw)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=UTC)
                seconds = int((retry_at - datetime.now(UTC)).total_seconds())
            except (TypeError, ValueError):
                seconds = None
        if seconds is None or seconds <= 0:
            return None
        return min(seconds, RETRY_AFTER_CAP_SECONDS)

    @staticmethod
    def _classify_send_error(exc: Exception) -> str:
        """Clasifica el resultado de un envio fallido.

        - 'pending' (ConnectError): la conexion nunca se establecio, no salio
          nada. Reintento inmediato seguro (inequivoco).
        - 'failed' (4xx distinto de 429): el proveedor RECHAZO el mensaje tal
          cual. Permanente: NUNCA se reclama de nuevo (reintentar el mismo
          cuerpo solo repite el rechazo).
        - 'throttled' (429): el proveedor pidio esperar. No es ambiguo (no se
          entrego), pero el reintento inmediato solo empeora el rate limit:
          enfria y vuelve via reconciliador. Retry-After SE respeta hasta
          RETRY_AFTER_CAP_SECONDS fijando la elegibilidad del claim
          (updated_at en el futuro); valores por encima del cap se truncan y
          el reconciliador vuelve a enfriar si el proveedor insiste.
        - 'unknown' (timeout/5xx/otros): ambiguo por definicion - el proveedor
          pudo aceptar y entregar. NUNCA reintento inmediato; reconciliar por
          claim expirado.
        """
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = exc.response.status_code
            if status_code == 429:
                return "throttled"
            if status_code < 500:
                return "failed"
            return "unknown"
        if isinstance(exc, httpx.ConnectError):
            # La conexion nunca se establecio: no salio nada.
            return "pending"
        # Timeout, corte a mitad de respuesta, etc.: ambiguo por definicion.
        return "unknown"

    @staticmethod
    def _global_destination_configured(settings, channel: str) -> bool:
        if channel == "email":
            return smtp_configured(settings) or bool(getattr(settings, "alert_email_webhook_url", None))
        return bool(getattr(settings, "alert_push_webhook_url", None))

    def _dispatch_webhook(self, settings, payload: dict, channel: str) -> dict:
        endpoint = (
            getattr(settings, "alert_email_webhook_url", None)
            if channel == "email"
            else getattr(settings, "alert_push_webhook_url", None)
            if channel == "push"
            else None
        )
        if not endpoint:
            return self._result(
                "not_configured",
                error=f"No webhook configured for {channel}",
            )
        try:
            with httpx.Client(timeout=10) as client:
                response = client.post(
                    endpoint,
                    json={**payload, "channel": channel},
                )
                response.raise_for_status()
            return self._result("delivered")
        except Exception as exc:
            # Webhook errors can contain signed URLs, request bodies and
            # provider paths. Persist only the exception class.
            return self._result(
                self._classify_send_error(exc),
                error=type(exc).__name__,
                retry_after=self._extract_retry_after(exc),
            )

    @staticmethod
    def _email_content(alert: ResearchAlert, payload: dict):
        """Plantilla del aviso: DCA, valoracion y resultados tienen la suya; el resto, la generica."""
        dca = (alert.metadata_ or {}).get("dca")
        valuation = (alert.metadata_ or {}).get("valuation")
        earnings = (alert.metadata_ or {}).get("earnings")
        if alert.alert_type == "dca_level" and isinstance(dca, dict):
            from app.services.dca_alert_copy import email_content

            return email_content(dca, str((alert.metadata_ or {}).get("language") or "es"))
        if alert.alert_type == "valuation_level" and isinstance(valuation, dict):
            from app.services.valuation_alert_copy import email_content

            return email_content(valuation, str((alert.metadata_ or {}).get("language") or "es"))
        if alert.alert_type == "earnings_reminder" and isinstance(earnings, dict):
            from app.services.earnings_alert_copy import email_content

            return email_content(earnings, str((alert.metadata_ or {}).get("language") or "es"))
        screen = (alert.metadata_ or {}).get("screen")
        if alert.alert_type == "screen_new_matches" and isinstance(screen, dict):
            from app.services.screener_alert_copy import email_content

            return email_content(screen, str((alert.metadata_ or {}).get("language") or "es"))
        if alert.alert_type == "daily_digest":
            from app.services.email_delivery import digest_email_content

            return digest_email_content(payload)
        return generic_alert_content(payload)

    def _dispatch_email(self, settings, alert: ResearchAlert, payload: dict) -> dict:
        """Correo por SMTP a la lista global ALERT_EMAIL_TO (cuenta propietaria)."""
        outcome = send_email(settings, self._email_content(alert, payload))
        return self._result(outcome["status"], error=outcome.get("error"))

    def _dispatch_user_email(
        self, settings, alert: ResearchAlert, payload: dict, address: str
    ) -> dict:
        """Correo por SMTP a la direccion propia del usuario (una sola)."""
        outcome = send_email(settings, self._email_content(alert, payload), to=[address])
        return self._result(outcome["status"], error=outcome.get("error"))

    def _ensure_delivery_row(self, db: Session, alert: ResearchAlert, channel: str) -> None:
        if self._get_delivery(db, alert, channel) is not None:
            return
        db.add(
            AlertDelivery(
                tenant_id=alert.tenant_id, alert_id=alert.id, channel=channel
            )
        )
        try:
            db.commit()
        except IntegrityError:
            # Otro worker creo la fila primero (UNIQUE alert_id+channel).
            db.rollback()

    def _get_delivery(
        self, db: Session, alert: ResearchAlert, channel: str
    ) -> AlertDelivery | None:
        return db.execute(
            select(AlertDelivery).where(
                AlertDelivery.alert_id == alert.id,
                AlertDelivery.channel == channel,
            )
        ).scalar_one_or_none()

    def _claim_delivery(self, db: Session, alert: ResearchAlert, channel: str) -> bool:
        """Claim atomico: un solo UPDATE con la condicion de elegibilidad.

        Dos workers concurrentes: solo uno obtiene fila (RETURNING). Un
        commit fallido tras el envio deja 'sending' reciente -> no elegible
        -> el retry no reenvia. 'sending' expirado (worker muerto) vuelve a
        ser elegible pasado STALE_CLAIM_SECONDS.
        """
        stale_before = datetime.now(UTC) - timedelta(seconds=STALE_CLAIM_SECONDS)
        result = db.execute(
            update(AlertDelivery)
            .where(
                AlertDelivery.alert_id == alert.id,
                AlertDelivery.channel == channel,
                or_(
                    # Inequivoco inmediato: nunca salio nada (pending inicial
                    # o ConnectError). Reintento seguro.
                    AlertDelivery.status == "pending",
                    # Enfriados: 'sending' (commit fallido o worker muerto),
                    # 'unknown' (timeout/5xx: el proveedor pudo aceptar y
                    # entregar) y 'throttled' (429: pidio esperar). NUNCA
                    # reintento inmediato: solo reconciliacion por claim
                    # expirado. Sin idempotency key del proveedor no existe
                    # exactly-once.
                    and_(
                        AlertDelivery.status.in_(("sending", "unknown", "throttled")),
                        AlertDelivery.updated_at < stale_before,
                    ),
                    # 'failed' (4xx != 429: rechazo permanente), 'delivered' y
                    # 'not_configured' NO son elegibles nunca.
                )
            )
            .values(status="sending", attempts=AlertDelivery.attempts + 1, last_error=None)
            .returning(AlertDelivery.id)
        )
        claimed = result.scalar_one_or_none() is not None
        # El claim queda persistido ANTES de enviar.
        db.commit()
        return claimed

    def _finish_delivery(
        self,
        db: Session,
        alert: ResearchAlert,
        channel: str,
        status: str,
        error: str | None,
        retry_after: int | None = None,
    ) -> None:
        values: dict = {"status": status, "last_error": error}
        if (
            status == "throttled"
            and retry_after is not None
            and retry_after > STALE_CLAIM_SECONDS
        ):
            # Retry-After > cooldown: la elegibilidad del claim se fija en el
            # futuro (updated_at = ahora + retry_after - cooldown), de modo que
            # el claim expirado solo la reclama pasado Retry-After. Sin esto
            # el reconciliador reintentaria DENTRO de la ventana del proveedor.
            values["updated_at"] = datetime.now(UTC) + timedelta(
                seconds=retry_after - STALE_CLAIM_SECONDS
            )
        db.execute(
            update(AlertDelivery)
            .where(
                AlertDelivery.alert_id == alert.id,
                AlertDelivery.channel == channel,
            )
            .values(**values)
        )
        db.commit()

    def _dispatch_telegram(self, settings, payload: dict) -> dict:
        token = settings.telegram_bot_token
        chat_id = payload.get("chat_id")
        if not settings.telegram_enabled or not token or not chat_id:
            return self._result(
                "not_configured",
                error="Telegram requiere TELEGRAM_ENABLED, TELEGRAM_BOT_TOKEN y un destino verificado",
            )
        text = self._telegram_text(payload)
        endpoint = (
            f"{settings.telegram_api_base_url.rstrip('/')}/bot{token}/sendMessage"
        )
        try:
            timeout = float(settings.telegram_timeout_seconds)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError(f"timeout={timeout!r} fuera de rango")
        except Exception as exc:  # noqa: BLE001 - un __float__ puede lanzar lo que sea
            # Config malformada: como en email_delivery.send_email, failed y
            # no unknown — el outbox reintentaria para siempre lo que no se
            # sanea solo. httpx no valida el timeout hasta la peticion.
            return self._result(
                "failed",
                error=f"Telegram config invalida: {type(exc).__name__}: {exc}",
            )
        try:
            with httpx.Client(timeout=timeout) as client:
                response = client.post(
                    endpoint,
                    json={"chat_id": chat_id, "text": text},
                )
                response.raise_for_status()
                body = response.json()
                if body.get("ok") is not True:
                    code = body.get("error_code")
                    return self._result(
                        "throttled" if code == 429 else "failed",
                        error="Telegram rechazó el mensaje",
                        retry_after=self._telegram_retry_after(body) if code == 429 else None,
                    )
            return self._result("delivered")
        except Exception as exc:
            # Never persist upstream exception text: it may contain the bot token,
            # the fully-qualified endpoint, the request body, or a response body.
            return self._result(
                self._classify_send_error(exc),
                error=type(exc).__name__,
                retry_after=self._extract_retry_after(exc),
            )

    THESIS_ALERT_TYPES = frozenset({
        "thesis_broken", "claim_contradicted", "thesis_invalidation",
        "thesis_invalidation_filing",
    })

    @classmethod
    def _deep_link(cls, app_url: str, alert_type: str, ticker: str | None,
                   alert_id: int | None = None) -> str | None:
        """URL absoluta al aviso en la app, o None sin APP_URL/ticker valido.

        Mismo destino que la tarjeta en la app (lib/alerts/card-destination
        alertThesisHref): la tarjeta decidible de «Que ha cambiado» en Datos
        y fuentes, con ancla al suceso; la vista de tesis a secas aterrizaba
        sin botones de decision. El resto, la bandeja. Solo https/http sin
        credenciales embebidas.
        """
        import re
        from urllib.parse import quote, urlsplit

        base = (app_url or "").strip().rstrip("/")
        if not base:
            return None
        try:
            parsed = urlsplit(base)
        except ValueError:
            return None
        if parsed.scheme not in ("http", "https") or not parsed.hostname \
                or parsed.username or parsed.password:
            return None
        primary = re.split(r"[,\s]+", ticker.strip())[0] if ticker else ""
        if alert_type in cls.THESIS_ALERT_TYPES and re.fullmatch(r"[A-Za-z0-9.\-]{1,20}", primary or ""):
            anchor = f"#thesis-alert-{alert_id}" if isinstance(alert_id, int) and alert_id > 0 else "#cambios"
            return f"{base}/research/{quote(primary, safe='.-')}?view=fuentes{anchor}"
        return f"{base}/alerts"

    @staticmethod
    def _exact_quote(metadata: dict) -> str | None:
        for key in ("exact_quote", "quote", "citation_text", "evidence_quote"):
            value = metadata.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()[:1000]
        return None

    @staticmethod
    def _telegram_text(payload: dict) -> str:
        import re
        from urllib.parse import urlsplit

        company = payload.get("company_name") or payload.get("ticker")
        headline = payload.get("source_headline")
        match = re.search(r"\b(10-K|10-Q|8-K|20-F|6-K)\b", headline, re.IGNORECASE) if isinstance(headline, str) else None
        en = payload.get("language") == "en"
        if company and (match or payload.get("type") in ("tracked_news", "news_material_update")):
            kind = match.group(1).upper() if match else ("News" if en else "Noticia")
            date = payload.get("event_date")
            if isinstance(date, datetime):
                # Label a GDELT first-seen as detection, never publication.
                # Stored in UTC; the user reads Madrid's day (as in the app).
                from app.core.local_date import local_today

                date_label = local_today(date).strftime("%d/%m/%Y")
                detected = "detected " if en else "detectada "
                suffix = f" · {detected if payload.get('event_date_source') == 'gdelt_first_seen' else ''}{date_label}"
            else:
                suffix = ""
            if en:
                summary = (f"{kind} filing linked to {company}; check the source before changing the thesis."
                           if match else f"News about {company}; check the source before drawing conclusions.")
            else:
                summary = (f"Documento {kind} asociado a {company}; revisa la fuente antes de cambiar la tesis."
                           if match else f"Noticia sobre {company}; revisa la fuente antes de sacar conclusiones.")
            text = f"{company} · {kind}{suffix}\n{summary}"
            url = payload.get("source_url")
            try:
                parsed = urlsplit(url) if isinstance(url, str) else None
                safe = bool(parsed and parsed.scheme in ("http", "https") and parsed.hostname
                            and not parsed.username and not parsed.password)
            except ValueError:
                safe = False
            ticker = payload.get("ticker")
            deep_link = payload.get("deep_link")
            if isinstance(deep_link, str) and deep_link:
                text += (f"\nSee affected thesis: {deep_link}" if en
                         else f"\nVer tesis afectada: {deep_link}")
            elif ticker and re.fullmatch(r"[A-Z0-9.\-]{1,20}", ticker):
                text += (f"\nSee affected thesis: {ticker} (in the app)" if en
                         else f"\nVer tesis afectada: {ticker} (en la app)")
            if safe:
                text += f"\nOpen document: {url}" if en else f"\nAbrir documento: {url}"
            # Plain-text delivery has no expandable detail; omit machine traces.
            return text[:4090]
        if payload.get("type") == "dca_level":
            # El mensaje DCA ya va redactado en espanol con titular y metricas.
            return str(payload.get("message") or payload.get("title") or "")[:4090]
        if payload.get("type") == "delivery_test":
            # Prueba de entrega rotulada, sin ids tecnicos.
            text = f"{payload.get('title') or ''}\n{payload.get('message') or ''}"
            deep_link = payload.get("deep_link")
            if isinstance(deep_link, str) and deep_link:
                text += f"\nAbrir en GerarAI: {deep_link}"
            return text[:4090]
        if payload.get("type") == "macro_event":
            # Redactado en espanol con hora, fuente y etiqueta; sin ids tecnicos.
            return f"{payload.get('title') or ''}\n{payload.get('message') or ''}"[:4090]
        if payload.get("type") == "earnings_reminder":
            # Aviso de resultados ya redactado en espanol (fecha, estado de la
            # fecha y fuente); sin ids tecnicos, igual que el recordatorio macro.
            return f"{payload.get('title') or ''}\n{payload.get('message') or ''}"[:4090]
        if payload.get("type") == "screen_new_matches":
            # Aviso agregado del screener: titulo con la empresa (o el conteo)
            # y tickers en el mensaje; sin ids tecnicos.
            return f"{payload.get('title') or ''}\n{payload.get('message') or ''}"[:4090]
        if payload.get("type") in (
            "thesis_broken", "claim_contradicted", "thesis_invalidation",
            "thesis_invalidation_filing",
        ):
            return NotificationService._thesis_telegram_text(payload)
        if payload.get("type") == "daily_digest":
            items = payload.get("digest_items") or []
            lines = [str(payload.get("title") or "Resumen diario")]
            for item in items[:15]:
                if isinstance(item, dict):
                    label = item.get("title") or item.get("ticker") or item.get("label")
                    if label:
                        lines.append(f"· {label}")
                elif item:
                    lines.append(f"· {item}")
            if not items:
                lines.append(str(payload.get("message") or ""))
            app_url = str(payload.get("app_url") or "").rstrip("/")
            if app_url.startswith("https://"):
                label = "Open GerarAI" if en else "Abrir GerarAI"
                lines.append(f"{label}: {app_url}/inicio")
            # El descargo sigue el idioma de la alerta, como el resto de
            # avisos (antes siempre en español con la UI en inglés).
            lines.append(
                "Research, not financial advice." if en
                else "Investigación, no asesoramiento financiero."
            )
            return "\n".join(lines)[:4090]
        # Non-filing/non-news alerts retain their established delivery format.
        text = (
            f"[{payload['severity'].upper()}] {payload['title']}\n"
            f"{payload['message']}\n\n"
            f"Ticker/company id: {payload['company_id']}\n"
            f"Alert id: {payload['alert_id']}"
        )
        en = payload.get("language") == "en"
        quote = payload.get("exact_quote")
        if isinstance(quote, str) and quote.strip():
            text += f"\n{'Exact quote' if en else 'Cita exacta'}: «{quote.strip()}»"
        source_url = payload.get("source_url")
        if isinstance(source_url, str) and source_url.startswith(("http://", "https://")):
            text += f"\n{'Source' if en else 'Fuente'}: {source_url}"
        deep_link = payload.get("deep_link")
        if isinstance(deep_link, str) and deep_link:
            label = "Open in GerarAI" if en else "Abrir en GerarAI"
            if payload.get("type") in NotificationService.THESIS_ALERT_TYPES:
                label = "See affected thesis" if en else "Ver tesis afectada"
            text += f"\n{label}: {deep_link}"
        jev = payload.get("jev_urgency") or {}
        if jev.get("label"):
            try:
                conf = float(jev.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.0
            text += f"\nJev urgency: {jev['label']} (conf {conf:.2f})"
        return text[:4090]

    @staticmethod
    def _thesis_telegram_text(payload: dict) -> str:
        """Aviso de tesis con el recorrido completo en un enlace.

        Cita exacta -> supuesto/version -> importe/peso -> decision en la
        ficha (?view=changes#thesis-change-<id>, la misma ancla de Inicio).
        Lo que el emisor no persistio se declara, no se inventa.
        """
        from urllib.parse import quote, urlsplit

        thesis = payload.get("thesis") or {}
        ticker = thesis.get("ticker") or payload.get("ticker")
        company = payload.get("company_name") or ticker or "Tesis"
        lines = [f"{company} · cambio de tesis", str(payload.get("title") or "")]
        quote_text = thesis.get("evidence_quote") or thesis.get("exact_quote") or payload.get("exact_quote")
        if quote_text:
            lines.append(f"Cita exacta: «{str(quote_text)[:600]}»")
        assumption = thesis.get("assumption") or thesis.get("thesis_assumption")
        version = thesis.get("thesis_version")
        if assumption or version:
            suffix = f" (versión {version})" if version else ""
            lines.append(f"Supuesto afectado: {assumption or 'sin detallar'}{suffix}")
        amount, weight = thesis.get("position_amount"), thesis.get("position_weight_pct")
        if amount is not None or weight is not None:
            currency = thesis.get("position_currency") or ""
            parts = []
            if amount is not None:
                parts.append(f"{amount} {currency}".strip())
            if weight is not None:
                parts.append(f"{weight} % de la cartera")
            lines.append("Posición: " + " · ".join(parts))
        else:
            lines.append("Posición: importe/peso no consta en el aviso; míralo en Cartera.")
        if payload.get("message"):
            lines.append(str(payload["message"])[:800])
        app_url = str(payload.get("app_url") or "").rstrip("/")
        if app_url.startswith("https://") and ticker:
            anchor = thesis.get("thesis_change_id")
            link = f"{app_url}/research/{quote(str(ticker), safe='')}?view=changes"
            if anchor:
                link += f"#thesis-change-{anchor}"
            lines.append(f"Revisar y decidir: {link}")
        elif isinstance(payload.get("deep_link"), str) and payload["deep_link"]:
            # Sin app_url en el payload, el deep_link ya calculado (misma
            # tarjeta decidible) no se pierde en el canal externo.
            lines.append(f"Ver tesis afectada: {payload['deep_link']}")
        source = thesis.get("source_url") or payload.get("source_url")
        try:
            parsed = urlsplit(source) if isinstance(source, str) else None
            safe = bool(parsed and parsed.scheme in ("http", "https") and parsed.hostname
                        and not parsed.username and not parsed.password)
        except ValueError:
            safe = False
        if safe:
            lines.append(f"Fuente: {source}")
        lines.append(
            "Research, not financial advice."
            if payload.get("language") == "en"
            else "Investigación, no asesoramiento financiero."
        )
        return "\n".join(line for line in lines if line)[:4090]

    def _result(
        self,
        status: str,
        error: str | None = None,
        retry_after: int | None = None,
    ) -> dict:
        result = {
            "status": status,
            "attempted_at": datetime.now(UTC).isoformat(),
            "error": error,
        }
        if retry_after is not None:
            result["retry_after"] = retry_after
        return result
