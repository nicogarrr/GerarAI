"""AlertRuleService contract tests.

Alerts drive what the user acts on: stale data must never trigger, the
cooldown must debounce repeat triggers, missing inputs evaluate honestly,
and rule creation stays idempotent.
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.entities import AlertRule, Base, Company, FinancialFact, MarketPrice, NewsEvent, ResearchAlert
from app.services.alert_rule_service import AlertRuleService


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db: Session) -> Company:
    company = Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def _price(db: Session, company: Company, *, day: date, close: str) -> MarketPrice:
    row = MarketPrice(
        company_id=company.id, date=day, open=Decimal(close), high=Decimal(close),
        low=Decimal(close), close=Decimal(close), adj_close=Decimal(close),
        source="Finnhub",
    )
    db.add(row)
    db.commit()
    return row


def test_create_is_idempotent_and_normalizes_event_rules(db):
    company = _company(db)
    service = AlertRuleService()
    first = service.create(db, company, rule_type="news", operator="==", value=5)
    second = service.create(db, company, rule_type="news", operator="==", value=5)
    assert first.id == second.id
    # Event rules fire on existence: condition normalized to "> 0".
    assert first.condition == {"operator": ">", "value": 0}
    assert first.target == {"kind": "news_event"}
    assert first.active is True
    assert "in_app" in first.channels


def test_fresh_price_match_triggers_and_records(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)

    result = service.evaluate(db, rule)
    assert result["status"] == "triggered"
    assert result["matched"] is True
    assert result["observation"]["status"] == "fresh"
    assert rule.trigger_count == 1
    assert rule.last_triggered_at is not None
    # The alert reached the review/alert pipeline.
    assert db.query(ResearchAlert).count() == 1


def test_snoozed_rule_is_not_evaluated_until_it_expires(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    rule.metadata_ = {**(rule.metadata_ or {}),
                      "snoozed_until": (datetime.now(UTC) + timedelta(days=1)).isoformat()}
    db.commit()

    result = service.evaluate(db, rule)
    assert result["status"] == "snoozed"
    # Ni se compara ni se escribe: no hay disparo ni alerta emitida.
    assert rule.trigger_count == 0
    assert rule.last_evaluated_at is None
    assert db.query(ResearchAlert).count() == 0

    # Caducado: la siguiente pasada vuelve a comparar con el ultimo cierre.
    rule.metadata_ = {**(rule.metadata_ or {}),
                      "snoozed_until": (datetime.now(UTC) - timedelta(minutes=1)).isoformat()}
    db.commit()
    assert service.evaluate(db, rule)["status"] == "triggered"


def test_snoozed_until_corrupto_no_rompe_la_evaluacion(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    rule.metadata_ = {**(rule.metadata_ or {}), "snoozed_until": "no-es-una-fecha"}
    db.commit()

    assert AlertRuleService.snoozed_until(rule) is None
    assert service.evaluate(db, rule)["status"] == "triggered"


def test_stale_observation_never_triggers(db):
    company = _company(db)
    _price(db, company, day=date.today() - timedelta(days=365), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)

    result = service.evaluate(db, rule)
    assert result["status"] == "skipped_stale_observation"
    assert result["matched"] is False  # stale data forced no-match
    assert rule.trigger_count == 0
    assert db.query(ResearchAlert).count() == 0


def test_cooldown_debounces_repeat_triggers(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">",
                          value=200, cooldown_seconds=3600)
    service.evaluate(db, rule)
    second = service.evaluate(db, rule)
    assert second["status"] == "evaluated"
    assert second["cooldown_active"] is True
    assert rule.trigger_count == 1
    # After the cooldown window the same condition triggers again.
    rule.last_triggered_at = datetime.now(UTC) - timedelta(seconds=3601)
    third = service.evaluate(db, rule)
    assert third["status"] == "triggered"
    assert rule.trigger_count == 2


def test_missing_data_evaluates_without_matching(db):
    company = _company(db)
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    result = service.evaluate(db, rule)
    assert result["status"] == "evaluated"
    assert result["matched"] is False
    assert result["observed"] is None
    assert result["observation"]["status"] == "missing"


def test_matches_numeric_and_never_on_none():
    assert AlertRuleService._matches(Decimal("210"), ">", 200) is True
    assert AlertRuleService._matches(Decimal("190"), ">", 200) is False
    assert AlertRuleService._matches(Decimal("200"), ">=", 200) is True
    assert AlertRuleService._matches("hold", "==", "hold") is True
    assert AlertRuleService._matches(None, ">", 0) is False
    assert AlertRuleService._matches(Decimal("1"), "??", 0) is False


def _news(db: Session, company: Company, *, title: str, url: str | None = "https://example.com/n") -> NewsEvent:
    event = NewsEvent(company_id=company.id, title=title, source="rss", url=url, summary="")
    db.add(event)
    db.commit()
    return event


def test_news_rule_cites_the_headline_and_stores_source(db):
    company = _company(db)
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="news", operator=">", value=0)
    event = _news(db, company, title="Apple supera previsiones")

    result = service.evaluate(db, rule)

    assert result["status"] == "triggered"
    alert = db.query(ResearchAlert).one()
    assert "Apple supera previsiones" in alert.message
    assert "valor observado" not in alert.message
    assert alert.metadata_["news_event_id"] == event.id
    assert alert.metadata_["source_url"] == "https://example.com/n"


def test_news_rule_does_not_fire_without_a_verifiable_headline(db):
    company = _company(db)
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="news", operator=">", value=0)
    _news(db, company, title="   ")

    result = service.evaluate(db, rule)

    assert result["status"] == "evaluated"
    assert result["matched"] is False
    assert db.query(ResearchAlert).count() == 0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), "nan", "NaN", "Infinity", "-inf"])
def test_create_rejects_non_finite_threshold(db, bad):
    company = _company(db)
    with pytest.raises(ValueError, match="finite"):
        AlertRuleService().create(db, company, rule_type="price_above", operator=">", value=bad)
    from app.models.entities import AlertRule

    assert db.query(AlertRule).count() == 0


@pytest.mark.parametrize("op", [">", "<", ">=", "<=", "==", "!="])
@pytest.mark.parametrize("bad", ["nan", "NaN", "inf", "-Infinity"])
def test_matches_non_finite_is_false_never_raises(op, bad):
    assert AlertRuleService._matches(Decimal("210"), op, bad) is False
    assert AlertRuleService._matches(Decimal("NaN"), op, 200) is False


def test_legacy_nan_rule_does_not_abort_the_evaluation_pass(db):
    from app.models.entities import AlertRule

    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    good = service.create(db, company, rule_type="price_above", operator=">", value=200)
    legacy = AlertRule(
        company_id=company.id, name="AAPL: legacy nan", rule_type="price_above",
        condition={"operator": ">", "value": "nan"}, target={"kind": "market_price"},
        severity="medium", channels=["in_app"], active=True,
    )
    db.add(legacy)
    db.commit()
    results = service.evaluate_all(db)
    by_id = {r["rule_id"]: r for r in results}
    assert by_id[good.id]["status"] == "triggered"
    assert by_id[legacy.id]["matched"] is False


def test_manual_alert_payload_rejects_non_finite_value():
    from pydantic import ValidationError

    from app.api.routes.alerts import ManualAlertCreate

    for bad in (float("nan"), float("inf"), "nan", "-Infinity"):
        with pytest.raises(ValidationError):
            ManualAlertCreate(ticker="AAPL", alert_type="price_above", operator=">", value=bad)
    assert ManualAlertCreate(ticker="AAPL", alert_type="price_above", operator=">", value="1.5").value == "1.5"
    assert ManualAlertCreate(ticker="AAPL", alert_type="price_above", operator=">", value=200).value == 200


def test_legacy_three_day_setting_cannot_mark_yesterday_price_fresh(db, monkeypatch):
    from types import SimpleNamespace

    from app.services import alert_rule_service as module
    from app.services import price_freshness

    company = _company(db)
    # Cierre NASDAQ de anteayer: más de 24 h desde su cierre en cualquier hora de hoy.
    _price(db, company, day=date.today() - timedelta(days=2), close="210")
    monkeypatch.setattr(price_freshness, "_now", lambda: datetime.now(UTC))
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(market_price_max_age_days=3))
    rule = module.AlertRule(company_id=company.id, target={"kind": "market_price"})
    _, observation = AlertRuleService()._observe(db, rule)
    assert observation["status"] == "stale"


def test_max_age_zero_keeps_today_price_fresh(db, monkeypatch):
    """MARKET_PRICE_MAX_AGE_DAYS=0 significa «solo hoy», no «nunca actual»."""
    from types import SimpleNamespace

    from app.services import alert_rule_service as module

    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(market_price_max_age_days=0))
    rule = module.AlertRule(company_id=company.id, target={"kind": "market_price"})
    _, observation = AlertRuleService()._observe(db, rule)
    assert observation["status"] == "fresh"



def _london_price(db: Session, company: Company, *, day: date, close: str, unit: str) -> None:
    db.add(MarketPrice(
        company_id=company.id, date=day, open=Decimal(close), high=Decimal(close), low=Decimal(close),
        close=Decimal(close), adj_close=Decimal(close), source="yahoo_finance", quote_currency=unit,
    ))
    db.commit()


def _london_company(db: Session) -> Company:
    company = Company(
        ticker="VOD.L", name="Vodafone", exchange="LSE", currency="GBp",
        sector="Telecom", industry="Telecom", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_price_change_compares_pence_and_pounds_in_the_same_unit(db):
    """70 GBp ayer y 0,71 GBP hoy es +1,43 %, no -99 %."""
    from app.services import alert_rule_service as module

    company = _london_company(db)
    _london_price(db, company, day=date.today() - timedelta(days=1), close="70", unit="GBp")
    _london_price(db, company, day=date.today(), close="0.71", unit="GBP")
    rule = module.AlertRule(company_id=company.id, target={"kind": "price_change_percent"})
    change, observation = AlertRuleService()._observe(db, rule)
    assert observation["status"] == "fresh"
    assert change == pytest.approx(Decimal("1.428571"), abs=Decimal("0.0001"))


def test_price_change_between_different_moneys_is_not_a_move(db):
    from app.services import alert_rule_service as module

    company = _london_company(db)
    _london_price(db, company, day=date.today() - timedelta(days=1), close="70", unit="GBp")
    _london_price(db, company, day=date.today(), close="0.90", unit="USD")
    rule = module.AlertRule(company_id=company.id, target={"kind": "price_change_percent"})
    change, observation = AlertRuleService()._observe(db, rule)
    assert change is None and observation["status"] == "mixed_units"



def test_price_change_with_legacy_rows_without_unit_still_compares(db):
    """Dos cierres sin `quote_currency` (filas legacy) de Londres: misma unidad,
    el cociente vale; #3162 no debe dejar mudas estas alertas."""
    from app.services import alert_rule_service as module

    company = _london_company(db)
    for day, close in ((date.today() - timedelta(days=1), "100"), (date.today(), "80")):
        db.add(MarketPrice(company_id=company.id, date=day, open=Decimal(close), high=Decimal(close),
                           low=Decimal(close), close=Decimal(close), adj_close=Decimal(close), source="yahoo_finance"))
    db.commit()
    rule = module.AlertRule(company_id=company.id, target={"kind": "price_change_percent"})
    change, observation = AlertRuleService()._observe(db, rule)
    assert observation["status"] == "fresh"
    assert change == Decimal("-20")


