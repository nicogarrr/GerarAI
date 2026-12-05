"""Fallos FINALES de jobs Dramatiq hacia error_events (componente ``worker``).

Un fallo es final cuando ya no habra mas reintentos. ``after_process_message``
corre en orden inverso al de registro: este middleware se registra DESPUES de
``Retries`` (que ya viene en el broker), asi que se ejecuta ANTES de que
Retries incremente ``options["retries"]``; por eso la condicion de agotado es
la misma que usa Retries (``retries >= max_retries``). Excepciones declaradas
en ``throws`` no son fallos y se ignoran.
"""

from __future__ import annotations

import logging

from dramatiq.middleware import Middleware

logger = logging.getLogger("gerarai.error_events")


def is_final_failure(broker, message, exception) -> bool:
    if exception is None:
        return False
    actor = broker.get_actor(message.actor_name)
    throws = message.options.get("throws") or actor.options.get("throws")
    if throws and isinstance(exception, throws):
        return False
    retries = message.options.get("retries", 0)
    retry_when = actor.options.get("retry_when")
    if retry_when is not None:
        return not retry_when(retries, exception)
    max_retries = message.options.get("max_retries", actor.options.get("max_retries", 20))
    return max_retries is not None and retries >= max_retries


class ErrorEventsMiddleware(Middleware):
    def after_process_message(self, broker, message, *, result=None, exception=None):
        try:
            if not is_final_failure(broker, message, exception):
                return
            from app.core.error_reporting import report_exception

            report_exception(
                exception,
                ref=f"actor:{message.actor_name}",
                path=f"actor:{message.actor_name}",
                component="worker",
            )
        except Exception:  # noqa: BLE001 - el seguimiento nunca rompe el worker
            logger.warning("error_events worker hook failed", exc_info=True)
