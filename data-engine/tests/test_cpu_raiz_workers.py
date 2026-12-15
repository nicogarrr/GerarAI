"""CPU raiz 15-dic-2026: backend / worker-alerts / worker-sec degradaban la BD.

Tres causas, tres guardas:
1. Los actores periodicos de alerts no tenian politica de coalescencia:
   con la BD lenta cada tick apilaba otra copia completa y los 2 hilos
   corrian la misma pasada en paralelo (amplificacion). Ventana < cadencia
   del scheduler para que el siguiente tick nunca quede suprimido.
2. La ingesta de noticias detectaba empresa (catalogo ~2.100 + alias) por
   item ANTES del dedup por URL: el barrido SEC re-pagaba ese escaneo cada
   4 h por filings ya ingeridos. URL conocida = duplicado seguro, se
   descarta antes de snapshots/pin/deteccion.
3. statement_timeout: backend 60 s (4x el presupuesto del cliente web) y
   alerts/sec sin techo (defecto de workers pensado para backfills).
"""
from pathlib import Path
from types import SimpleNamespace

import yaml

from app.workers import dramatiq_app as actors

# actor -> (cadencia del scheduler en segundos, ventana maxima admisible)
_PERIODIC_ALERTS = {
    "evaluate_alert_rules": 5 * 60,
    "dispatch_queue_watchdog": 5 * 60,
    "dispatch_source_health_watchdog": 5 * 60,
    "dispatch_db_connection_watchdog": 5 * 60,
    "dispatch_macro_reminders": 10 * 60,
    "reconcile_alert_deliveries": 10 * 60,
    "dispatch_tracked_news_alerts": 15 * 60,
    "dispatch_insider_alerts": 20 * 60,
    "run_cripto_escaner": 60 * 60,
    "reconcile_alert_analyses": 60 * 60,
    "dispatch_source_freshness_watchdog": 60 * 60,
}


def test_periodic_alert_actors_coalesce_below_their_cadence():
    for name, cadence in _PERIODIC_ALERTS.items():
        policy = actors._COALESCE_POLICIES.get(name)
        assert policy is not None, f"{name} sin politica de coalescencia"
        assert 0 < policy["window"] < cadence, name
        assert "tenant_id" in policy["key_parts"], name


def test_evaluate_alert_rules_cannot_outlive_its_claim():
    # Si la pasada durara mas que la ventana, el claim expiraria en marcha
    # y la copia siguiente entraria en paralelo: time_limit <= ventana.
    window = actors._COALESCE_POLICIES["evaluate_alert_rules"]["window"]
    assert actors.evaluate_alert_rules.options["time_limit"] <= window * 1000


def test_known_url_items_skip_company_detection_and_snapshots(monkeypatch):
    from app.services import news_service

    monkeypatch.setattr(
        news_service,
        "prefetch_news_dedup",
        lambda db, urls, pattern_urls=None: SimpleNamespace(
            known_urls={"https://www.sec.gov/a", "https://www.sec.gov/b"},
            max_id=10,
        ),
    )
    items = [
        SimpleNamespace(title="8-K", text="", url="https://www.sec.gov/a",
                        headline_from_source=False),
        SimpleNamespace(title="10-Q", text="", url="https://www.sec.gov/b",
                        headline_from_source=False),
    ]
    # db=object(): si el camino tocara la BD (snapshots, catalogo, dedup
    # por item) explotaria; el retorno temprano no la necesita.
    response = news_service.NewsService().ingest_news_items(
        object(), items, default_source="sec", connector="sec"
    )
    assert response.received == 2
    assert response.created == 0
    assert response.skipped_duplicates == 2


def test_pick_thesis_for_rules_semantics():
    from app.services.thesis_invalidation_rules import _pick_thesis_for_rules

    def thesis(status, origin=None, rules=None):
        return SimpleNamespace(
            status=status,
            valuation_basis={"invalidation_rules_origin": origin} if origin else {},
            invalidation_rules=rules,
        )

    published = thesis("published")
    draft = thesis("draft")
    final_empty = thesis("final")
    final_rules = thesis("final", rules=[{"metric": "precio"}])
    user_draft = thesis("draft", origin="user")
    shared = thesis("published")

    pick = _pick_thesis_for_rules
    assert pick(published, None, shared, has_tenant=True) is published
    assert pick(user_draft, published, shared, has_tenant=True) is user_draft
    assert pick(draft, published, shared, has_tenant=True) is published
    assert pick(draft, None, shared, has_tenant=True) is shared
    assert pick(final_rules, published, shared, has_tenant=True) is final_rules
    assert pick(final_empty, published, shared, has_tenant=True) is final_empty
    assert pick(final_empty, None, shared, has_tenant=True) is shared
    assert pick(None, None, shared, has_tenant=True) is shared
    assert pick(draft, None, shared, has_tenant=False) is draft


class _ComposeLoader(yaml.SafeLoader):
    pass


_ComposeLoader.add_multi_constructor(
    "!",
    lambda loader, suffix, node: loader.construct_sequence(node)
    if isinstance(node, yaml.SequenceNode)
    else loader.construct_mapping(node)
    if isinstance(node, yaml.MappingNode)
    else loader.construct_scalar(node),
)


def test_statement_timeouts_bound_backend_alerts_and_sec():
    root = Path(__file__).resolve().parents[2]
    compose = yaml.load(
        (root / "docker-compose.prod.yml").read_text(), Loader=_ComposeLoader
    )
    services = compose["services"]
    assert services["backend"]["environment"]["DB_STATEMENT_TIMEOUT_MS"] == (
        "${DB_STATEMENT_TIMEOUT_MS:-30000}"
    )
    assert services["worker-sec"]["environment"]["DB_STATEMENT_TIMEOUT_MS"] == (
        "${SEC_DB_STATEMENT_TIMEOUT_MS:-120000}"
    )
    assert services["worker-alerts"]["environment"]["DB_STATEMENT_TIMEOUT_MS"] == (
        "${ALERTS_DB_STATEMENT_TIMEOUT_MS:-300000}"
    )