def _tesco_company(db: Session, currency: str = "GBP") -> Company:
    company = Company(
        ticker="TSCO.L", name="Tesco", exchange="LSE", currency=currency,
        sector="Retail", industry="Retail", company_type="operating",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(company)
    db.commit()
    return company


def test_price_threshold_in_pounds_is_compared_with_the_close_in_pounds(db):
    """TSCO.L reporta en GBP y cotiza en GBp: la ficha pide el umbral «en GBP».

    250,5 peniques son 2,505 GBP: «por encima de 3 GBP» no debe dispararse
    (antes comparaba 250,5 > 3 y avisaba al instante), «por debajo de 3» sí.
    """
    company = _tesco_company(db)
    _london_price(db, company, day=date.today(), close="250.5", unit="GBp")
    service = AlertRuleService()
    observed, observation = service._observe(db, AlertRule(company_id=company.id, target={"kind": "market_price"}))
    assert observed == Decimal("2.505")
    assert observation["status"] == "fresh"
    assert service._matches(observed, ">", 3) is False
    assert service._matches(observed, "<", 3) is True


def test_price_threshold_same_unit_or_legacy_row_is_unchanged(db):
    company = _london_company(db)  # VOD.L en GBp, umbral «en GBp»
    _london_price(db, company, day=date.today(), close="70", unit="GBp")
    observed, _ = AlertRuleService()._observe(db, AlertRule(company_id=company.id, target={"kind": "market_price"}))
    assert observed == Decimal("70")


def test_price_threshold_without_fx_is_not_compared_across_moneys(db):
    """Cuentas en USD y cotizacion en GBp sin tipo FX: sin observacion, nunca un precio en otra divisa."""
    company = _tesco_company(db, currency="USD")
    _london_price(db, company, day=date.today(), close="250.5", unit="GBp")
    observed, observation = AlertRuleService()._observe(db, AlertRule(company_id=company.id, target={"kind": "market_price"}))
    assert observed is None
    assert observation["status"] == "mixed_units"


def test_yesterdays_close_is_current_before_the_open(db, monkeypatch):
    """A8: a las 09:00 de Madrid el cierre de ayer del NASDAQ es el último real: vigente."""
    from types import SimpleNamespace

    from app.services import alert_rule_service as module
    from app.services import price_freshness

    company = _company(db)
    _price(db, company, day=date(2026, 10, 29), close="210")
    monkeypatch.setattr(price_freshness, "_now", lambda: datetime(2026, 10, 30, 8, 0, tzinfo=UTC))
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(market_price_max_age_days=1))
    rule = module.AlertRule(company_id=company.id, target={"kind": "market_price"})
    value, observation = AlertRuleService()._observe(db, rule)
    assert value == Decimal("210")
    assert observation["status"] == "fresh"
    # Después del cierre del viernes sin cierre nuevo guardado: caduca.
    monkeypatch.setattr(price_freshness, "_now", lambda: datetime(2026, 10, 30, 20, 0, tzinfo=UTC))
    assert AlertRuleService()._observe(db, rule)[1]["status"] == "stale"


