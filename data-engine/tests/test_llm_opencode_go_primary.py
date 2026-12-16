"""Orden 2026-12-16: OpenCode Go deepseek-v4.1-flash primario en todo.

Chat/Cerebro, fondo, expertos/debate y tesis usan Go primero; Gemini solo
entra como respaldo gratuito confirmado tras fallar Go (nunca antes, nunca
en carrera). Esfuerzo por tarea: chat/fondo/debate low (medido igual de
bueno y 1,5-2,7x mas rapido), cartera y tesis profunda high.
"""

from app.core.config import Settings
from app.llm.chat_provider import (
    GEMINI_MODEL,
    GEMINI_MODEL_2,
    GEMINI_MODELS,
    GO_SUBSCRIPTION_MODEL,
    GO_SUBSCRIPTION_PROVIDER,
    OPENCODE_FREE_PROVIDER,
    ChatFallbackProvider,
    SequentialFallbackProvider,
    create_background_llm_provider,
    create_chat_llm_provider,
)
from app.llm.contracts import LLMRequest, Message
from app.llm.factory import create_llm_provider
from app.llm.free_interactive import create_free_interactive_provider
from app.llm.readiness import llm_configuration_issue
from app.llm.thesis_go import create_thesis_narrative_provider

REQUEST = LLMRequest(messages=[Message("user", "hola")], task="chat")


def _settings(**kw) -> Settings:
    base = dict(
        _env_file=None,
        opencode_go_api_key="go-test-key",
        gemini_api_key="gemini-test-key",
        gemini_free_plan_confirmed=True,
    )
    base.update(kw)
    return Settings(**base)


def test_defaults_are_opencode_go_deepseek() -> None:
    settings = _settings()
    assert settings.llm_provider == "opencode-go"
    assert not settings.gemini_only
    assert settings.opencode_go_model == "deepseek-v4.1-flash"
    assert settings.thesis_go_model == "deepseek-v4.1-flash"
    assert settings.chat_go_subscription_enabled
    assert llm_configuration_issue(settings) is None


def test_reasoning_effort_per_task() -> None:
    settings = _settings()
    # Provider-level defaults: fondo y chat eficientes/equilibrados.
    assert settings.opencode_go_reasoning_effort == "low"
    assert settings.opencode_go_chat_reasoning_effort == "low"
    # Secciones: solo cartera y tesis profunda pagan high.
    assert settings.reasoning_effort_for("chat_consulta") == "low"
    assert settings.reasoning_effort_for("chat_general") == "low"
    assert settings.reasoning_effort_for("chat_cartera") == "high"
    assert settings.reasoning_effort_for("tesis_profunda") == "high"
    assert settings.reasoning_effort_for("tesis_noticias") == "low"
    assert settings.reasoning_effort_for("debate") == "low"
    assert settings.reasoning_effort_for("extraccion") == "low"


def test_chat_chain_go_then_free_then_gemini() -> None:
    provider = create_chat_llm_provider(_settings())
    assert isinstance(provider, ChatFallbackProvider)
    assert provider.primary.name == GO_SUBSCRIPTION_PROVIDER
    assert provider.primary.model_router.resolve(REQUEST) == GO_SUBSCRIPTION_MODEL
    assert provider.primary._reasoning_effort == "low"
    chain = [(provider.backup.name, provider.backup_model)] + [
        (member.name, model) for member, model in provider.extra_backups
    ]
    assert chain == [
        (OPENCODE_FREE_PROVIDER, "deepseek-v4.1-flash-free"),
        ("gemini", GEMINI_MODEL),
        ("gemini", GEMINI_MODEL_2),
    ]


def test_gemini_backup_requires_free_plan_confirmation() -> None:
    # Sin confirmar plan gratuito, Gemini no entra ni como respaldo.
    settings = _settings(gemini_free_plan_confirmed=False)
    assert not settings.gemini_chat_fallback_active
    provider = create_chat_llm_provider(settings)
    assert isinstance(provider, ChatFallbackProvider)
    names = [provider.backup.name] + [m.name for m, _ in provider.extra_backups]
    assert "gemini" not in names
    # Forzarlo sin confirmacion falla cerrado al construir el respaldo.
    forced = _settings(
        gemini_free_plan_confirmed=False, gemini_chat_fallback_enabled=True
    )
    try:
        create_chat_llm_provider(forced)
    except ValueError:
        pass
    else:  # pragma: no cover
        raise AssertionError("Gemini forzado sin plan gratuito debe fallar")


def test_background_and_analysis_primary_is_go() -> None:
    settings = _settings()
    analysis = create_llm_provider(settings)
    assert analysis.name == "opencode-go"
    assert analysis.model_router.resolve(REQUEST) == "deepseek-v4.1-flash"
    assert analysis._reasoning_effort == "low"
    background = create_background_llm_provider(settings)
    assert isinstance(background, SequentialFallbackProvider)
    assert background.primary.name == "opencode-go"
    assert background.backup is not None
    assert background.backup.name == OPENCODE_FREE_PROVIDER
    assert background.backup2 is not None
    assert background.backup2.name == "gemini"


