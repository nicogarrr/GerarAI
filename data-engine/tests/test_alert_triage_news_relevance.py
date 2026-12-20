"""Triaje de alertas + relevancia de noticias (auditoría 2026-12-14 19:02).

4.953 abiertas / 491 críticas sin titular verificable; NVDA con titulares
irrelevantes y repetidos; SAN con noticias de otras empresas.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes.alerts import alert_inbox, list_alerts, open_alerts_count
from app.api.routes.news import news_events
from app.models.entities import Base, Company, NewsEvent, ResearchAlert
from app.services.alert_triage import TriageRow, triage
from app.services.news_relevance import company_is_relevant, is_promotional_noise
from app.services.thesis_news_narrative import news_context

NOW = datetime(2026, 12, 14, 19, 0, tzinfo=UTC)


def _row(id_, **over):
    base = dict(
        id=id_, severity="critical", status="open", alert_type="thesis_invalidation",
        title="NVDA: invalidación por control de exportaciones",
        company_id=1, ticker="NVDA",
        headline="Nvidia confirma restricción de exportaciones a China",
        source_url="https://example.com/nvda-export",
        triggered_at=NOW - timedelta(hours=2), created_at=NOW - timedelta(hours=2),
    )
    base.update(over)
    return TriageRow(**base)


def test_critica_solo_con_titular_fuente_y_fecha():
    rows = triage([
        _row(1, alert_type="tracked_news"),
        _row(2, company_id=2, ticker="SAN", source_url=None, source_name=None,
             headline=None, title="Alerta", alert_type="tracked_news"),
        _row(3, company_id=3, ticker="MSFT", source_url=None, source_name="Reuters",
             alert_type="tracked_news"),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    assert by_id[1] == "critical"
    assert by_id[2] == "medium"  # sin titular ni fuente: no es crítica
    assert by_id[3] == "high"    # fuente declarada sin URL verificable


def test_tesis_sin_titular_no_cuenta_critica_ni_alta_accionable():
    # La invalidación nace de una noticia: sin titular concreto y
    # fuente no cuenta por revisar, aunque la regla acredite el cambio.
    # Inicio la enseñaba «sin titular» y no accionable mientras la
    # campana la contaba alta (re-test 2026-12-18). Espejo de
    # displaySeverity; campana, bandeja e Inicio cuentan lo mismo.
    rows = triage([
        _row(1),
        _row(2, company_id=2, ticker="SAN", source_url=None, source_name=None,
             headline=None),
        _row(3, company_id=3, ticker="MSFT", severity="high", source_url=None,
             source_name=None, headline=None),
        _row(4, company_id=4, ticker="BBB", source_url=None, source_name=None,
             headline=None, title="Revisión necesaria: cambio de tesis"),
        _row(5, company_id=5, ticker="AAA", severity="high",
             source_url="https://example.com/aaa", source_name=None,
             headline=None),
        _row(6, company_id=6, ticker="CCC", severity="high",
             source_url=None, source_name="Reuters"),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    assert by_id[1] == "critical"
    assert by_id[2] == "medium"   # crítica sin titular ni fuente
    assert by_id[3] == "medium"   # alta sin titular ni fuente
    assert by_id[4] == "medium"   # título plantilla sin titular
    assert by_id[5] == "medium"   # enlace sin titular no acredita el hecho
    assert by_id[6] == "high"     # titular concreto + fuente declarada


def test_clickbait_con_url_no_crea_critica_ni_alta_sin_evento_enlazado():
    # Sin NewsEvent que descartar por ajeno (titular en metadata), el
    # clickbait promocional con URL seguía contando como crítica.
    rows = triage([
        _row(1, alert_type="tracked_news", promotional=True,
             headline="Is Nvidia stock a buy right now?",
             source_url="https://example.com/clickbait-1"),
        _row(2, company_id=2, alert_type="news_material_update", severity="high",
             promotional=True, headline="3 reasons to buy Nvidia before the split",
             source_url="https://example.com/clickbait-2"),
        _row(3, company_id=3),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    # Opinión/lista capa a low por género (visible, nunca encabeza).
    assert by_id == {1: "low", 2: "low", 3: "critical"}


def test_regla_de_usuario_de_noticias_sin_titular_no_cuenta_alta():
    # La campana contaba esta alta y la bandeja la pintaba media.
    rows = triage([
        _row(1, alert_type="news", severity="high", user_rule=True,
             headline=None, source_url=None, source_name=None,
             title="Noticia sobre NVDA"),
        # Fuera de noticias la regla explícita conserva su alta.
        _row(2, company_id=2, alert_type="price_above", severity="high",
             user_rule=True, headline=None, source_url=None, source_name=None,
             title="NVDA supera 200"),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    assert by_id == {1: "medium", 2: "high"}


def test_oportunidad_y_vieja_nunca_critica():
    rows = triage([
        _row(1, alert_type="dca_signal"),
        _row(2, company_id=2, ticker="SAN",
             headline="Santander confirma restricción de dividendos",
             source_url="https://example.com/san-vieja",
             triggered_at=NOW - timedelta(days=60),
             created_at=NOW - timedelta(days=60)),
        _row(3, company_id=3, ticker="MSFT",
             headline="Microsoft confirma restricción de exportaciones",
             source_url="https://example.com/msft-vieja",
             triggered_at=NOW - timedelta(days=200),
             created_at=NOW - timedelta(days=200)),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    # Oportunidad DCA: como mucho medium, no alimenta el badge.
    assert by_id == {1: "medium", 2: "low", 3: "info"}


def test_una_critica_por_empresa_y_dedup_mismo_hecho():
    rows = triage([
        _row(1),
        _row(2, headline="Otro hecho grave de Nvidia con fuente",
             source_url="https://example.com/otro",
             triggered_at=NOW - timedelta(hours=1)),
        # Misma URL fuente que la 1, disparada por otra regla: se pliega.
        _row(3, alert_type="tracked_news",
             source_url="https://example.com/nvda-export?utm_source=x"),
    ], NOW)
    assert len(rows) == 2
    assert sum(r.grouped_count for r in rows) == 1
    assert [r.effective_severity for r in rows].count("critical") == 1


def test_same_quote_url_does_not_erase_different_actions():
    url = "https://example.com/quote/NVDA"
    rows = triage([
        _row(i, alert_type=kind, source_url=url)
        for i, kind in enumerate(("price_above", "price_below", "valuation", "tracked_news"), 1)
    ], NOW)
    assert {row.id for row in rows} == {1, 2, 3, 4}


def test_history_does_not_spend_the_company_critical_slot():
    rows = triage([
        _row(1, status="resolved", source_url="https://example.com/closed", triggered_at=NOW),
        _row(2),
        # Hecho distinto del día anterior (titular propio): con el
        # titular literal de la fila 2 sería la misma historia
        # republicada y se plegaría en una pieza, no dos huecos.
        _row(3, headline="Nvidia anuncia una recompra de acciones",
             source_url="https://example.com/older", triggered_at=NOW - timedelta(days=1)),
    ], NOW)
    assert {row.id: row.effective_severity for row in rows if row.status == "open"} == {
        2: "critical", 3: "high",
    }


def test_generic_news_titles_cannot_collapse_unrelated_rows_or_imply_urgency():
    rows = triage([
        _row(i, alert_type="news_alert", source_url=None, source_name="SEC",
             title="Noticia sobre NVDA: NVIDIA anuncia nuevas inversiones", headline=None)
        for i in (1, 2)
    ], NOW)
    assert [(row.id, row.effective_severity) for row in rows] == [(2, "medium"), (1, "medium")]


def test_relevancia_san_y_nvda():
    assert company_is_relevant(
        "SAN", "Banco Santander SA",
        headline="Santander gana un 10 % más y eleva el dividendo",
        summary="",
    )
    assert not company_is_relevant(
        "SAN", "Banco Santander SA",
        headline="El Banco de España sube los tipos de interés",
        summary="La banca española reacciona; Santander cotiza plano.",
    )
    assert not company_is_relevant(
        "NVDA", "NVIDIA Corp",
        headline="NVDA Fastenal supera previsiones trimestrales",
        summary="Fastenal eleva su guía anual.",
    )
    assert company_is_relevant(
        "NVDA", "NVIDIA Corp",
        headline="Nvidia presenta su nueva GPU Blackwell",
        summary="",
    )
    assert is_promotional_noise(
        headline="Is Nvidia stock a buy right now?", text="", source="Motley Fool",
    )
    assert is_promotional_noise(
        headline="This stock could soar 300% — you won't believe why",
        text="", source="",
    )


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.info["tenant_id"] = "tenant-test"
        yield session


def _company(db, ticker, name):
    company = Company(ticker=ticker, name=name, currency="USD", exchange="NASDAQ", company_type="standard", valuation_model="standard_dcf")
    db.add(company)
    db.flush()
    return company


def _news(db, company, title, *, hours=1, source="Reuters", url=None, summary=""):
    event = NewsEvent(
        company_id=company.id, title=title, summary=summary, source=source,
        url=url or f"https://example.com/{abs(hash(title)) % 99999}",
        date=NOW - timedelta(hours=hours), event_type="news",
        materiality_score=5, impact_direction="neutral", requires_update=False,
        metadata_={"date_source": "source", "public": True},
    )
    db.add(event)
    db.flush()
    return event


def test_feed_por_ticker_descarta_ajenas_clickbait_y_agrupa_duplicados(db):
    nvda = _company(db, "NVDA", "NVIDIA Corp")
    _news(db, nvda, "Nvidia presenta su nueva GPU Blackwell para centros de datos")
    _news(db, nvda, "Nvidia presenta su nueva GPU Blackwell para centros de datos",
          source="Bloomberg", hours=2)
    _news(db, nvda, "Fastenal supera previsiones y eleva su guía anual",
          summary="Fastenal crece; Nvidia aparece citada una vez.")
    _news(db, nvda, "Is Nvidia stock a buy right now?", source="Motley Fool")
    _news(db, nvda, "SHAREHOLDER ALERT: Rosen Law Firm reminds Nvidia investors")
    db.commit()

    rows = news_events(db=db, limit=20, offset=0, lane=None, ticker="NVDA", tickers=None)
    titles = [r["title"] for r in rows]
    assert len(rows) == 1
    assert "Blackwell" in titles[0]
    assert rows[0]["coverage_count"] == 2


def test_badge_y_lista_cuentan_lo_mismo_triado(db):
    nvda = _company(db, "NVDA", "NVIDIA Corp")
    for i in range(5):
        db.add(ResearchAlert(
            company_id=nvda.id, alert_type="thesis_invalidation",
            severity="critical", status="open",
            title=f"NVDA invalidación {i} con titular concreto",
            message="m", fingerprint=f"fp-crit-{i}", channels=["in_app"],
            last_triggered_at=NOW - timedelta(hours=i + 1),
            metadata_={"source_url": f"https://example.com/hecho-{i}",
                       "source_name": "Reuters",
                       "event_headline": (
                           "Nvidia recorta las previsiones de ingresos"
                           if i == 0 else f"Nvidia hecho grave número {i} confirmado"
                       )},
        ))
    # Duplicado del hecho 0 por otra regla + crítica sin evidencia.
    db.add(ResearchAlert(
        company_id=nvda.id, alert_type="tracked_news", severity="critical",
        status="open", title="NVDA noticia repetida del mismo hecho",
        message="m", fingerprint="fp-dup", channels=["in_app"],
        last_triggered_at=NOW - timedelta(minutes=30),
        metadata_={"source_url": "https://example.com/hecho-0"},
    ))
    db.add(ResearchAlert(
        company_id=None, alert_type="review", severity="critical",
        status="open", title="Alerta", message="m", fingerprint="fp-sin",
        channels=["in_app"], last_triggered_at=NOW - timedelta(hours=1),
        metadata_={},
    ))
    db.commit()

    count = open_alerts_count(db=db)
    listed = list_alerts(ticker=None, status=None, include_snoozed=False, limit=100, db=db)
    assert count.open == 6  # 5 hechos + 1 sin evidencia; duplicado plegado
    assert count.critical == 1  # solo el recorte explícito y verificado
    assert len(listed) == count.open
    critical = [a for a in listed if a.severity == "critical"]
    assert len(critical) == count.critical
    assert critical[0].title.startswith("NVDA invalidación 0")
    assert next(a for a in listed if a.title == "Alerta").severity not in {"critical", "high"}
    assert any((a.metadata or {}).get("grouped_count") == 1 for a in listed)


def test_narrativa_solo_piezas_relevantes_sin_repetir():
    items = [
        {"id": 1, "source_headline": "Nvidia presenta su nueva GPU Blackwell",
         "date": (NOW - timedelta(hours=2)).isoformat(), "source": "Reuters",
         "url": "https://example.com/1", "summary": ""},
        {"id": 2, "source_headline": "Nvidia presenta su nueva GPU Blackwell",
         "date": (NOW - timedelta(hours=3)).isoformat(), "source": "Bloomberg",
         "url": "https://example.com/2", "summary": ""},
        {"id": 3, "source_headline": "Fastenal supera previsiones trimestrales",
         "date": (NOW - timedelta(hours=1)).isoformat(), "source": "Reuters",
         "url": "https://example.com/3", "summary": "Nvidia citada de pasada."},
        {"id": 4, "source_headline": "Is Nvidia stock a buy right now?",
         "date": (NOW - timedelta(hours=1)).isoformat(), "source": "Motley Fool",
         "url": "https://example.com/4", "summary": ""},
        {"id": 5, "source_headline": "Nvidia firma un acuerdo de suministro con TSMC",
         "date": (NOW - timedelta(hours=5)).isoformat(), "source": "Reuters",
         "url": "https://example.com/5", "summary": ""},
    ]
    rows = news_context(items, NOW, ticker="NVDA", company_name="NVIDIA Corp")
    assert [r["id"] for r in rows] == ["news:1", "news:5"]


def test_relevancia_sin_doble_conteo_ni_cita_al_final():
    # «Banco Santander» dos veces no son 4 menciones: frase y palabra no
    # cuentan doble, y dos apariciones no hacen protagonista.
    assert not company_is_relevant(
        "SAN", "Banco Santander SA",
        headline="La banca europea sube con fuerza",
        summary="Banco Santander cotiza plano. Banco Santander lidera el volumen.",
    )
    # Review ajena que cita a la empresa solo al final del resumen
    # (Nintendo→NVDA heredada): tres menciones tardías no la hacen suya.
    relleno = "La consola se agota en tiendas y el catálogo crece. " * 6
    assert not company_is_relevant(
        "NVDA", "NVIDIA Corp",
        headline="Nintendo Switch 2 review: la consola que todos quieren",
        summary=relleno + "El chip es de Nvidia. Nvidia lo fabrica. Nvidia lo vende.",
    )
    # Repetir un token desnudo no acredita identidad corporativa.
    assert not company_is_relevant(
        "NVDA", "NVIDIA Corp",
        headline="Los chips de IA baten récords de demanda",
        summary="Nvidia lidera la demanda. Nvidia amplía capacidad. Nvidia firma acuerdos.",
    )
    # Protagonista inequívoca en el lead, incluso con titular genérico.
    assert company_is_relevant(
        "NVDA", "NVIDIA Corp",
        headline="Los chips de IA baten récords de demanda",
        summary="Nvidia Corp lidera la demanda. Nvidia amplía capacidad. Nvidia firma acuerdos.",
    )
    assert is_promotional_noise(
        headline="Nvidia stock: buy, sell or hold after earnings?", text="", source="",
    )
    assert is_promotional_noise(
        headline="3 reasons to buy Nvidia before the split", text="", source="",
    )
    assert not is_promotional_noise(
        headline="Analysts raise Nvidia price target after earnings", text="", source="Reuters",
    )


def test_lista_lleva_titular_y_fuente_declarada(db):
    """news_alert con evento enlazado: titular y nombre de fuente viajan
    a la lista (Inicio enseñaba la crítica sin titular ni fuente)."""
    nvda = _company(db, "NVDA", "NVIDIA Corp")
    event = _news(db, nvda, "Nvidia confirma restricción de exportaciones",
                  source="Reuters", url="https://reuters.example/nvda")
    db.add(ResearchAlert(
        company_id=nvda.id, alert_type="news_alert", severity="critical",
        status="open", title="NVDA alerta de noticia", message="m",
        fingerprint="fp-news-alert", channels=["in_app"],
        last_triggered_at=NOW - timedelta(hours=1),
        metadata_={"news_event_id": event.id,
                   "source_url": "https://reuters.example/nvda"},
    ))
    db.commit()
    listed = list_alerts(ticker=None, status=None, include_snoozed=False, limit=10, db=db)
    assert len(listed) == 1
    assert listed[0].event_headline == "Nvidia confirma restricción de exportaciones"
    assert (listed[0].metadata or {}).get("source_name") == "Reuters"


def _news_notice(db, company, event, kind, severity, key, *, url=None):
    now = datetime.now(UTC)
    event.date = now - timedelta(hours=1)
    metadata = {"news_event_id": event.id}
    if url is not None:
        metadata["source_url"] = url
    alert = ResearchAlert(
        company_id=company.id, alert_type=kind, severity=severity, status="open",
        title="Revisión necesaria: noticia material", message="m", fingerprint=f"review-{key}",
        channels=["in_app"], last_triggered_at=now, metadata_=metadata,
    )
    db.add(alert)
    db.flush()
    return alert.id


@pytest.mark.parametrize("kind,severity", [
    ("news_potential_invalidation", "critical"),
    ("news_material_positive", "high"),
])
def test_material_review_and_tracked_notice_keep_the_priority_of_one_source(db, kind, severity):
    company = _company(db, "NVDA", "NVIDIA Corp")
    event = _news(db, company, "Nvidia revisa su previsión de resultados",
                  url="https://example.test/guidance?doc=1")
    review_id = _news_notice(db, company, event, kind, severity, "material")
    _news_notice(db, company, event, "tracked_news", "medium", "copy",
                 url="https://example.test/guidance?utm_source=feed&doc=1")
    db.commit()

    counts = open_alerts_count(db=db)
    assert counts.open == getattr(counts, severity) == 1
    page = alert_inbox(db=db, priority_only=False)
    assert page.open_count == counts and page.total == len(page.items) == 1
    item = page.items[0]
    assert (item.id, item.severity, item.metadata["grouped_count"]) == (review_id, severity, 1)
    assert item.event_headline == event.title and item.source_url == event.url
    assert [row.id for row in list_alerts(db=db, limit=3)] == [review_id]
    assert db.query(ResearchAlert).count() == 2
    assert not db.new and not db.dirty and not db.deleted


@pytest.mark.parametrize("kind", ["news_potential_invalidation", "news_material_positive"])
def test_material_review_applies_news_relevance_but_keeps_primary_and_manual_evidence(db, kind):
    company = _company(db, "NVDA", "NVIDIA Corp")
    keep = set()
    for key, title, source in (
        ("other", "Fastenal revisa su previsión de resultados", "Reuters"),
        ("ad", "Is Nvidia stock a buy right now?", "Motley Fool"),
        ("filing", "Nuevo informe trimestral del emisor", "SEC"),
        ("manual", "Nuevo informe del analista", "manual"),
    ):
        event = _news(db, company, title, source=source, url=f"https://example.test/report?doc={key}")
        row_id = _news_notice(db, company, event, kind, "high", key)
        if key in ("filing", "manual"):
            keep.add(row_id)
    db.commit()

    counts = open_alerts_count(db=db)
    assert counts.open == counts.high == 2
    page = alert_inbox(db=db)
    assert page.open_count == counts and page.total == 2
    assert {row.id for row in page.items} == keep
    assert {row.id for row in list_alerts(db=db, ticker="NVDA", limit=3)} == keep
    assert db.query(ResearchAlert).filter_by(status="open").count() == 4
    assert not db.new and not db.dirty and not db.deleted


def test_triage_covers_every_news_producer_and_legacy_news_alert():
    from app.services.alert_triage import TRIAGED_NEWS_TYPES
    from app.services.news_identity import NEWS_ALERT_TYPES

    assert {*NEWS_ALERT_TYPES, "news_alert"} == TRIAGED_NEWS_TYPES


def test_opposite_reviews_without_document_cannot_merge_on_title_alone():
    rows = triage([
        _row(i, alert_type=kind, source_url=None, source_name="Reuters")
        for i, kind in enumerate(("news_potential_invalidation", "news_material_positive"), 1)
    ], NOW)
    assert len(rows) == 2


def test_material_review_with_unreadable_link_has_no_invented_url(db):
    company = _company(db, "NVDA", "NVIDIA Corp")
    article = _news(db, company, "Nvidia revisa su previsión de resultados", url="https://[incomplete")
    _news_notice(db, company, article, "news_potential_invalidation", "critical", "broken-link")
    db.commit()

    counts = open_alerts_count(db=db)
    assert (counts.open, counts.critical, counts.high) == (1, 0, 1)
    item, = alert_inbox(db=db).items
    assert item.source_url is None and item.metadata["source_name"] == "Reuters"


def test_suceso_con_url_no_crea_critica_ni_alta():
    rows = triage([
        _row(1, alert_type="tracked_news",
             headline="Man killed in crash near Brookfield",
             source_url="https://example.com/crash"),
        _row(2, company_id=2, alert_type="tracked_news", severity="high",
             headline="Tragedia en la carretera: dos víctimas",
             source_url="https://example.com/tragedia"),
        # La muerte de un directivo sí puede ser crítica con fuente.
        _row(3, company_id=3, alert_type="tracked_news",
             headline="Brookfield CEO dies at 70",
             source_url="https://example.com/ceo"),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    assert by_id == {1: "medium", 2: "medium", 3: "critical"}


def test_critica_exige_url_del_hecho_no_portada():
    rows = triage([
        _row(1, source_url="https://reuters.com/"),
        _row(2, company_id=2, ticker="SAN",
             headline="Santander confirma restricción de dividendos",
             source_url="http://localhost:8000/noticia"),
        _row(3, company_id=3, ticker="MSFT",
             headline="Microsoft confirma restricción de exportaciones",
             source_url="https://reuters.com/markets/bn-dividendo"),
    ], NOW)
    by_id = {r.id: r.effective_severity for r in rows}
    # Portada/host local: fuente declarada, no verificable del hecho.
    assert by_id == {1: "high", 2: "high", 3: "critical"}