def test_ownership_disclosure_remains_news_without_creating_generic_alert(db):
    company = _company(db)
    service = AlertRuleService()
    rule = service.create(db, company, rule_type='news', operator='>', value=0)
    event = _news(db, company, title='Declaración de participación: Vanguard')
    event.event_type = 'ownership_disclosure'
    db.commit()
    result = service.evaluate(db, rule)
    assert result['status'] == 'evaluated'
    assert result['matched'] is False
    assert db.query(ResearchAlert).count() == 0
    assert db.get(NewsEvent, event.id) is not None


def test_triggered_alerts_follow_saved_english_language(db, monkeypatch):
    from app.services import alert_rule_service

    monkeypatch.setattr(alert_rule_service, "generation_language", lambda db: "en")
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    price_rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    service.evaluate(db, price_rule)
    news_rule = service.create(db, company, rule_type="news", operator=">", value=0)
    _news(db, company, title="Apple beats estimates")
    service.evaluate(db, news_rule)
    messages = sorted(a.message for a in db.query(ResearchAlert).all())
    assert messages[0] == f"AAPL: new news for rule «{news_rule.name}»: Apple beats estimates"
    assert messages[1].startswith(f"AAPL: rule «{price_rule.name}» was met (observed value: 210")
    assert all(a.metadata_["language"] == "en" for a in db.query(ResearchAlert).all())


