"""Provider Go DEDICADO a las narrativas de tesis (extensa y de noticias).

Contrato (decisión 2026-10-26, tras evidencia VM del piloto: la generación
es síncrona en la API y en worker-thesis; inyectar env solo en el worker NO
basta — la factoría resuelve en ambos porque vive en el código de la
narrativa):

- ``thesis_go_enabled`` falso (defecto): primario GLOBAL OpenCode Go
  (``deepseek-v4.1-flash``, orden 2026-12-16) con la misma cadena de
  respaldo secuencial que fondo/chat: OpenCode free y despues Gemini
  solo con plan gratuito confirmado. Antes la narrativa era el unico
  frente sin respaldo: con la cuota Go agotada se omitia aunque los
  respaldos gratuitos respondieran. El respaldo nunca corre en carrera
  ni se presenta como Go: ``response.provider``/``model`` y
  ``fallback_trail`` dicen quien respondio, y si toda la cadena falla
  la narrativa se omite (fail-closed, sin respuesta fingida). Los
  presupuestos de los respaldos son de tesis (16.000 tokens de salida),
  no los cortos del chat, para no truncar la narrativa extensa.
- Enabled + config válida: OpenCode Go dedicado con endpoint, key y modelo
  PROPIOS (``THESIS_GO_*``), sin fallback y sin overrides de rutas: el
  adaptador hereda el strip de ``response_format`` (fix #2181) y los
  timeouts/retries existentes, y cada narrativa sigue pidiendo su
  ``reasoning_effort`` por request (#2183) y registrando modelo
  ejecutado/finish/uso reales.
- Enabled + config inválida (sin key, endpoint distinto del aprobado,
  modelo fuera de la allowlist): ``DisabledProvider`` con motivo. Las
  narrativas ya fallan cerrado ante ``provider.name == "disabled"``; NUNCA
  se cae al bridge global presentándolo como Go.

Sin contadores propios (BD/Redis/cuotas): la acotación es la existente
(BudgetController + retries del adaptador + ExtraUsage OFF que verifica
ops); los intentos reales quedan en la traza del provider.
"""

from __future__ import annotations

import logging

import httpx

from app.core.config import Settings, get_settings
from app.llm.adapters import DisabledProvider
from app.llm.base import LLMProvider
from app.llm.factory import _opencode_go, create_llm_provider
from app.llm.tenant_config import current_tenant_llm_config

logger = logging.getLogger(__name__)

#: Endpoint Go aprobado. Cualquier otro (incluido un bridge local) invalida
#: la config dedicada: una URL distinta podría servir otro modelo cobrando
#: como Go.
THESIS_GO_ENDPOINT = "https://opencode.ai/inference/go/openai/v1"

#: Ruta anterior, aun aceptada (mismo proveedor y origen) para que un .env
#: antiguo no apague la narrativa. Cualquier otra se rechaza.
THESIS_GO_LEGACY_ENDPOINT = "https://opencode.ai/zen/go/v1"

#: Allowlist cerrada del modelo aprobado para las narrativas de tesis.
THESIS_GO_ALLOWED_MODELS = frozenset({"deepseek-v4.1-flash"})


def _global_thesis_chain(
    settings: Settings, client: httpx.AsyncClient | None
) -> LLMProvider:
    """Go primario + respaldo secuencial free/Gemini con presupuesto de tesis.

    Es la cadena de fondo de plataforma (mismos builders verificados:
    modelo free aprobado y Gemini solo con plan gratuito confirmado) con
    el tope de salida de la narrativa extensa, para que el respaldo no
    la trunque. Sin respaldos disponibles devuelve el primario solo.
    """
    from app.llm.chat_provider import create_background_llm_provider

    return create_background_llm_provider(
        settings, client=client, backup_max_output_tokens=16_000
    )


def create_thesis_narrative_provider(
    settings: Settings | None = None,
    *,
    client: httpx.AsyncClient | None = None,
) -> LLMProvider:
    """Provider para las narrativas de tesis según ``THESIS_GO_ENABLED``.

    Ver docstring del módulo: global si disabled, Go dedicado si enabled y
    válido, ``DisabledProvider`` con motivo si enabled e inválido.
    """
    settings = settings or get_settings()
    if settings.gemini_only:
        # Modo explicito Gemini unico: la tesis tampoco usa el Go dedicado.
        return create_llm_provider(settings, client=client)
    # Explicit Hy4 selection uses the shared zero-cost transport, including
    # worker scope. Never feed this ID to the legacy Go/cascade path.
    if (settings.thesis_go_model or "").strip() == "hy4-flash-free":
        from app.llm.hy4 import create_hy4_provider, promotion_ended

        if promotion_ended():
            return DisabledProvider("hy4_promotion_window_ended_no_paid_restore")
        return create_hy4_provider(settings, client)
    from app.llm.free_only import free_only_provider, restricted
    if restricted(settings):
        return free_only_provider(settings, client)
    from app.llm.hy4 import replacement_provider
    promoted = replacement_provider(settings, client, model=settings.thesis_go_model)
    if promoted is not None:
        return promoted
    if current_tenant_llm_config() is not None:
        # Clave propia del tenant: sin respaldos de plataforma, como en
        # chat/fondo/debate. Su proveedor nunca se mezcla con el de GerarAI.
        return create_llm_provider(settings, client=client)
    if not getattr(settings, "thesis_go_enabled", False):
        return _global_thesis_chain(settings, client)

    base_url = (settings.thesis_go_base_url or "").strip().rstrip("/")
    model = (settings.thesis_go_model or "").strip()
    key = settings.thesis_go_api_key
    if base_url not in (THESIS_GO_ENDPOINT, THESIS_GO_LEGACY_ENDPOINT):
        logger.warning(
            "thesis Go dedicado: endpoint no aprobado (%r); narrativa omitida",
            base_url,
        )
        return DisabledProvider("thesis_go_endpoint_not_approved")
    if not (key and key.strip()):
        logger.warning("thesis Go dedicado: sin THESIS_GO_API_KEY; narrativa omitida")
        return DisabledProvider("thesis_go_api_key_not_configured")
    if model not in THESIS_GO_ALLOWED_MODELS:
        logger.warning(
            "thesis Go dedicado: modelo %r fuera de la allowlist; narrativa omitida",
            model,
        )
        return DisabledProvider("thesis_go_model_not_allowed")

    dedicated = settings.model_copy(
        update={
            "llm_provider": "opencode-go",
            "llm_model_overrides": {},
            "opencode_go_api_key": key,
            "opencode_go_base_url": base_url,
            "opencode_go_model": model,
            # Fail-closed real: sin fallback interno del adaptador. Si Go
            # falla, la narrativa se omite; nunca otro modelo facturable
            # presentado como Go.
            "opencode_go_fallback_model": "",
        }
    )
    return _opencode_go(dedicated, client=client)
