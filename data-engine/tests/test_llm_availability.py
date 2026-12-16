from app.core.config import Settings
from app.llm.free_only import free_only_tenant_scope
from app.services.llm_availability import availability


def cfg(**kw):
    return Settings(app_env='test', llm_free_only=True, opencode_go_api_key='test', **kw)


def test_snapshot_has_no_network_and_does_not_claim_verified_quota():
    with free_only_tenant_scope(8):
        out = availability('chat', cfg())
    assert out['state'] == 'unverified'
    assert out['can_start'] is True
    assert out['reason'] == 'not_probed'
    assert 'test' not in str(out)


def test_open_payment_breaker_disables_action_for_matching_key_only(monkeypatch):
    import time

    from app.llm import base
    key = ('opencode-free', 'deepseek-v4.1-flash-free', base._credential_fingerprint({'Authorization': 'Bearer test'}))
    monkeypatch.setitem(base._payment_required_breaker, key, time.monotonic() + 60)
    with free_only_tenant_scope(8):
        out = availability('thesis', cfg())
        other = availability('chat', cfg().model_copy(update={'opencode_go_api_key': 'other'}))
    assert out['state'] == 'paused' and not out['can_start']
    assert 0 < out['retry_after_seconds'] <= 60
    assert out['reason'] == 'payment'
    assert other['can_start']


def test_disabled_and_missing_context_never_offer_ai():
    with free_only_tenant_scope(None):
        assert not availability('analysis', cfg())['can_start']
    with free_only_tenant_scope(8):
        assert availability('analysis', cfg(llm_enabled=False))['state'] == 'off'


def test_all_features_observe_free_quota_breaker(monkeypatch):
    import time

    from app.llm import base
    key = ('opencode-free', 'deepseek-v4.1-flash-free', base._credential_fingerprint({'Authorization': 'Bearer test'}))
    monkeypatch.setitem(base._free_quota_breaker, key, time.monotonic() + 40)
    with free_only_tenant_scope(8):
        for feature in ('chat', 'analysis', 'thesis', 'debate'):
            out = availability(feature, cfg())
            assert not out['can_start'] and out['state'] == 'paused'


def test_composite_is_degraded_when_only_primary_is_blocked(monkeypatch):
    import time

    from app.llm import base
    from app.llm.chat_provider import GO_SUBSCRIPTION_PROVIDER
    s = Settings(app_env='test', llm_free_only=False, opencode_go_api_key='test', chat_go_subscription_enabled=True,
                 opencode_free_chat_fallback_enabled=True)
    key = (GO_SUBSCRIPTION_PROVIDER, 'deepseek-v4.1-flash', base._credential_fingerprint({'Authorization': 'Bearer test'}))
    monkeypatch.setitem(base._payment_required_breaker, key, time.monotonic() + 50)
    out = availability('chat', s)
    assert out['state'] == 'degraded' and out['can_start']
    # El motivo viaja: sin el, el panel no avisaba de la cuota agotada.
    assert out['reason'] == 'payment' and out['retry_after_seconds'] > 0


def test_api_adapter_requires_tenant_and_only_reads_local_snapshot(monkeypatch):
    from types import SimpleNamespace

    import pytest
    from fastapi import HTTPException

    from app.api.routes.settings import get_llm_availability
    monkeypatch.setattr('app.services.llm_availability.availability', lambda feature: {'feature': feature, 'can_start': False})
    assert get_llm_availability('chat', SimpleNamespace(info={'tenant_id': 8}))['feature'] == 'chat'
    with pytest.raises(HTTPException):
        get_llm_availability('chat', SimpleNamespace(info={}))


def _block(monkeypatch, provider, model):
    import time

    from app.llm import base
    key = (provider.name, model, base._credential_fingerprint({'Authorization': f'Bearer {provider._api_key}'}))
    monkeypatch.setitem(base._payment_required_breaker, key, time.monotonic() + 60)