def test_triggered_alert_stays_spanish_by_default(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    service.evaluate(db, rule)
    alert = db.query(ResearchAlert).one()
    assert alert.message.startswith(f"AAPL: se cumplió la regla «{rule.name}» (valor observado: 210")
    assert "language" not in alert.metadata_


def _financial_rule(db: Session, company: Company, *, operator: str, value: str, metric: str) -> AlertRule:
    """Regla con target financial_metric (fuera de create(): llega de filas
    legacy/seed; _target solo mapea los 5 tipos de la API)."""
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=1)
    rule.target = {"kind": "financial_metric", "metric": metric}
    rule.condition = {"operator": operator, "value": value}
    rule.cooldown_seconds = 0
    db.commit()
    return rule


def test_financial_metric_evalua_el_ultimo_ejercicio(db):
    company = _company(db)
    for year, revenue in ((2022, "80"), (2023, "150")):
        db.add(FinancialFact(
            company_id=company.id, metric="revenue", value=Decimal(revenue),
            unit="USD", period="FY", fiscal_year=year,
        ))
    db.commit()
    rule = _financial_rule(db, company, operator=">", value="100", metric="revenue")

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "triggered"
    assert Decimal(str(result["observed"])) == Decimal("150")
    assert result["observation"]["kind"] == "financial_metric"