def test_debate_primary_is_go_with_low_effort() -> None:
    provider = create_free_interactive_provider(_settings())
    first = provider.members[0]
    assert first.name == "opencode-go"
    assert first.model_router.resolve(REQUEST) == "deepseek-v4.1-flash"
    assert first._reasoning_effort == "low"
    names = [member.name for member in provider.members]
    assert names[1] == OPENCODE_FREE_PROVIDER
    assert names[2:] == ["gemini", "gemini"]


def test_thesis_uses_global_go_by_default() -> None:
    # THESIS_GO_ENABLED=false: la tesis usa el Go global (mismo modelo),
    # sin exigir una segunda clave ni gastar cuota extra de separacion, con
    # la misma cadena de respaldo secuencial que fondo/chat (free y luego
    # Gemini gratuito confirmado) y presupuesto de salida de tesis.
    settings = _settings()
    assert not settings.thesis_go_enabled
    provider = create_thesis_narrative_provider(settings)
    assert isinstance(provider, SequentialFallbackProvider)
    assert provider.primary.name == "opencode-go"
    assert provider.primary.model_router.resolve(REQUEST) == "deepseek-v4.1-flash"
    assert provider.backup is not None
    assert provider.backup.name == OPENCODE_FREE_PROVIDER
    assert provider.backup_models == ("deepseek-v4.1-flash-free",)
    assert provider.backup2 is not None
    assert provider.backup2.name == "gemini"
    assert provider.backup2_models == GEMINI_MODELS
    # La narrativa extensa pide 16.000 tokens: los respaldos no la truncan
    # con los topes cortos del chat.
    assert provider.backup._max_output_tokens == 16_000  # noqa: SLF001
    assert provider.backup2._max_output_tokens == 16_000  # noqa: SLF001


def test_thesis_chain_passes_cost_guard_member_by_member() -> None:
    # La guardia de coste verifica cada miembro de la cadena secuencial:
    # Go aprobado + free verificado + Gemini con plan gratuito confirmado
    # pasa; sin confirmar el plan gratuito de Gemini, bloquea.
    from app.services.llm_proposal_runner import paid_model_risk

    settings = _settings()
    provider = create_thesis_narrative_provider(settings)
    assert paid_model_risk(provider, request=REQUEST, settings=settings) is None

    unconfirmed = _settings(
        gemini_free_plan_confirmed=False, gemini_chat_fallback_enabled=False
    )
    provider = create_thesis_narrative_provider(unconfirmed)
    # Sin confirmacion Gemini ni siquiera se arma en la cadena.
    assert isinstance(provider, SequentialFallbackProvider)
    assert provider.backup2 is None
    assert paid_model_risk(provider, request=REQUEST, settings=unconfirmed) is None
    # Y si una cadena ya construida se evalua sin la confirmacion, bloquea.
    confirmed_chain = create_thesis_narrative_provider(settings)
    assert (
        paid_model_risk(confirmed_chain, request=REQUEST, settings=unconfirmed)
        == "modelo_no_gratuito"
    )


def test_background_services_use_platform_chain_not_primary_only() -> None:
    # Cuellos de botella, noticias de segundo orden, inputs inferidos,
    # propuestas, revision proPicks y extraccion KPI eran los ultimos
    # frentes de fondo con el primario solo: con la cuota Go agotada se
    # perdian aunque free/Gemini respondieran. Todos deben construir la
    # cadena de fondo (que respeta BYOK, Gemini unico, free-only e Hy4).
    import inspect

    from app.api.routes import propicks
    from app.services import (
        bottleneck_discovery_service,
        declared_input_inference_service,
        inferred_input_llm_service,
        kpi_extraction_service,
        llm_proposal_runner,
        second_order_news_service,
    )

    for module in (
        bottleneck_discovery_service,
        second_order_news_service,
        declared_input_inference_service,
        inferred_input_llm_service,
        llm_proposal_runner,
        kpi_extraction_service,
    ):
        assert module.create_background_llm_provider is create_background_llm_provider
    assert "create_background_llm_provider" in inspect.getsource(propicks.review_gems)
    # La guardia propia de cuellos acepta la cadena verificada miembro a
    # miembro y bloquea si Gemini deja de estar confirmado como gratuito.
    settings = _settings()
    chain = create_background_llm_provider(settings)
    assert isinstance(chain, SequentialFallbackProvider)
    assert bottleneck_discovery_service.paid_model_risk(
        chain, "deepseek-v4.1-flash", settings=settings
    ) is None
    unconfirmed = _settings(
        gemini_free_plan_confirmed=False, gemini_chat_fallback_enabled=False
    )
    assert bottleneck_discovery_service.paid_model_risk(
        chain, "deepseek-v4.1-flash", settings=unconfirmed
    ) == "modelo_no_gratuito"
