from contextlib import contextmanager
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import delete, or_, select

import main
from app.core.database import SessionLocal, get_db, init_db
from app.models import Company, ExternalClaim, NewsEvent, Position, Tenant, ThesisChange
from app.services.source_hierarchy_service import classify_source
from tests.auth_helpers import csrf_client

TARGET_TICKER = "MATBIG"
OTHER_TICKER = "MATOTH"
# Simula lo que otros tests del mismo worker de xdist dejan en la base de la
# sesion: una posicion en otra divisa y sin valor en base. Con ella el peso
# global se rompia (los dos tests de peso fallaban solo en paralelo).
LEFTOVER_TICKER = "MATLEFT"


def cleanup_materiality_artifacts() -> None:
    init_db()
    db = SessionLocal()
    try:
        companies = db.scalars(select(Company).where(Company.ticker.in_([TARGET_TICKER, OTHER_TICKER, LEFTOVER_TICKER]))).all()
        company_ids = [company.id for company in companies]
        if company_ids:
            news_events = db.scalars(select(NewsEvent).where(NewsEvent.company_id.in_(company_ids))).all()
            summaries = [event.summary for event in news_events if event.summary]
            if summaries:
                db.execute(delete(ExternalClaim).where(ExternalClaim.claim.in_(summaries)))
            db.execute(delete(ThesisChange).where(ThesisChange.company_id.in_(company_ids)))
            db.execute(delete(NewsEvent).where(NewsEvent.company_id.in_(company_ids)))
            db.execute(delete(Position).where(Position.company_id.in_(company_ids)))
        db.execute(
            delete(ExternalClaim).where(
                or_(
                    ExternalClaim.claim.like(f"%{TARGET_TICKER}%"),
                    ExternalClaim.claim.like(f"%{OTHER_TICKER}%"),
                )
            )
        )
        for company in companies:
            db.delete(company)
        db.commit()
    finally:
        db.close()