def test_financial_metric_sin_hecho_no_dispara_y_lo_declara(db):
    company = _company(db)
    rule = _financial_rule(db, company, operator=">", value="100", metric="revenue")

    result = AlertRuleService().evaluate(db, rule)

    assert result["status"] == "evaluated"
    assert result["matched"] is False
    assert result["observed"] is None
    assert result["observation"]["status"] == "missing"


def test_financial_metric_no_lee_el_hecho_de_otra_empresa(db):
    company = _company(db)
    otra = Company(
        ticker="MSFT", name="Microsoft", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )
    db.add(otra)
    db.commit()
    db.add(FinancialFact(
        company_id=otra.id, metric="revenue", value=Decimal("999"),
        unit="USD", period="FY", fiscal_year=2023,
    ))
    db.commit()
    rule = _financial_rule(db, company, operator=">", value="100", metric="revenue")

    result = AlertRuleService().evaluate(db, rule)

    assert result["matched"] is False
    assert result["observation"]["status"] == "missing"


def test_target_no_soportado_se_declara_sin_disparar(db):
    company = _company(db)
    rule = _financial_rule(db, company, operator=">", value="1", metric="revenue")
    rule.target = {"kind": "kind_inexistente"}
    db.commit()

    result = AlertRuleService().evaluate(db, rule)

    assert result["matched"] is False
    assert result["observation"]["status"] == "unsupported_target"


def test_evaluate_all_salta_precio_con_bolsa_cerrada_y_evalua_lo_demas(db):
    """Pasada periódica un día sin sesión: la regla de precio queda como
    estaba (skipped_market_closed, sin evaluar); la de noticias se evalúa."""
    company = _company(db)  # AAPL: NASDAQ
    service = AlertRuleService()
    price_rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    # Segunda regla de precio de la MISMA empresa: su consulta de bolsa sale
    # de la caché de companies de la pasada, no de otro SELECT.
    price_rule_2 = service.create(db, company, rule_type="price_below", operator="<", value=50)
    news_rule = service.create(db, company, rule_type="news", operator="==", value=5)
    sabado = date(2026, 11, 7)  # NASDAQ cerrada

    results = service.evaluate_all(db, skip_closed_markets=True, market_day=sabado)

    by_rule = {r["rule_id"]: r for r in results}
    assert by_rule[price_rule_2.id]["status"] == "skipped_market_closed"
    skipped = by_rule[price_rule.id]
    assert skipped["status"] == "skipped_market_closed"
    assert skipped["matched"] is False
    assert skipped["market_day"] == "2026-11-07"
    # La regla NO pasó por evaluate(): last_result sigue tal cual lo dejó
    # create() ({} por defecto, sin status) y no hubo disparo.
    assert "status" not in (price_rule.last_result or {})
    assert price_rule.trigger_count == 0
    # Una regla que no es de precio se evalúa aunque la bolsa esté cerrada.
    assert by_rule[news_rule.id]["status"] != "skipped_market_closed"
    # Con la bolsa abierta el flag no salta nada: lunes con sesión en NASDAQ.
    db.expire_all()
    results_abierto = service.evaluate_all(db, skip_closed_markets=True, market_day=date(2026, 11, 9))
    assert {r["rule_id"]: r for r in results_abierto}[price_rule.id]["status"] != "skipped_market_closed"
    # Y sin el flag tampoco hay skip aunque la bolsa esté cerrada.
    db.expire_all()
    results_sin_flag = service.evaluate_all(db, skip_closed_markets=False, market_day=sabado)
    assert {r["rule_id"]: r for r in results_sin_flag}[price_rule.id]["status"] != "skipped_market_closed"


def test_regla_huerfana_se_desactiva_y_lo_declara(db):
    """Empresa borrada: la regla se apaga sola en vez de fallar la pasada."""
    company = _company(db)
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    db.delete(company)
    db.commit()

    result = service.evaluate(db, rule)

    assert result == {"rule_id": rule.id, "status": "disabled_missing_company"}
    assert rule.active is False
    assert rule.last_result == {"rule_id": rule.id, "status": "disabled_missing_company"}
    assert db.query(ResearchAlert).count() == 0

    # La pasada completa también la apaga (mismo camino con commit=False).
    rule2 = service.create(db, _company(db), rule_type="price_above", operator=">", value=200)
    db.delete(db.get(Company, rule2.company_id))
    db.commit()
    resultados = service.evaluate_all(db, skip_closed_markets=False, market_day=date(2026, 11, 9))
    por_regla = {r["rule_id"]: r for r in resultados}
    assert por_regla[rule2.id]["status"] == "disabled_missing_company"
    assert rule2.active is False


