"""Huecos finales de cobertura de ThesisService.

Tarjeta (faltantes genericos, noticias sin texto, etiquetas de fecha por
procedencia y recencia), deduplicacion de presentes en _split_missing_ask,
claim de supuestos indicativos, y arcos sueltos de los constructores de
markdown (pendings sin separador, consenso sin rango/lectura/aviso y
pipeline de expertos sin entradas guardadas).
"""

from datetime import UTC, datetime, timedelta

from app.models import Company
from app.services.thesis_service import ThesisService, _split_missing_ask


def _company() -> Company:
    return Company(
        ticker="AAPL", name="Apple", exchange="NASDAQ", currency="USD",
        sector="Tech", industry="Tech", company_type="holding",
        valuation_model="unassigned", special_sources=[], special_risks=[], factor_tags=[],
    )


# -- tarjeta: faltantes genericos ------------------------------------------------

def test_card_summary_insuficiente_sin_faltantes_concretos():
    """Sin missing concretos ni excluidos no se inventa una lista: mensaje generico."""
    service = ThesisService()
    valuation = {"status": "insufficient_data", "missing_inputs": [], "trace": {}}
    text = service._card_summary(_company(), valuation, "hipotesis")
    assert "faltan datos financieros basicos." in text
    assert "no publicable todavía" in text


# -- tarjeta: noticias ------------------------------------------------------------

def test_card_summary_omite_noticia_sin_texto():
    """Ni titular del medio ni titulo: la noticia no aporta y se salta entera."""
    service = ThesisService()
    news = [{"title": "", "source_headline": "", "source": "Medio"}]
    text = service._card_summary(_company(), {"status": "ok"}, "hipotesis", news)
    assert text == "hipotesis"


def test_card_summary_etiqueta_fecha_de_ingesta():
    """Fecha sin procedencia de publicacion: se etiqueta como ingesta y la
    noticia no puede venderse como titular reciente."""
    service = ThesisService()
    news = [{
        "source_headline": "Meta presenta Muse",
        "date": "2026-11-01T10:00:00+00:00",
        "source": "Medio",
        "date_source": "ingested_at_fallback",
    }]
    text = service._card_summary(_company(), {"status": "ok"}, "hipotesis", news)
    assert "fecha de ingesta" in text
    assert "Titulares materiales destacados" in text
    assert "Titulares recientes" not in text


def test_card_summary_titular_sin_fecha_no_es_reciente():
    """Procedencia «source» pero sin fecha: recencia imposible de afirmar."""
    service = ThesisService()
    news = [{"source_headline": "Apple lanza algo", "source": "Medio", "date_source": "source"}]
    text = service._card_summary(_company(), {"status": "ok"}, "hipotesis", news)
    assert "Titulares materiales destacados" in text
    assert "Titulares recientes" not in text
    assert "publicado el" not in text


def test_card_summary_fecha_invalida_no_es_reciente():
    """Fecha que no parsea: se rechaza como una demasiado vieja, sin explotar."""
    service = ThesisService()
    news = [{
        "source_headline": "Apple lanza algo",
        "date": "no-es-una-fecha",
        "source": "Medio",
        "date_source": "source",
    }]
    text = service._card_summary(_company(), {"status": "ok"}, "hipotesis", news)
    assert "Titulares materiales destacados" in text
    assert "Titulares recientes" not in text


def test_card_summary_fecha_tz_aware_reciente():
    """Fecha de publicacion con zona horaria dentro de la ventana: reciente."""
    service = ThesisService()
    fecha = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    news = [{"source_headline": "Apple lanza algo", "date": fecha, "source": "Medio", "date_source": "source"}]
    text = service._card_summary(_company(), {"status": "ok"}, "hipotesis", news)
    assert "Titulares recientes" in text
    assert "publicado el" in text


# -- _split_missing_ask: deduplicacion por metrica --------------------------------

def test_split_missing_ask_deduplica_por_metrica_excluida():
    """Dos keys de missing cubiertas por la MISMA metrica excluida cuentan una vez."""
    excluidos = [{
        "metric": "revenue",
        "available_period": "2025-12-31:FY",
        "anchor_period": "2026-03-31:Q1",
        "reason": "period_mismatch",
    }]
    ausentes, presentes = _split_missing_ask(
        ["no_revenue_reported", "no_revenue_reported"], excluidos
    )
    assert ausentes == []
    assert len(presentes) == 1
    assert presentes[0]["metric"] == "revenue"