def test_internal_adapter_fallback_is_still_available_and_really_completes(monkeypatch):
    import asyncio

    import httpx

    from app.llm.contracts import LLMRequest, Message
    from app.llm.factory import create_llm_provider
    s = Settings(app_env='test', opencode_go_api_key='test', opencode_go_model='deepseek-v4.1-flash-free',
                 opencode_go_fallback_model='space-bunny-free', llm_free_only=False)
    called = []
    def respond(req):
        import json
        called.append(json.loads(req.content)['model'])
        return httpx.Response(200, json={'choices':[{'message':{'content':'local fallback'},'finish_reason':'stop'}],
                                        'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}})
    p = create_llm_provider(s, client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    _block(monkeypatch, p, 'deepseek-v4.1-flash-free')
    assert availability('analysis', s)['can_start']
    assert availability('analysis', s)['state'] == 'degraded'
    assert asyncio.run(p.complete(LLMRequest([Message('user','hello')], task='main_financial_analysis'))).text == 'local fallback'
    assert called == ['space-bunny-free']
    _block(monkeypatch, p, 'space-bunny-free')
    assert not availability('analysis', s)['can_start']


def test_explicit_models_on_shared_backup_instance_are_not_deduplicated(monkeypatch):
    from app.llm.adapters import OpenAICompatibleProvider
    from app.llm.chat_provider import ChatFallbackProvider
    p = OpenAICompatibleProvider(api_key='test', base_url='https://local.test', default_model='main', provider_name='test', model_overrides={'chat': 'main'})
    shared = OpenAICompatibleProvider(api_key='test', base_url='https://local.test', default_model='unused', provider_name='test')
    chain = ChatFallbackProvider(p, shared, backup_model='backup-one', extra_backups=((shared, 'backup-two'),))
    monkeypatch.setattr('app.llm.chat_provider.create_chat_llm_provider', lambda _: chain)
    _block(monkeypatch, p, 'main')
    _block(monkeypatch, shared, 'backup-one')
    out = availability('chat', Settings(app_env='test'))
    assert out['can_start'] and out['state'] == 'degraded'
    _block(monkeypatch, shared, 'backup-two')
    assert not availability('chat', Settings(app_env='test'))['can_start']


def test_gemini_two_models_and_router_override_are_real_candidates():
    from app.llm.adapters import OpenAICompatibleProvider
    from app.llm.cascade import CascadeProvider
    from app.llm.chat_provider import GEMINI_MODELS, ChatFallbackProvider, SequentialFallbackProvider
    from app.llm.contracts import LLMRequest, Message
    from app.services.llm_availability import _candidates
    req = LLMRequest([Message('user', 'local')], task='chat')
    def provider(name):
        return OpenAICompatibleProvider(api_key='test', base_url='https://local.test', default_model=name,
                                        provider_name='test', model_overrides={'chat':name, 'alias':'resolved'})
    primary, backup, gemini = provider('main'), provider('backup'), provider('gemini-default')
    chain = ChatFallbackProvider(primary, backup, backup_model='alias', backup2=gemini,
                                 extra_backups=((gemini,GEMINI_MODELS[1]),))
    assert [(p, m) for p,m in _candidates(chain,req)] == [(primary,'main'),(backup,'resolved'),(gemini,GEMINI_MODELS[0]),(gemini,GEMINI_MODELS[1])]
    sequence = SequentialFallbackProvider(primary, backup, gemini, backup_models=('alias',), backup2_models=GEMINI_MODELS)
    assert _candidates(sequence,req) == _candidates(chain,req)
    assert _candidates(CascadeProvider((primary,backup)),req) == [(primary,'main'),(backup,'backup')]


def test_suppressed_internal_fallback_does_not_add_nonexistent_route():
    from app.llm.adapters import OpenAICompatibleProvider
    from app.llm.contracts import LLMRequest, Message
    from app.services.llm_availability import _candidates
    p = OpenAICompatibleProvider(api_key='test',base_url='https://local.test',default_model='main',
                                 model_overrides={'chat':'main','alias':'main'},fallback_model='alias')
    assert _candidates(p, LLMRequest([Message('user','local')],task='chat')) == [(p,'main')]


def test_factory_failure_is_off_not_a_promise(monkeypatch):
    def broken(_):
        raise ValueError('invalid configuration')
    monkeypatch.setattr('app.llm.factory.create_llm_provider', broken)
    assert availability('analysis', cfg())['state'] == 'off'

def _two_feature_quota_setup(monkeypatch):
    """Chat y tesis con un candidato distinto cada uno, para que el mínimo
    por función pueda divergir: es lo que pasaba en vivo (9 h en una
    superficie, 24 h en otra) con breakers fijados en momentos distintos."""
    import time
    from types import SimpleNamespace

    from app.llm import base
    chat_provider = SimpleNamespace(name='opencode-go-subscription', _api_key='key-chat', marker='chat')
    thesis_provider = SimpleNamespace(name='opencode-go', _api_key='key-thesis', marker='thesis')

    def fake_candidates(provider, request):
        if getattr(provider, 'marker', None) == 'chat':
            return [(chat_provider, 'model-chat')]
        return [(thesis_provider, 'model-thesis')]

    monkeypatch.setattr('app.services.llm_availability._candidates', fake_candidates)
    monkeypatch.setattr('app.llm.chat_provider.create_chat_llm_provider', lambda _: chat_provider)
    monkeypatch.setattr('app.llm.thesis_go.create_thesis_narrative_provider', lambda _: thesis_provider)
    return base, time.monotonic()


def test_quota_wait_is_the_same_for_every_feature(monkeypatch):
    """A11: una sola fuente de verdad para la espera de cuota.

    La cuota es de la cuenta del proveedor, no de la función. Con el
    breaker del chat fijado 15 h antes que el de la tesis, el mínimo por
    función decía 9 h en el panel global y 24 h en la tesis para el mismo
    bloqueo; ahora ambas superficies ven el bloqueo más largo.
    """
    base, now = _two_feature_quota_setup(monkeypatch)
    monkeypatch.setitem(base._interactive_quota_breaker, ('opencode-go-subscription', 'model-chat'), now + 9 * 3600)
    monkeypatch.setitem(base._interactive_quota_breaker, ('opencode-go', 'model-thesis'), now + 24 * 3600)
    chat = availability('chat', cfg())
    thesis = availability('thesis', cfg())
    assert chat['state'] == 'paused' and thesis['state'] == 'paused'
    assert chat['reason'] == 'quota' and thesis['reason'] == 'quota'
    assert abs(chat['retry_after_seconds'] - thesis['retry_after_seconds']) <= 1
    assert 23 * 3600 < chat['retry_after_seconds'] <= 24 * 3600


def test_plain_rate_limit_wait_stays_per_feature(monkeypatch):
    """La unificación es solo para cuota/pago: un rate limit corto
    (origin) sigue siendo por función y no infla la espera de nadie."""
    base, now = _two_feature_quota_setup(monkeypatch)
    monkeypatch.setitem(base._free_tier_breaker, ('opencode-go-subscription', 'model-chat'), now + 120)
    monkeypatch.setitem(base._free_tier_breaker, ('opencode-go', 'model-thesis'), now + 300)
    chat = availability('chat', cfg())
    thesis = availability('thesis', cfg())
    assert chat['state'] == 'paused' and thesis['state'] == 'paused'
    assert chat['reason'] == 'origin' and thesis['reason'] == 'origin'
    assert 0 < chat['retry_after_seconds'] <= 120
    assert 0 < thesis['retry_after_seconds'] <= 300
    assert chat['retry_after_seconds'] < thesis['retry_after_seconds']


# A13-H1: la pausa dice la fecha REAL de renovación (weekly.resetsAt de Go),
# no solo la espera del breaker (topada a 24 h cuando el reset es el domingo).
def test_availability_shape_includes_resets_at_none_by_default():
    with free_only_tenant_scope(8):
        out = availability('chat', cfg())
    assert out['resets_at'] is None


def test_remember_and_cached_go_resets_at():
    from app.llm.opencode_usage import cached_go_weekly_resets_at, remember_go_quota

    raw = {"usage": {"weekly": {"status": "rate-limited", "percent": 100,
                                "resetsAt": "2999-12-13T00:00:00Z"}}}
    assert remember_go_quota(raw) == "2999-12-13T00:00:00Z"
    assert cached_go_weekly_resets_at() == "2999-12-13T00:00:00Z"
    # A14: resetsAt existe siempre (fin de ventana); sin agotamiento NO es
    # fecha de renovación de una pausa y limpia la caché anterior.
    assert remember_go_quota({"usage": {"weekly": {"status": "ok", "percent": 30,
                                "resetsAt": "2999-12-13T00:00:00Z"}}}) is None
    assert cached_go_weekly_resets_at() is None
    # Payload ilegible no inventa fecha.
    assert remember_go_quota(None) is None
    assert remember_go_quota({"usage": {"weekly": {"resetsAt": "no-es-fecha"}}}) is None


def test_go_quota_monthly_exhausted_is_detected():
    """2026-12-14: mensual al 100 % con la semanal sana dejaba la
    disponibilidad en «unverified» y el Cerebro tardaba >20 s hasta el
    error genérico. Cualquier ventana agotada manda, con la renovación
    más tarde de las agotadas."""
    from app.llm.opencode_usage import go_weekly_exhausted_resets_at, remember_go_quota

    raw = {"usage": {
        "rolling": {"status": "ok", "percent": 10, "resetsAt": "2999-12-15T00:00:00Z"},
        "weekly": {"status": "ok", "percent": 40, "resetsAt": "2999-12-20T00:00:00Z"},
        "monthly": {"status": "rate-limited", "percent": 100,
                    "resetsAt": "2999-12-25T00:00:00Z"},
    }}
    assert go_weekly_exhausted_resets_at(raw) == "2999-12-25T00:00:00Z"
    assert remember_go_quota(raw) == "2999-12-25T00:00:00Z"
    # Semanal y mensual agotadas: manda la renovación más tarde.
    raw["usage"]["weekly"] = {"status": "rate-limited", "percent": 100,
                              "resetsAt": "2999-12-20T00:00:00Z"}
    assert go_weekly_exhausted_resets_at(raw) == "2999-12-25T00:00:00Z"
    # Ninguna agotada: sin fecha, aunque resetsAt exista en todas.
    raw["usage"]["monthly"] = {"status": "ok", "percent": 99,
                               "resetsAt": "2999-12-25T00:00:00Z"}
    raw["usage"]["weekly"] = {"status": "ok", "percent": 40,
                              "resetsAt": "2999-12-20T00:00:00Z"}
    assert go_weekly_exhausted_resets_at(raw) is None


def _go_settings_namespace():
    from types import SimpleNamespace

    return SimpleNamespace(gemini_only=False, chat_go_subscription_enabled=True,
                           llm_free_only=False, thesis_go_enabled=False,
                           opencode_go_api_key='go-key',
                           opencode_go_model='deepseek-v4.1-flash',
                           opencode_go_fallback_model='',
                           chat_go_subscription_base_url='https://opencode.ai/inference/go/openai/v1',
                           opencode_go_session=None)


def test_availability_endpoint_attaches_cached_resets_at_on_quota_pause(monkeypatch):
    from types import SimpleNamespace

    from app.api.routes import settings as settings_routes
    from app.api.routes.settings import get_llm_availability

    paused = {'feature': 'chat', 'state': 'paused', 'can_start': False,
              'reason': 'quota', 'retry_after_seconds': 3600, 'resets_at': None}
    monkeypatch.setattr('app.services.llm_availability.availability', lambda feature: dict(paused))
    monkeypatch.setattr(settings_routes, 'fetch_cached_go_weekly_resets_at',
                        lambda *a, **k: "2999-12-13T00:00:00Z")
    monkeypatch.setattr(settings_routes, 'seed_quota_breakers', lambda *a, **k: None)
    monkeypatch.setattr(settings_routes, 'current_tenant_llm_config', lambda: None)
    monkeypatch.setattr(settings_routes, 'get_settings', _go_settings_namespace)
    out = get_llm_availability('chat', SimpleNamespace(info={'tenant_id': 8}))
    assert out['resets_at'] == "2999-12-13T00:00:00Z"
    assert out['state'] == 'paused' and out['retry_after_seconds'] == 3600


def test_availability_endpoint_restores_pause_after_restart(monkeypatch):
    """A14: sin breakers (reinicio) pero cuota Go agotada -> pausa con fecha."""
    from types import SimpleNamespace

    from app.api.routes import settings as settings_routes
    from app.api.routes.settings import get_llm_availability

    states = iter([
        {'feature': 'thesis', 'state': 'unverified', 'can_start': True,
         'reason': 'not_probed', 'retry_after_seconds': None, 'resets_at': None},
        {'feature': 'thesis', 'state': 'paused', 'can_start': False,
         'reason': 'quota', 'retry_after_seconds': 90000, 'resets_at': None},
    ])
    monkeypatch.setattr('app.services.llm_availability.availability',
                        lambda feature: next(states))
    monkeypatch.setattr(settings_routes, 'fetch_cached_go_weekly_resets_at',
                        lambda *a, **k: "2999-12-13T00:00:00Z")
    seeded = []
    monkeypatch.setattr(settings_routes, 'seed_quota_breakers',
                        lambda pairs, key, until: seeded.append((pairs, key, until)))
    monkeypatch.setattr(settings_routes, 'current_tenant_llm_config', lambda: None)
    monkeypatch.setattr(settings_routes, 'get_settings', _go_settings_namespace)
    out = get_llm_availability('thesis', SimpleNamespace(info={'tenant_id': 8}))
    assert out['state'] == 'paused' and not out['can_start']
    assert out['resets_at'] == "2999-12-13T00:00:00Z"
    assert seeded and ('opencode-go', 'deepseek-v4.1-flash') in seeded[0][0]


def test_availability_endpoint_skips_go_quota_for_byok(monkeypatch):
    from types import SimpleNamespace

    from app.api.routes import settings as settings_routes
    from app.api.routes.settings import get_llm_availability

    ready = {'feature': 'chat', 'state': 'unverified', 'can_start': True,
             'reason': 'not_probed', 'retry_after_seconds': None, 'resets_at': None}
    monkeypatch.setattr('app.services.llm_availability.availability', lambda feature: dict(ready))
    called = []
    monkeypatch.setattr(settings_routes, 'fetch_cached_go_weekly_resets_at',
                        lambda *a, **k: called.append(True) or "2999-12-13T00:00:00Z")
    monkeypatch.setattr(settings_routes, 'current_tenant_llm_config', lambda: object())
    monkeypatch.setattr(settings_routes, 'get_settings', _go_settings_namespace)
    out = get_llm_availability('chat', SimpleNamespace(info={'tenant_id': 8}))
    assert out['resets_at'] is None
    assert called == []


def test_seed_quota_breakers_extends_never_shortens():
    import time

    from app.llm import base

    base.seed_quota_breakers([('opencode-go', 'm')], 'go-key', time.time() + 90000)
    key = ('opencode-go', 'm', base.bearer_fingerprint('go-key'))
    seeded = base._free_quota_breaker[key]
    assert seeded > time.monotonic() + 80000
    # Una fecha más cercana (o pasada) nunca acorta el breaker sembrado.
    base.seed_quota_breakers([('opencode-go', 'm')], 'go-key', time.time() + 60)
    base.seed_quota_breakers([('opencode-go', 'm')], 'go-key', time.time() - 60)
    assert base._free_quota_breaker[key] == seeded
    assert ('opencode-go', 'm') not in base._interactive_quota_breaker


def test_fetch_cached_go_quota_failure_is_cached_briefly(monkeypatch):
    """A15: si /usage falla, no se reconsulta en cada apertura del panel.

    La cache negativa de #8051 solo cubria lecturas validas: con OpenCode
    caido cada comprobacion de disponibilidad pagaba el timeout de 5 s.
    """
    from app.llm import opencode_usage

    monkeypatch.setattr(opencode_usage, "_go_resets_cache", {
        "resets_at": None, "at": 0.0, "checked": False, "failed_at": None,
    })
    calls = []

    async def failing_fetch(*a, **k):
        calls.append(True)
        return None

    monkeypatch.setattr(opencode_usage, "fetch_go_usage", failing_fetch)
    assert opencode_usage.fetch_cached_go_weekly_resets_at(
        "https://opencode.ai/zen/go/v1", "k") is None
    assert opencode_usage.fetch_cached_go_weekly_resets_at(
        "https://opencode.ai/zen/go/v1", "k") is None
    assert len(calls) == 1


def test_fetch_cached_go_quota_failure_keeps_last_known_future_date(monkeypatch):
    """A15: un fallo de /usage no borra la fecha de renovacion conocida."""
    import time as _time

    from app.llm import opencode_usage

    monkeypatch.setattr(opencode_usage, "_go_resets_cache", {
        "resets_at": "2999-12-13T00:00:00Z",
        # Lectura valida ya fuera del TTL de 15 min.
        "at": _time.monotonic() - opencode_usage.GO_RESETS_CACHE_TTL_SECONDS - 1,
        "checked": True, "failed_at": None,
    })

    async def failing_fetch(*a, **k):
        return None

    monkeypatch.setattr(opencode_usage, "fetch_go_usage", failing_fetch)
    assert opencode_usage.fetch_cached_go_weekly_resets_at(
        "https://opencode.ai/zen/go/v1", "k") == "2999-12-13T00:00:00Z"


def test_availability_endpoint_unverified_with_exhausted_quota_warns_with_date(monkeypatch):
    """Cuota agotada hasta el 25 dic aunque la cadena no tocara Go: degradado
    por cuota con fecha, para que el panel avise antes de enviar."""
    from types import SimpleNamespace

    from app.api.routes import settings as settings_routes
    from app.api.routes.settings import get_llm_availability

    unverified = {'feature': 'chat', 'state': 'unverified', 'can_start': True,
                  'reason': 'not_probed', 'retry_after_seconds': None, 'resets_at': None}
    monkeypatch.setattr('app.services.llm_availability.availability', lambda feature: dict(unverified))
    monkeypatch.setattr(settings_routes, 'fetch_cached_go_weekly_resets_at',
                        lambda *a, **k: "2999-12-25T00:00:00Z")
    monkeypatch.setattr(settings_routes, 'seed_quota_breakers', lambda *a, **k: None)
    monkeypatch.setattr(settings_routes, 'current_tenant_llm_config', lambda: None)
    monkeypatch.setattr(settings_routes, 'get_settings', _go_settings_namespace)
    out = get_llm_availability('chat', SimpleNamespace(info={'tenant_id': 8}))
    assert out['state'] == 'degraded' and out['reason'] == 'quota'
    assert out['resets_at'] == "2999-12-25T00:00:00Z"
    assert out['retry_after_seconds'] > 0