def test_financial_metric_desempata_mismo_ejercicio_por_el_mas_reciente(db):
    """Mismo fiscal_year: gana el hecho cargado después (created_at), no el
    primero que encuentre el barrido."""
    company = _company(db)
    viejo = FinancialFact(
        company_id=company.id, metric="revenue", value=Decimal("80"),
        unit="USD", period="FY", fiscal_year=2023,
        created_at=datetime(2024, 1, 1, tzinfo=UTC),
    )
    reciente = FinancialFact(
        company_id=company.id, metric="revenue", value=Decimal("150"),
        unit="USD", period="FY", fiscal_year=2023,
        created_at=datetime(2024, 6, 1, tzinfo=UTC),
    )
    db.add_all([reciente, viejo])  # insertar desordenado: no vale "el primero"
    db.commit()
    rule = _financial_rule(db, company, operator=">", value="100", metric="revenue")

    result = AlertRuleService().evaluate(db, rule)

    assert result["observation"]["financial_fact_id"] == reciente.id
    assert Decimal(str(result["observed"])) == Decimal("150")
    assert result["status"] == "triggered"


def test_financial_metric_ignora_hechos_de_otra_metrica(db):
    """Un hecho de revenue no alimenta una regla de roe: la regla declara
    missing en vez de comparar contra la métrica equivocada."""
    company = _company(db)
    db.add(FinancialFact(
        company_id=company.id, metric="revenue", value=Decimal("999"),
        unit="USD", period="FY", fiscal_year=2023,
    ))
    db.commit()
    rule = _financial_rule(db, company, operator=">", value="100", metric="roe")

    result = AlertRuleService().evaluate(db, rule)

    assert result["matched"] is False
    assert result["observed"] is None
    assert result["observation"]["status"] == "missing"


def test_price_alert_includes_company_currency_in_message(db):
    company = _company(db)
    company.currency = "EUR"
    db.commit()
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_above", operator=">", value=200)
    service.evaluate(db, rule)
    alert = db.query(ResearchAlert).one()
    assert "EUR)" in alert.message


def test_close_thresholds_keep_distinct_rules_and_evaluate_exact_values(db):
    company = _company(db)
    _price(db, company, day=date.today(), close="3.195915")
    service = AlertRuleService()
    lower = service.create(db, company, rule_type="price_above", operator=">", value="3.19591436")
    higher = service.create(db, company, rule_type="price_above", operator=">", value="3.19591536")
    assert lower.id != higher.id
    assert lower.condition["value"] == "3.19591436"
    assert higher.condition["value"] == "3.19591536"
    assert service.create(db, company, rule_type="price_above", operator=">", value="3.19591436").id == lower.id
    assert service.evaluate(db, lower)["matched"] is True
    assert service.evaluate(db, higher)["matched"] is False
    alert = db.query(ResearchAlert).one()
    assert alert.title == "AAPL: price_above > ≈3,1959"
    assert alert.metadata_["condition"] == {"operator": ">", "value": "3.19591436"}


def test_one_rule_raising_does_not_abort_the_evaluation_pass(db, monkeypatch):
    """A15 flujos: una regla que revienta al evaluarse no puede tumbar la
    pasada entera (antes abortaba antes del commit y ninguna regla
    posterior se evaluaba, pasada tras pasada)."""
    company = _company(db)
    _price(db, company, day=date.today(), close="210")
    service = AlertRuleService()
    poison = service.create(db, company, rule_type="price_above", operator=">", value=100)
    good = service.create(db, company, rule_type="price_above", operator=">", value=200)
    assert poison.id < good.id  # la envenenada va primero en la pasada

    original_observe = AlertRuleService._observe

    def exploding_observe(self, session, rule, *, _prices=None):
        if rule.id == poison.id:
            raise RuntimeError("dato corrupto de la regla")
        return original_observe(self, session, rule, _prices=_prices)

    monkeypatch.setattr(AlertRuleService, "_observe", exploding_observe)
    results = service.evaluate_all(db)
    by_id = {r["rule_id"]: r for r in results}
    assert by_id[poison.id]["status"] == "error"
    assert by_id[poison.id]["matched"] is False
    # La regla siguiente se evalúa y dispara pese al fallo anterior.
    assert by_id[good.id]["status"] == "triggered"
    assert db.query(ResearchAlert).count() == 1
    # El estado de error queda registrado en la regla, no solo en el log.
    db.expire_all()
    stored = db.get(AlertRule, poison.id)
    assert stored.last_result["status"] == "error"
    assert stored.last_evaluated_at is not None