# -- _build_claims: supuestos indicativos ------------------------------------------

def test_build_claims_supuestos_indicativos_con_suelo_de_ingresos():
    """El rango indicativo se declara como supuesto, nunca como dato reportado."""
    service = ThesisService()
    valuation = {
        "status": "partial",
        "trace": {
            "valuation_basis": "indicative_assumptions",
            "assumed": {"fcf_margin_base": 0.2, "fcf_margin_band": [0.15, 0.25], "revenue_floor_used": True},
        },
    }
    claims = service._build_claims(_company(), {}, valuation)
    claim = next(c for c in claims if c["predicate"] == "valuation_assumptions")
    assert "supone un margen FCF base" in claim["claim"]
    assert "suelo de ingresos de $1" in claim["claim"]
    assert "no son datos reportados" in claim["claim"]
    assert claim["source_id"] is None
    assert claim["source_type"] == "valuation_engine"


def test_build_claims_supuestos_indicativos_sin_suelo():
    service = ThesisService()
    valuation = {
        "status": "partial",
        "trace": {
            "valuation_basis": "indicative_assumptions",
            "assumed": {"fcf_margin_base": 0.2, "fcf_margin_band": [0.15, 0.25], "revenue_floor_used": False},
        },
    }
    claims = service._build_claims(_company(), {}, valuation)
    claim = next(c for c in claims if c["predicate"] == "valuation_assumptions")
    assert "suelo de ingresos" not in claim["claim"]


# -- _pendings_markdown: excluidos sin bloques previos ----------------------------

def test_pendings_markdown_excluidos_sin_separador_inicial():
    """Solo hay excluidos: la seccion abre directo, sin linea en blanco inicial."""
    service = ThesisService()
    valuation = {
        "missing_inputs": [],
        "excluded_inputs": [{
            "metric": "shares_diluted",
            "available_period": "2025-12-31:FY",
            "anchor_period": "2026-03-31:Q1",
            "reason": "period_mismatch",
        }],
    }
    md = service._pendings_markdown(valuation, {}, {})
    assert md.splitlines()[0] == "Datos que ya tenemos aunque no alimentan la valoración:"
    assert "`shares_diluted`" in md


# -- _consensus_markdown: sin rango, sin lectura, sin aviso ------------------------

def test_consensus_markdown_sin_rango_ni_lectura_ni_aviso():
    """Consenso sin low/high: no hay linea de rango; sin reason no hay lectura;
    estado ok no muestra el aviso de revisar."""
    service = ThesisService()
    md = service._consensus_markdown({
        "status": "ok",
        "our_value": 140.0,
        "consensus": {"mean": 150.0},
        "gap_pct": 0.05,
        "threshold": 0.35,
    })
    assert "Contraste con el consenso" in md
    assert "Rango de objetivos" not in md
    assert "Lectura:" not in md
    assert "Aviso: revisar" not in md
    assert "Fuente del consenso" in md


def test_consensus_markdown_rango_parcial_solo_low():
    """Solo uno de low/high: el rango se imprime con N/D en el extremo ausente."""
    service = ThesisService()
    md = service._consensus_markdown({
        "status": "revisar",
        "our_value": 140.0,
        "consensus": {"mean": 150.0, "low": 120.0},
        "gap_pct": 0.4,
        "threshold": 0.35,
        "reason": "desviacion alta",
    })
    assert "Rango de objetivos" in md
    assert "N/D" in md
    assert "Lectura: desviacion alta." in md
    assert "Aviso: revisar" in md


# -- _expert_inputs_markdown: etapa sin entradas guardadas -------------------------

def test_expert_inputs_markdown_etapa_sin_stored():
    """Una etapa sin entradas guardadas no imprime esa linea; las firmas si."""
    service = ThesisService()
    md = service._expert_inputs_markdown({
        "status": "ok",
        "recopilador": {"status": "ok"},
        "analista": {"status": "ok", "firms": ["Firma A", "Firma B"]},
    })
    assert "Recopilador: `ok`." in md
    assert "Entradas guardadas" not in md
    assert "Firmas que cumplen el ranking: Firma A, Firma B." in md