def create_company(db, ticker: str, name: str) -> Company:
    company = Company(
        ticker=ticker,
        name=name,
        exchange="TEST",
        currency="USD",
        sector="Software",
        industry="Application Software",
        company_type="standard",
        valuation_model="standard_dcf",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    db.flush()
    return company


@contextmanager
def own_tenant():
    """Tenant propio para el test: el peso de materialidad suma las posiciones
    del tenant (todas sus carteras, igual que la pagina de cartera, Cerebro y
    el panel de la ficha), asi que solo lo que crea el test entra en la cuenta.
    Devuelve una fabrica de sesiones de ese tenant y enruta la API a el."""
    init_db()
    with SessionLocal() as db:
        tenant = Tenant(external_id=f"materiality-{uuid4().hex[:12]}", name="materiality test")
        db.add(tenant)
        db.commit()
        tenant_id = tenant.id

    def session():
        db = SessionLocal()
        db.info["tenant_id"] = tenant_id
        return db

    def override():
        db = session()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override
    try:
        yield session
    finally:
        main.app.dependency_overrides.pop(get_db, None)
        cleanup_materiality_artifacts()
        with SessionLocal() as db:
            db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            db.commit()


def leave_foreign_position_behind() -> None:
    """Posicion sin tenant (como las de otros tests legacy), en EUR y sin valor en base."""
    db = SessionLocal()
    try:
        company = create_company(db, LEFTOVER_TICKER, "Materiality Leftover")
        db.add(Position(
            company_id=company.id, quantity=Decimal("1"), average_cost=Decimal("1"),
            market_price=Decimal("1"), market_value=Decimal("90000000000000"),
            unrealized_pnl=Decimal("0"), currency="EUR", base_currency="EUR",
            source="test_materiality",
        ))
        db.commit()
    finally:
        db.close()


def create_position(db, company: Company, market_value: str) -> None:
    db.add(
        Position(
            company_id=company.id,
            quantity=Decimal("10"),
            average_cost=Decimal("10"),
            market_price=Decimal("10"),
            market_value=Decimal(market_value),
            unrealized_pnl=Decimal("0"),
            currency="USD",
            source="test_materiality",
        )
    )


def test_news_materiality_uses_portfolio_weight_and_source_hierarchy():
    cleanup_materiality_artifacts()
    leave_foreign_position_behind()
    with own_tenant() as tenant_session:
        db = tenant_session()
        try:
            target = create_company(db, TARGET_TICKER, "Materiality Target")
            other = create_company(db, OTHER_TICKER, "Materiality Other")
            create_position(db, target, "600000000000")
            create_position(db, other, "400000000000")
            db.commit()
        finally:
            db.close()
        _assert_news_materiality(csrf_client(main.app))


def _assert_news_materiality(client) -> None:
    response = client.post(
        "/api/news/manual",
        json={
            "text": (
                f"Materiality Target ({TARGET_TICKER}) reports earnings "
                "and updates guidance after a margin miss."
            ),
            "source": "company_ir",
            "url": "https://ir.example.com/news",
        },
    )
    assert response.status_code == 200
    payload = response.json()

    assert payload["requires_update"] is True
    assert payload["materiality_score"] >= 7
    assert payload["source_tier"] == "tier_2_company"
    assert payload["portfolio_weight"] >= 0.55
    assert payload["model_route"] == "deep_thesis"
    assert any("portfolio_weight=" in reason for reason in payload["materiality_reasons"])

    events = client.get("/api/news")
    assert events.status_code == 200
    event = next(item for item in events.json() if item["ticker"] == TARGET_TICKER)
    assert event["source_tier"] == "tier_2_company"
    assert event["portfolio_weight"] >= 0.55
    assert event["materiality_reasons"]


def test_source_hierarchy_classifies_regulatory_urls_as_highest_tier():
    tier = classify_source("feed", "https://www.sec.gov/Archives/edgar/data/example")
    assert tier.key == "tier_1_regulatory"
    assert tier.trust_score == 1.0


def test_source_tier_catalog_is_exactly_the_known_nine():
    """Tripwire: si SOURCE_TIERS crece, la etiqueta UI (etiquetaTierFuente en
    lib/labels.ts) debe crecer con él - un tier sin etiqueta se pinta crudo
    en /research/news (F175)."""
    from app.services.source_hierarchy_service import SOURCE_TIERS

    assert sorted(SOURCE_TIERS) == [
        "tier_1_regulatory",
        "tier_2_company",
        "tier_3_transcript",
        "tier_4_reputable_media",
        "tier_5_data_provider",
        "tier_6_bootstrap",
        "tier_7_user_input",
        "tier_8_social",
        "tier_unknown",
    ]


def test_event_type_catalog_is_exactly_the_known_six():
    """Tripwire: el backend solo emite event_type desde MATERIAL_KEYWORDS o el
    fallback 'general_news' (MaterialityService.assess_news). Si el catálogo
    crece, la etiqueta UI (etiquetaTipoEvento en lib/labels.ts) debe crecer
    con él - un tipo sin etiqueta se pinta crudo en /research/news (F175)."""
    from pathlib import Path

    from app.services.materiality_service import MATERIAL_KEYWORDS

    assert sorted(MATERIAL_KEYWORDS) == [
        "capacidad",
        "capital_allocation",
        "cliente",
        "contract",
        "dilution",
        "earnings",
        "financiacion",
        "lanzamiento",
        "permiso",
        "produccion",
        "regulatory",
    ]
    import json

    catalog_root = Path(__file__).resolve().parents[2] / "lib" / "i18n" / "messages"
    for locale in ("es", "en"):
        labels = json.loads((catalog_root / locale / "labels.json").read_text(encoding="utf-8"))["eventTypes"]
        for event_type in [*MATERIAL_KEYWORDS, "general_news"]:
            translated = labels.get(event_type)
            assert isinstance(translated, str) and translated.strip() and translated != event_type, (
                f"eventTypes ({locale}) no traduce '{event_type}' y se pintaría crudo"
            )


def test_portfolio_weight_convierte_a_divisa_base_con_divisas_mezcladas():
    """Peso de una acción japonesa: 2.000.000 JPY (12.000 € en base) frente a
    100.000 € de otra posición. A mano: 12.000 / 112.000 = 10,71 %
    (ajuste de materialidad +1). Antes se sumaban JPY y EUR como la misma
    unidad: 2.000.000 / 2.100.000 = 95,2 % (ajuste +2)."""
    from app.services.materiality_service import MaterialityService

    cleanup_materiality_artifacts()
    leave_foreign_position_behind()
    with own_tenant() as tenant_session:
        _assert_mixed_currency_weight(tenant_session(), MaterialityService())


def _assert_mixed_currency_weight(db, service) -> None:
    try:
        target = create_company(db, TARGET_TICKER, "Materiality Target")
        other = create_company(db, OTHER_TICKER, "Materiality Other")
        db.add(Position(
            company_id=target.id, quantity=Decimal("100"), average_cost=Decimal("20000"),
            market_price=Decimal("20000"), market_value=Decimal("2000000"),
            unrealized_pnl=Decimal("0"), currency="JPY", base_currency="EUR",
            market_value_base=Decimal("12000"), source="test_materiality",
        ))
        db.add(Position(
            company_id=other.id, quantity=Decimal("1000"), average_cost=Decimal("100"),
            market_price=Decimal("100"), market_value=Decimal("100000"),
            unrealized_pnl=Decimal("0"), currency="EUR", base_currency="EUR",
            source="test_materiality",
        ))
        db.commit()
        weight = service.portfolio_weight(db, target)
        assert abs(weight - 12000 / 112000) < 1e-9
        assert service._portfolio_adjustment(weight) == 1
    finally:
        db.close()


def test_trade_resumption_does_not_inherit_halt_criticality():
    """Repro prod 28-oct-2026: «Canadian Investment Regulatory Organization
    Trade Resumption - BN.PF.N» salía 10/10 negativo con aviso de tesis por
    heredar «halt» del cuerpo del aviso. La reanudación no es un halt."""
    from app.core.database import SessionLocal, init_db
    from app.services.materiality_service import MaterialityService

    init_db()
    db = SessionLocal()
    try:
        service = MaterialityService()
        resumption = service.assess_news(
            db,
            None,
            "Canadian Investment Regulatory Organization Trade Resumption - "
            "BN.PF.N. Trading resumes in the shares after the trading halt.",
            "company_ir",
            "https://example.com/resumption",
            use_jev=False,
        )
        assert resumption.materiality_score < 10
        assert resumption.impact_direction == "neutral"

        halt = service.assess_news(
            db,
            None,
            "Canadian Investment Regulatory Organization Trading Halt - "
            "BN.PF.N pending material news.",
            "company_ir",
            "https://example.com/halt",
            use_jev=False,
        )
        assert halt.materiality_score == 10
        assert halt.impact_direction == "negative"
    finally:
        db.close()


def test_mainstream_news_sources_are_not_tier_unknown():
    """Repro prod 28-oct-2026: Stock Titan, MarketBeat o el Financial Times
    salían como fuente desconocida (confianza 0,25) cuando son medios
    habituales de la ingesta."""
    for source in ("Stock Titan", "MarketBeat", "Seeking Alpha", "GlobeNewswire"):
        tier = classify_source(source, "https://news.google.com/rss/articles/xyz")
        assert tier.key == "tier_5_data_provider", source
        assert tier.trust_score == 0.68
    ft = classify_source("Financial Times", "https://news.google.com/rss/articles/xyz")
    assert ft.key == "tier_4_reputable_media"
    # Lo genuinamente desconocido sigue en tier_unknown.
    assert classify_source("KuCoin", "https://kucoin.com/news/x").key == "tier_unknown"
    assert classify_source("Random Blog", "https://blog.example.com/x").key == "tier_unknown"


def _assess_with_weight(text: str, weight: float = 0.2):
    from app.services.materiality_service import MaterialityService

    service = MaterialityService()
    service.portfolio_weight = lambda db, company: weight  # type: ignore[method-assign]
    company = Company(ticker="MATGEN", name="Materiality Generic", factor_tags=["speculative"])
    return service.assess_news(None, company, text, "company_ir", "https://ir.example.com/n", use_jev=False)


def test_titular_generico_no_abre_revision_aunque_el_contexto_suba_la_nota():
    # Sin evento concreto el contexto (especulativa, fuente, cartera) solo
    # modula +-1: antes apilaba +4 y el titular genérico salía 7/10
    # «alto» sin hecho (auditoría 2026-12-18). Ni abre revisión ni se
    # pinta como material.
    generic = _assess_with_weight("Materiality Generic (MATGEN) shares edge higher on Tuesday.")
    assert generic.materiality_score < 7
    assert generic.requires_update is False
    assert any("titular generico" in reason for reason in generic.reasons)


def test_evento_concreto_o_termino_critico_si_abren_revision():
    concrete = _assess_with_weight("Materiality Generic (MATGEN) reports earnings and cuts guidance.")
    assert concrete.matched_event_types and concrete.requires_update is True
    assert not any("titular generico" in reason for reason in concrete.reasons)
    critical = _assess_with_weight("Trading halt announced for Materiality Generic (MATGEN).")
    assert critical.requires_update is True


# Un titular por frase castellana nueva: si se quita cualquiera, falla su caso.
_ES_CASOS = [
    ("La dilución de los accionistas preocupa en MATGEN", "dilution"),
    ("Una dilución accionarial inesperada en MATGEN", "dilution"),
    ("Analistas ven dilutivo el nuevo plan de MATGEN", "dilution"),
    ("MATGEN lanza una oferta de acciones", "dilution"),
    ("MATGEN prepara una oferta publica de acciones", "dilution"),
    ("MATGEN cierra una colocación de acciones entre inversores", "dilution"),
    ("Telefónica anuncia una ampliación de capital de 2.000 millones", "dilution"),
    ("Nvidia presenta resultados trimestrales por encima de lo previsto", "earnings"),
    ("MATGEN publica sus resultados anuales", "earnings"),
    ("MATGEN avanza los resultados financieros del año", "earnings"),
    ("Los ingresos de explotación de MATGEN suben", "earnings"),
    ("Los ingresos trimestrales de MATGEN crecen un 20%", "earnings"),
    ("MATGEN bate con una cifra de ingresos récord", "earnings"),
    ("Amazon registra un beneficio neto récord en el tercer trimestre", "earnings"),
    ("Los beneficios trimestrales de MATGEN caen", "earnings"),
    ("MATGEN gana más beneficio por acción de lo esperado", "earnings"),
    ("El margen operativo de MATGEN mejora", "earnings"),
    ("El margen bruto de MATGEN cae", "earnings"),
    ("El margen neto de MATGEN se estrecha", "earnings"),
    ("MATGEN publica una previsión de resultados para el año", "earnings"),
    ("MATGEN publica una previsión de ingresos para el año", "earnings"),
    ("MATGEN recorta sus previsiones de resultados", "earnings"),
    ("Meta eleva sus previsiones de ingresos para el cuarto trimestre", "earnings"),
    ("La CNMV suspende la cotización de MATGEN", "regulatory"),
    ("El regulador financiero estudia a MATGEN", "regulatory"),
    ("El regulador bancario multa a MATGEN", "regulatory"),
    ("Cambio regulatorio golpea a MATGEN", "regulatory"),
    ("Nueva norma regulatoria para MATGEN", "regulatory"),
    ("Abren una investigación de la fiscalía sobre MATGEN", "regulatory"),
    ("Investigación antimonopolio contra MATGEN", "regulatory"),
    ("Rocket Lab consigue un nuevo contrato con la Fuerza Espacial", "contract"),
    ("MATGEN firma un contrato de suministro a cinco años", "contract"),
    ("MATGEN gana un contrato de defensa", "contract"),
    ("MATGEN eleva su cartera de pedidos", "contract"),
    ("Gran adjudicación de contrato para MATGEN", "contract"),
    ("MATGEN suma nuevos clientes", "contract"),
    ("Apple aprueba un programa de recompra de acciones", "capital_allocation"),
    ("MATGEN anuncia un dividendo extraordinario", "capital_allocation"),
    ("MATGEN sube su dividendo trimestral", "capital_allocation"),
    ("MATGEN mantiene su dividendo anual", "capital_allocation"),
    ("MATGEN fija un dividendo por acción de 0,5 euros", "capital_allocation"),
    ("MATGEN adelanta los resultados del primer trimestre", "earnings"),
    ("MATGEN mejora en los resultados del segundo trimestre", "earnings"),
    ("Sorpresa en los resultados del tercer trimestre de MATGEN", "earnings"),
    ("MATGEN presenta los resultados del cuarto trimestre", "earnings"),
    ("MATGEN prepara la escisión de su filial", "capital_allocation"),
    ("MATGEN aprueba la escisión de la filial europea", "capital_allocation"),
    ("MATGEN cierra una venta de activos", "capital_allocation"),
]

# Polisemia castellana: palabras corrientes fuera de contexto bursatil.
_ES_RUIDO = [
    "Los ingresos hospitalarios aumentan en Madrid por la gripe",
    "MATGEN gana terreno al margen de la polémica",
    "La previsión meteorológica para el martes",
    "Los beneficios fiscales de la reforma de la vivienda",
    "Investigación científica sobre el comportamiento de los gatos",
    "El regulador de la liga sanciona al árbitro",
    "Un contrato de alquiler en el centro de Madrid",
    "El dividendo de goles en la liga se dispara",
    "Los resultados del tercer partido de la liga",
    "El tercer trimestre del curso escolar empieza hoy",
]


def test_titulares_reales_en_castellano_abren_revision_y_el_generico_no():
    for headline, event in _ES_CASOS:
        result = _assess_with_weight(headline)
        assert event in result.matched_event_types, headline
        assert result.requires_update is True, headline
    generico = _assess_with_weight("Nvidia sube un 3% en bolsa este martes")
    assert generico.matched_event_types == [] and generico.requires_update is False


def test_castellano_polisemico_no_abre_revision():
    for headline in _ES_RUIDO:
        result = _assess_with_weight(headline)
        assert result.matched_event_types == [], headline
        assert result.requires_update is False, headline


def test_castellano_sin_falsos_amigos():
    # "sec"/"margen" no deben casar dentro de otras palabras.
    result = _assess_with_weight("La seccion de opinion comenta el marginal avance de la bolsa")
    assert result.matched_event_types == []