@pytest.mark.parametrize("value", ["0", "-1"])
def test_nonpositive_position_price_does_not_trigger_a_price_alert(db, value):
    from app.models.entities import Position

    company = _company(db)
    db.add(Position(company_id=company.id, quantity=Decimal("2"),
                    market_price=Decimal(value), currency="USD", source="ibkr_flex"))
    db.commit()
    service = AlertRuleService()
    rule = service.create(db, company, rule_type="price_below", operator="<", value=10)
    result = service.evaluate(db, rule)
    assert result["matched"] is False
    assert result["observation"]["status"] == "missing"
    assert db.query(ResearchAlert).count() == 0


@pytest.fixture
def offline_rules(monkeypatch):
    monkeypatch.setattr("app.services.jev_triage_service.classify_urgency_sync", lambda _: None)
    monkeypatch.setattr("app.services.notification_service.NotificationService.dispatch", lambda *_: {})
    return AlertRuleService()


@pytest.mark.parametrize("batch", [False, True])
def test_future_close_cannot_replace_the_last_two_sessions(db, offline_rules, batch):
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=1), close="100")
    _price(db, company, day=today, close="101")
    _price(db, company, day=today + timedelta(days=1), close="50")
    absolute = offline_rules.create(db, company, rule_type="price_below", operator="<", value=90)
    change = offline_rules.create(db, company, rule_type="price_change", operator="<", value=-20)
    if batch:
        results = offline_rules.evaluate_all(db)
    else:
        results = [offline_rules.evaluate(db, rule) for rule in (absolute, change)]
    by_id = {result["rule_id"]: result for result in results}
    assert all(result["status"] == "evaluated" and not result["matched"] for result in results)
    assert Decimal(by_id[absolute.id]["observed"]) == 101
    assert Decimal(by_id[change.id]["observed"]) == 1
    assert by_id[change.id]["observation"]["latest_date"] == today.isoformat()
    assert db.query(ResearchAlert).count() == 0


def test_future_position_does_not_supply_a_price(db, offline_rules):
    from app.models.entities import Position

    company = _company(db)
    db.add(Position(
        company_id=company.id, quantity=Decimal("2"), market_price=Decimal("5"),
        as_of=date.today() + timedelta(days=1), currency="USD", source="ibkr_flex",
    ))
    db.commit()
    rule = offline_rules.create(db, company, rule_type="price_below", operator="<", value=10)
    result = offline_rules.evaluate(db, rule)
    assert result["observed"] is None and not result["matched"]
    assert result["observation"]["status"] == "missing"
    assert db.query(ResearchAlert).count() == 0


def test_future_close_cannot_anticipate_a_moving_average_cross(db, offline_rules, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "alertas_combinadas_enabled", True)
    company = _company(db)
    today = date.today()
    for age in range(4):
        _price(db, company, day=today - timedelta(days=age), close="10")
    _price(db, company, day=today + timedelta(days=1), close="20")
    rule = offline_rules.create(
        db, company, rule_type="ma_cross", operator="==", value=1,
        spec={"kind": "ma_cross", "fast": 2, "slow": 3, "direction": "up"},
    )
    result = offline_rules.evaluate(db, rule)
    assert result["status"] == "evaluated" and not result["matched"]
    assert result["observation"]["latest_date"] == today.isoformat()
    assert db.query(ResearchAlert).count() == 0


def test_future_close_does_not_bias_the_anomaly_score(db, offline_rules, monkeypatch):
    company = _company(db)
    today = date.today()
    _price(db, company, day=today - timedelta(days=1), close="100")
    _price(db, company, day=today, close="101")
    _price(db, company, day=today + timedelta(days=1), close="200")
    observed = []
    monkeypatch.setattr(
        "app.services.alert_rule_service.daily_changes_pct", lambda prices: observed.extend(prices) or []
    )
    rule = offline_rules.create(db, company, rule_type="price_above", operator=">", value=90)
    assert offline_rules.evaluate(db, rule)["status"] == "triggered"
    assert observed == [100, 101]
