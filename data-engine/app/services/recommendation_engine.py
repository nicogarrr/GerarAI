"""Motor de recomendaciones de inversión del cerebro de GerarAI.

Investigación, no asesoramiento financiero: cada recomendación lleva el
aviso «Not financial advice» y explica qué dato sostiene cada afirmación,
con su fuente. Nada se inventa: un dato ausente se marca ``SIN_DATOS`` y
nunca se sustituye por un valor supuesto.

Diseño
-------
El motor es determinista y no usa LLM: puntúa a partir de los datos que ya
existen en el repo y redacta la explicación con plantillas. Reutiliza los
servicios existentes en lugar de duplicarlos; :func:`build_inputs` es el
único adaptador que los consulta (cada fuente en su propio ``try/except``:
si una fuente falla, ese bloque queda en ``SIN_DATOS`` y el resto sigue).

Fuentes reutilizadas (todas leídas, ninguna reescrita):

* tesis y valoración: ``fair_value_service.resolve_fair_values`` (tesis
  publicada o motor publicable, con precedencia única) y
  ``thesis_invalidation_rules.syncable_thesis_rules`` (qué invalidaría la
  tesis, descrito con ``describe_rule``);
* mercado: ``cached_market_data.CachedMarketDataService.get_latest_price``;
* noticias y análisis de alertas: ``NewsEvent`` persistidos y
  ``alert_analysis_service.read_analysis`` (vía los análisis ya guardados);
* RAG con fuentes: ``rag.RAGIndex.search`` (colección legacy
  ``portfolio_research_documents``) — SOLO si ``CAVAAI_ENABLE_VECTOR_CHAT=1``
  (en chat está apagado por defecto; el adaptador respeta ese mismo
  interruptor y no lo puentea). Sin resultados no se cita nada. El RAG de
  conocimiento v2 (``knowledge_rag_v2``, encendido en producción desde A18
  con corte de rerank 2,0) NO se consulta en esta vía: es doctrina de la
  Biblioteca, no datos de la empresa, y su búsqueda medida (38-42 s de
  rerank a pool 32) no cabe en una recomendación determinista; se declara
  en ``disabled_sources`` en vez de omitirse en silencio (A22). El equipo
  de expertos SÍ se consume, pero solo su veredicto ya persistido
  (``workflow_runs`` completado, lectura de BD sin LLM ni disparador: la
  recomendación nunca gasta cuota); entra como evidencia explicada
  (porqué/riesgos/fuente con fecha), sin puntos, para no contar dos veces
  la valoración y las noticias que los expertos ya leyeron. Sin corrida
  guardada se declara. El consenso de analistas no está cableado en el
  adaptador: solo se acepta ya resuelto por quien llama.
* screener: ``screener_service.ScreenerService.run_saved`` a través de
  ``SavedScreenMatch`` persistidos (qué screens guardados casa el ticker);
* cartera: ``cached_portfolio_valuation`` (resumen de posiciones);
* DCA: ``dca_level_reader.read_dca_levels`` (último veredicto guardado,
  sin recalcular; ``DcaEngineLevelProvider`` es la vía en vivo);
* alertas de nivel: ``entry_level_alerts`` / ``ResearchAlert`` persistidas;
* insider: ``InsiderTransaction`` (Form 4, ``ca_insider_ingestion``);
* 13F: ``ManagerHolding`` guarda CUSIP + nombre del emisor y el repo
  prohíbe inferir tickers, así que el adaptador NO afirma posiciones 13F
  por ticker; el motor acepta el bloque institucional solo cuando quien
  llama lo aporta ya resuelto (p. ej. ``brain_13f_tools``).

Regla de puntuación (máx. 100, documentada en ``docs/recomendaciones-motor.md``)
-------------------------------------------------------------------------------
* valoración (upside frente al valor justo): 0–35 con curva continua y
  rendimientos decrecientes (ver ``_VALUATION_ANCHORS``): el máximo exige
  ~+100 %. Un potencial extremo (>+100 %, valor justo más del doble del
  precio) NO se publica: ni porcentaje exacto, ni puntos de valoración,
  ni «estudiar» (bloqueo ``extreme_upside``, confianza topada a 0,5).
  A esa distancia lo probable es error del modelo, no ganga, y publicar
  un +165 % con un aviso pequeño de «orientativo» lo presentaba como
  oportunidad. Antes todo upside >= 30 % saturaba en 35/35.
  PUERTA ÚNICA antes de puntuar (la misma que oculta el margen en la
  ficha, ``safetyMargin``): solo un valor justo ``publishable is True``,
  vigente (no ``stale``), plausible (banda 0,2x–5x) y en divisa
  comparable genera potencial y puntos. Sin clave ``publishable``, con
  ``None`` o con cualquier valor que no sea el booleano ``True`` no es
  publicable (fail-closed: una lectura cacheada/antigua sin el campo
  daba 35/35 y +166 % junto a «no publicable» en otra superficie).
  Sin puerta no hay margen, ni potencial, ni 35/35: la cifra orientativa
  se cita etiquetada y nada derivado de ella se publica.
* tesis publicada vigente: 0–10
* consenso de analistas: 0–10 (un objetivo por debajo del precio o una
  recomendación de venta/reducción no puntúan)
* screener (screens guardados que casa): 0–10
* catalizadores próximos: 0–10
* noticias / análisis de alertas: 0–5 (solo noticias negativas: 0)
* insider (compras netas de insiders): 0–5 (compras == ventas: 0)
* institucional 13F (cuando viene resuelto): 0–5
* nivel DCA: 0–5
* cartera (en cartera sin sobrepeso): 0–5

Confianza (0–1): fracción de los 10 bloques de datos presentes, con tope
0,6 si el valor justo está desactualizado (``stale``) y 0,5 si no es
publicable. La discrepancia entre modelos también topa: si la cifra
canónica cae fuera de su propio rango de escenarios (la misma
discrepancia que la ficha declara en ``model-coherence``), tope 0,5 y
veredicto máximo ``vigilar``; un rango muy ancho (>100 % de la cifra),
avisos del modelo o inputs estimados topan a 0,6. Antes la lectura
canónica traía ``scenario_range``/``warnings``/``estimated_inputs`` y el
motor los descartaba: NVDA podía salir «estudiar» con confianza alta
mientras la ficha declaraba los modelos incoherentes.

No es una probabilidad de acierto: es cobertura. Por eso la
respuesta separa además ``quality_score`` (calidad de la señal: valoración,
analistas, noticias, insider, institucional y DCA, normalizada a 0–100) de
``completeness_score`` (completitud: bloques de datos presentes, 0–100) y
``score_groups`` (señal frente a presencia/contexto dentro del total). Una
empresa puede tener datos completos y señal floja, o al revés, y se lee.

Catalizadores: solo cuentan los fechados hoy o en el futuro, deduplicados
por tipo/título normalizado y fecha y ordenados cronológicamente. Un
catalizador pasado o sin fecha no puntúa, no completa el bloque y se declara
en ``risks``: presentarlo como «próximo» era historia disfrazada. Noticias,
screens, alertas, citas y frases del porqué también se deduplican por texto
normalizado (sin acentos ni mayúsculas; la errata NASDAW se lee NASDAQ).

Cada cita lleva ``as_of`` y/o ``period`` cuando la fuente los declara; si no
los declara, el detalle lo dice en llano («sin fecha declarada») en vez de
dejar una cifra flotando sin tiempo. ``study_blockers`` lista, en el orden
del embudo de la vista, cada filtro que impide «estudiar» y
``study_blocker_reason`` da el primero en llano (con el motivo de no
publicable del servicio de valor justo cuando existe): cero «para estudiar»
con potenciales orientativos altos se explica, no se esconde. Sin valor justo no hay recomendación: el veredicto es
``sin_base`` y la puntuación es ``None``. El bloque «tesis publicada» solo
cuenta si la tesis está publicada (un borrador no es una tesis publicada).

Veredictos (acciones de investigación, nunca órdenes):

* ``estudiar``: puntuación >= 50, corroboración >= 15 puntos fuera del
  bloque de valoración, confianza >= 0,5 y upside >= 15 %, con un valor
  justo vigente, publicable, dentro de la banda de plausibilidad y sin
  discrepancia con su rango de escenarios. El umbral anterior (65)
  suponía los 10 bloques cableados, pero analistas (10) e institucional
  (5) no lo están en el adaptador y cartera (5) solo suma si se tiene:
  el techo real de una watchlist era 80 y un caso corroborado típico
  (valoración 26-30 + tesis 10 + noticias/catalizadores) quedaba en
  50-60, así que salían 0 para estudiar pese a potenciales altos. La
  corroboración impide que la valoración sola (máx. 35) más presencia
  suelta baste: hacen falta señales de otros bloques.
  Si el valor justo está desactualizado, no es publicable, cae fuera de
  banda o discrepa de su rango, el tope es ``vigilar`` y la
  recomendación lo avisa.
* ``vigilar``: puntuación >= 40.
* ``no_prioritaria``: resto.
* ``sin_base``: sin valor justo (``SIN_DATOS``).

El motor no persiste nada ni ejecuta órdenes: :func:`build_recommendation`
es una función pura sobre :class:`RecommendationInputs`.
"""

from __future__ import annotations

import logging
import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from app.services.valuation_level_provider import fair_value_plausible
from app.valuation.margin_convention import (
    MARGIN_OF_SAFETY_CONVENTION,
    UPSIDE_CONVENTION,
    margin_of_safety_from_upside,
)

logger = logging.getLogger(__name__)

DISCLAIMER_ES = "Not financial advice — Esto es investigación, no asesoramiento financiero."
DISCLAIMER_EN = "Not financial advice — This is research, not financial advice."

NOT_DATA_ES = "SIN_DATOS"
NOT_DATA_EN = "NO_DATA"

#: Bloques de datos que alimentan la confianza (10).
DATA_BLOCKS = (
    "fair_value",
    "price",
    "thesis",
    "analysts",
    "screener",
    "catalysts",
    "news",
    "insider_13f",
    "dca",
    "portfolio",
)

BLOCK_LABELS_ES = {
    "fair_value": "valor justo",
    "price": "precio de mercado",
    "thesis": "tesis publicada",
    "analysts": "consenso de analistas",
    "screener": "screener",
    "catalysts": "catalizadores",
    "news": "noticias y análisis de alertas",
    "insider_13f": "insider / 13F",
    "dca": "nivel DCA",
    "portfolio": "cartera",
}

#: Versión de pesos/reglas del motor. La foto diaria la congela: si cambian
#: los pesos, se sube la versión y la validación histórica no mezcla épocas.
ENGINE_VERSION = "rec-v3"

VERDICTS = ("estudiar", "vigilar", "no_prioritaria", "sin_base")

VERDICT_LABEL_ES = {
    "estudiar": "Estudiar en profundidad",
    "vigilar": "Vigilar",
    "no_prioritaria": "No prioritaria ahora",
    "sin_base": "Sin base para recomendar",
}

VERDICT_LABEL_EN = {
    "estudiar": "Study in depth",
    "vigilar": "Watch",
    "no_prioritaria": "Not a priority now",
    "sin_base": "No basis to recommend",
}


# ------------------------------------------------------------------ datos


@dataclass(frozen=True)
class SourceCitation:
    """Una cita concreta: nunca se construye sin dato real detrás."""

    kind: str  # tesis | valor_justo | precio | noticia | rag | screener | ...
    label: str
    detail: str = ""
    url: str | None = None
    # Fecha/periodo que la fuente declara (ISO o texto de periodo, p. ej.
    # «2026-Q3»): una cita sin tiempo no se puede contrastar. Ausente =
    # no declarado, nunca inventado; el detalle lo dice en llano.
    as_of: str | None = None
    period: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"kind": self.kind, "label": self.label}
        if self.detail:
            out["detail"] = self.detail
        if self.url:
            out["url"] = self.url
        if self.as_of:
            out["as_of"] = self.as_of
        if self.period:
            out["period"] = self.period
        return out


@dataclass
class RecommendationInputs:
    """Todo lo que el motor puede usar. Cada campo ausente es SIN_DATOS."""

    ticker: str
    language: str = "es"
    # Valoración (lectura de fair_value_service; None = SIN_DATOS).
    fair_value: dict[str, Any] | None = None
    price: float | None = None
    price_as_of: str | None = None
    price_source: str | None = None
    # Divisa declarada del precio (quote_currency, puede ser subunidad
    # GBp/ZAc/ILa). Sin ella no se presume: solo se compara si el valor
    # justo tampoco declara divisa (lecturas antiguas de test/motor).
    price_currency: str | None = None
    # Tesis publicada vigente.
    thesis_version: int | None = None
    thesis_status: str | None = None
    thesis_as_of: str | None = None
    invalidation_rules: list[dict[str, Any]] = field(default_factory=list)
    # Consenso de analistas (analyst_targets_service / analyst_consensus).
    analyst_target_mean: float | None = None
    analyst_recommendation: str | None = None
    analyst_count: int | None = None
    analyst_as_of: str | None = None
    # Periodo declarado de los conteos insider (p. ej. «últimos 90 días» o
    # «2026-Q4»); sin él la cita dice que no hay periodo declarado.
    insider_period: str | None = None
    # Fecha de referencia para «catalizador futuro» (ISO). None = hoy.
    # Inyectable para que el motor siga siendo puro y testeable sin reloj.
    reference_date: str | None = None
    # Screener: nombres de los screens guardados que casa el ticker.
    screener_matches: list[str] = field(default_factory=list)
    # Último match activo por nombre de screen (ISO): la cita del screener
    # llevaba nombre sin fecha y no se podía contrastar cuándo casó.
    screener_match_dates: dict[str, str] = field(default_factory=dict)
    # Catalizadores próximos (catalyst_calendar_service.build_catalysts,
    # alimentado solo con tablas guardadas: EarningsDate, DividendRecord y
    # CorporateAction; nunca con llamadas a proveedores).
    catalysts: list[dict[str, Any]] = field(default_factory=list)
    # Noticias / análisis de alertas (alert_analysis_service, NewsEvent).
    news: list[dict[str, Any]] = field(default_factory=list)
    # Insider Form 4 (ca_insider_ingestion) e institucional 13F resuelto.
    insider_buys: int | None = None
    insider_sells: int | None = None
    institutional_note: str | None = None
    institutional_buying: bool | None = None
    # DCA (dca_level_provider / dca_level_reader).
    dca_level: int | None = None
    dca_status: str | None = None
    dca_source: str | None = None
    # Fecha de la señal DCA (signal_date/evaluated_at) y periodo del motor:
    # la lectura los trae y la cita los perdía.
    dca_as_of: str | None = None
    dca_period: str | None = None
    # Cartera (PortfolioIntelligenceService / cached_portfolio_valuation).
    held: bool | None = None
    portfolio_weight_pct: float | None = None
    # RAG: solo citas reales devueltas por RAGIndex.search (o por el cerebro).
    rag_sources: list[SourceCitation] = field(default_factory=list)
    # Alertas de nivel de entrada (entry_level_alerts / ResearchAlert).
    entry_alerts: list[str] = field(default_factory=list)
    # Último disparo por etiqueta de alerta (ISO), para citar con fecha.
    entry_alert_dates: dict[str, str] = field(default_factory=dict)
    # Veredicto YA persistido del panel de expertos (A22): dict con label,
    # rationale, finished_at, answered, conflicts, judge_timed_out y
    # stances {experto: postura}. Solo lectura; nunca se dispara el panel
    # desde la recomendación. None = sin corrida guardada (se declara).
    expert_verdict: dict[str, Any] | None = None
    # Fuentes apagadas o no cableadas (revisión cerebro/RAG 2026-12-07):
    # se declaran, no se simulan. P. ej. "RAG de conocimiento (apagado:
    # KNOWLEDGE_RAG_ENABLED=false)".
    disabled_sources: list[str] = field(default_factory=list)

    @property
    def comparable_price(self) -> float | None:
        """Precio en la divisa/unidad del valor justo, o None si no comparable.

        Comparar cifras en divisas distintas daba signos incoherentes
        (MSFT −8,5 % con el valor justo por encima del precio en su
        divisa) y peniques contra libras daba errores x100. Solo se
        convierte la subunidad de la MISMA moneda (GBp→GBP); entre
        monedas distintas no hay potencial evaluable sin FX fechado.
        """
        if (
            self.fair_value is None
            or self.price is None
            or not math.isfinite(self.price)
            or self.price <= 0
        ):
            return None
        fair_currency = self.fair_value.get("currency")
        if not fair_currency and not self.price_currency:
            return float(self.price)
        if not fair_currency or not self.price_currency:
            return None
        from app.valuation.currency import normalize_currency

        price_major, price_divisor = normalize_currency(self.price_currency)
        fair_major, fair_divisor = normalize_currency(str(fair_currency))
        if not price_major or price_major != fair_major:
            return None
        return float(self.price) * fair_divisor / price_divisor

    @property
    def price_major(self) -> float | None:
        """Precio en la unidad principal de su divisa (GBp→GBP), o el crudo."""
        if self.price is None or not math.isfinite(self.price) or self.price <= 0:
            return None
        if not self.price_currency:
            return float(self.price)
        from app.valuation.currency import normalize_currency

        _major, divisor = normalize_currency(self.price_currency)
        return float(self.price) / divisor

    @property
    def currency_mismatch(self) -> bool:
        """Hay valor y precio, pero en divisas no comparables."""
        return bool(
            self.fair_value is not None
            and self.fair_value.get("value") is not None
            and self.price is not None
            and self.comparable_price is None
        )

    @property
    def fair_value_publishable(self) -> bool:
        """Regla única: solo ``publishable is True`` explícito es publicable.

        Ausente/None/otro tipo = no publicable (fail-closed), igual que la
        vista de ranking y que el margen de la ficha. Antes la ausencia de
        la clave se leía como publicable y una lectura antigua/cacheada
        puntuaba 35/35 con potencial derivado de una cifra orientativa.
        """
        return self.fair_value is not None and self.fair_value.get("publishable") is True

    @property
    def fair_value_decision_grade(self) -> bool:
        """Valor que puede generar potencial/puntos: publicable, vigente
        y no extremo (ver ``upside_pct``)."""
        raw = self.raw_upside_pct
        return (
            self.fair_value_publishable
            and not bool((self.fair_value or {}).get("stale"))
            and raw is not None
            and raw <= EXTREME_UPSIDE_MAX
        )

    @property
    def raw_upside_pct(self) -> float | None:
        """Potencial sin la puerta de extremo: solo para detectar el
        bloqueo. Nunca se serializa ni se pinta tal cual."""
        price = self.comparable_price
        if self.fair_value is None or price is None or price <= 0:
            return None
        if not self.fair_value_publishable or bool(self.fair_value.get("stale")):
            return None
        value = self.fair_value.get("value")
        if value is None or not fair_value_plausible(value, price):
            return None
        try:
            return (float(value) - price) / price
        except (TypeError, ValueError):
            return None

    @property
    def extreme_upside(self) -> bool:
        raw = self.raw_upside_pct
        return raw is not None and raw > EXTREME_UPSIDE_MAX

    @property
    def upside_pct(self) -> float | None:
        """Potencial (valor justo − precio) / precio, o None si no evaluable.

        No es el margen de seguridad (valor − precio) / valor del screener
        y la tesis: son dos lecturas con nombre propio y no se mezclan.
        Fuera de la banda de plausibilidad 0,2x-5x el potencial no se
        publica (PRM +2.606 % era un DCF a 27x el precio, no una señal):
        el dato falta, no se recorta al borde.
        """
        # Puerta única antes de derivar nada: no publicable (incluida la
        # clave ausente), desactualizado o extremo (>+100 %) = sin
        # potencial ni puntos de valoración, la misma puerta que oculta
        # el margen en la ficha. La cifra se declara en risks etiquetada;
        # el porcentaje derivado no se publica.
        raw = self.raw_upside_pct
        if raw is None or raw > EXTREME_UPSIDE_MAX:
            return None
        return raw

    @property
    def fair_value_plausible(self) -> bool | None:
        """Valor/precio en la banda 0,2x-5x del motor; None si no hay cifra comparable."""
        price = self.comparable_price
        if self.fair_value is None or price is None or price <= 0:
            return None
        value = self.fair_value.get("value")
        if value is None:
            return None
        return fair_value_plausible(value, price)


@dataclass
class Recommendation:
    ticker: str
    verdict: str
    score: int | None
    confidence: float
    upside_pct: float | None
    fair_value: dict[str, Any] | None
    price: float | None
    what: str
    why: list[str]
    risks: list[str]
    invalidators: list[str]
    sources: list[SourceCitation]
    missing_data: list[str]
    disabled_sources: list[str]
    disclaimer: str
    language: str = "es"
    # Desglose expuesto en to_dict() para la vista de ranking (UX-4/UX-5):
    # puntos por bloque, bloques de datos presentes y tope de confianza.
    score_components: dict[str, int] = field(default_factory=dict)
    confidence_blocks_present: list[str] = field(default_factory=list)
    confidence_cap: float | None = None
    confidence_cap_reason: str | None = None
    # Calidad de la señal y completitud de datos, separadas (0–100): el
    # total mezclaba «hay datos» con «la señal es buena».
    quality_score: int | None = None
    completeness_score: int = 0
    # Filtros que impiden «estudiar», en orden de embudo, y el primero en
    # llano. Vacío = llega a estudiar (o sin base, que ya se explica).
    study_blockers: list[str] = field(default_factory=list)
    study_blocker_reason: str | None = None
    # Contexto congelable por la foto diaria (no cambia la puntuación):
    # tesis/valoración/precio tal como estaban al emitir la señal.
    engine_version: str = ENGINE_VERSION
    thesis_version: int | None = None
    thesis_status: str | None = None
    thesis_as_of: str | None = None
    price_as_of: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ticker": self.ticker,
            "verdict": self.verdict,
            "verdict_label": (VERDICT_LABEL_ES if self.language == "es" else VERDICT_LABEL_EN)[self.verdict],
            "score": self.score,
            "score_max": 100,
            "confidence": self.confidence,
            "score_components": dict(self.score_components),
            "confidence_blocks_present": list(self.confidence_blocks_present),
            "confidence_blocks_total": len(DATA_BLOCKS),
            "confidence_cap": self.confidence_cap,
            "confidence_cap_reason": self.confidence_cap_reason,
            "quality_score": self.quality_score,
            "completeness_score": self.completeness_score,
            "score_groups": _score_groups(self.score_components),
            "study_blockers": list(self.study_blockers),
            "study_blocker_reason": self.study_blocker_reason,
            "engine_version": self.engine_version,
            "upside_pct": self.upside_pct,
            # Mismo V/P en la otra lectura canónica: el margen de
            # seguridad (V-P)/V que publica el screener, derivado del
            # potencial (V-P)/P de esta fila. Sin él, +196,8 % aquí y
            # +66,3 % en el screener parecían cifras contradictorias.
            # Convenciones declaradas, nunca inferidas del valor.
            "margin_of_safety": margin_of_safety_from_upside(self.upside_pct),
            "upside_convention": UPSIDE_CONVENTION,
            "margin_of_safety_convention": MARGIN_OF_SAFETY_CONVENTION,
            "fair_value": self.fair_value,
            "price": self.price,
            # Fechas que la vista ya sabe pintar (precio a fecha de sesión,
            # tesis a su fecha): se guardaban en el objeto pero to_dict no
            # las serializaba y la fila siempre decía «sin fecha declarada».
            # Ausente = null explícito, nunca una fecha inventada.
            "price_as_of": self.price_as_of or None,
            "thesis_as_of": self.thesis_as_of or None,
            "what": self.what,
            "why": self.why,
            "risks": self.risks,
            "invalidators": self.invalidators,
            "sources": [s.to_dict() for s in self.sources],
            "missing_data": self.missing_data,
            "disabled_sources": self.disabled_sources,
            "disclaimer": self.disclaimer,
            "language": self.language,
        }


# ------------------------------------------------------------- puntuación


#: Curva de valoración (upside -> puntos), interpolación lineal entre
#: anclas. Continua y con rendimientos decrecientes: nada de saltos de
#: 8 a 18 al cruzar el 5 % ni de saturar en 35/35 desde el 30 %. El
#: máximo (35) exige ~+100 % y por encima de ahí no hay puntos: el
#: potencial extremo no se publica (EXTREME_UPSIDE_MAX), así que las
#: anclas >1 solo quedan como espejo histórico de la curva.
_VALUATION_ANCHORS = (
    (-0.80, 0.0), (-0.30, 0.0), (-0.15, 2.0), (-0.05, 6.0), (0.0, 9.0),
    (0.05, 13.0), (0.15, 20.0), (0.30, 26.0), (0.50, 30.0), (0.75, 33.0),
    (1.00, 35.0), (1.66, 32.0), (2.50, 29.0), (4.00, 25.0),
)

#: Objetivo de analistas (upside del objetivo -> puntos 0-10), misma idea:
#: antes >= 15 % saturaba en 10/10.
_ANALYST_ANCHORS = ((0.0, 2.0), (0.05, 5.0), (0.15, 8.0), (0.30, 10.0))

#: Screener/catalizadores por nº de coincidencias: antes 2 ya saturaban
#: en 10/10; ahora el máximo exige 4.
_COUNT_POINTS = (0, 4, 7, 9, 10)


def _interp_points(value: float, anchors: tuple[tuple[float, float], ...]) -> int:
    if value <= anchors[0][0]:
        return int(anchors[0][1] + 0.5)
    for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
        if value <= x1:
            return int(y0 + (y1 - y0) * (value - x0) / (x1 - x0) + 0.5)
    return int(anchors[-1][1] + 0.5)


def _valuation_points(upside: float | None, plausible: bool | None = True) -> int:
    if upside is None or plausible is False:
        # Sin puerta de publicación/vigencia (upside None) o fuera de
        # banda 0,2x-5x no hay puntos de valoración.
        return 0
    return _interp_points(upside, _VALUATION_ANCHORS)


def _count_points(n: int) -> int:
    return _COUNT_POINTS[min(max(n, 0), len(_COUNT_POINTS) - 1)]


#: Umbrales de «estudiar» (rec-v3, ver cabecera): puntuación total y
#: corroboración mínima fuera de valoración. Espejo en
#: ``lib/research/recommendations.ts`` (STUDY_SCORE_MIN /
#: STUDY_CORROBORATION_MIN); si cambian aquí, cambian allí y en el embudo.
STUDY_SCORE_MIN = 50
STUDY_CORROBORATION_MIN = 15

#: Potencial máximo publicable: por encima de +100 % (valor justo más
#: del doble del precio) el porcentaje exacto no se publica, no puntúa
#: valoración y no sostiene «estudiar». Espejo en
#: ``lib/research/recommendations.ts`` (EXTREME_UPSIDE_MAX), que cierra
#: la misma puerta ante respuestas antiguas/cacheadas con el % dentro.
EXTREME_UPSIDE_MAX = 1.0

#: Rango de escenarios «muy ancho»: (alto-bajo) supera la propia cifra.
#: Mismo umbral que ``WIDE_RANGE_PCT`` de ``lib/research/model-coherence.ts``.
WIDE_RANGE_RATIO = 1.0


def _model_coherence(fair: dict[str, Any] | None) -> dict[str, Any]:
    """Discrepancia entre la cifra canónica y su rango de escenarios.

    La lectura de ``fair_value_service`` ya trae ``scenario_range``,
    ``warnings`` y ``estimated_inputs``; el motor los descartaba y la
    recomendación no bajaba confianza aunque la ficha declarara los
    modelos incoherentes. Aquí se valida el rango (extremos finitos,
    positivos y ordenados) y se declara, no se promedia ni se corrige
    la cifra: manda la canónica, con la discrepancia a la vista.
    """
    out: dict[str, Any] = {
        "scenario_range": None,
        "discrepancy": False,
        "wide_range": False,
        "warnings": [],
        "estimated_inputs": [],
    }
    if not isinstance(fair, dict):
        return out
    for key in ("warnings", "estimated_inputs"):
        raw = fair.get(key)
        if isinstance(raw, (list, tuple)):
            out[key] = [str(item) for item in raw if str(item).strip()]
    value = fair.get("value")
    rng = fair.get("scenario_range")
    if not isinstance(rng, dict):
        return out
    try:
        low, high, number = float(rng.get("low")), float(rng.get("high")), float(value)
    except (TypeError, ValueError):
        return out
    if not (math.isfinite(low) and math.isfinite(high) and math.isfinite(number)):
        return out
    if low <= 0 or high <= low or number <= 0:
        return out
    out["scenario_range"] = {"low": low, "high": high}
    out["discrepancy"] = number < low or number > high
    out["wide_range"] = (high - low) / number > WIDE_RANGE_RATIO
    return out


# ------------------------------------------- normalización, dedup y fechas

#: Máximos por bloque: suman 100 y el desglose suma la puntuación.
SCORE_COMPONENT_MAX = {
    "valoracion": 35, "tesis": 10, "analistas": 10, "screener": 10,
    "catalizadores": 10, "noticias": 5, "insider": 5, "institucional": 5,
    "dca": 5, "cartera": 5,
}
#: Bloques de señal (calidad): dicen si la oportunidad parece buena.
QUALITY_COMPONENTS = ("valoracion", "analistas", "noticias", "insider", "institucional", "dca")
#: Bloques de presencia/contexto: dicen que hay tesis/screens/catalizadores
#: o que ya está en cartera, no que la señal sea buena por sí sola.
CONTEXT_COMPONENTS = ("tesis", "screener", "catalizadores", "cartera")


def _score_groups(components: dict[str, int]) -> dict[str, dict[str, int]]:
    """Señal frente a contexto dentro del total, con sus máximos."""
    def group(names: tuple[str, ...]) -> dict[str, int]:
        points = sum(max(0, min(SCORE_COMPONENT_MAX[n], int(components.get(n) or 0))) for n in names)
        maximum = sum(SCORE_COMPONENT_MAX[n] for n in names)
        return {"points": points, "max": maximum,
                "score": round(100 * points / maximum) if maximum else 0}
    return {"calidad": group(QUALITY_COMPONENTS), "contexto": group(CONTEXT_COMPONENTS)}


def _fix_known_typos(text: str) -> str:
    """Erratas de datos conocidas que no deben llegar a la vista."""
    return re.sub(r"\bNASDAW\b", "NASDAQ", text, flags=re.IGNORECASE)


def _norm_text(value: object) -> str:
    """Clave de dedup: sin acentos, mayúsculas ni puntuación repetida."""
    text = _fix_known_typos(str(value or ""))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _dedupe_texts(texts: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for text in texts:
        key = _norm_text(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(_fix_known_typos(text))
    return out


def _dedupe_citations(cites: list[SourceCitation]) -> list[SourceCitation]:
    seen: set[tuple[str, str, str, str]] = set()
    out: list[SourceCitation] = []
    for cite in cites:
        key = (cite.kind, _norm_text(cite.label), _norm_text(cite.detail),
               _norm_text(cite.url or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(cite)
    return out


def _parse_day(value: object) -> date | None:
    """Día ISO real (fecha u hora) o None: texto libre no es una fecha."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _reference_day(inp: RecommendationInputs) -> date:
    return _parse_day(inp.reference_date) or date.today()


#: Claves/títulos de catalizador en inglés que la vista en castellano no
#: debe enseñar tal cual (datos ASTS con claves inglesas). Solo se traduce
#: lo conocido; un título libre pasa como viene.
_CATALYST_LABEL_ES = {
    "earnings": "Resultados", "earnings_date": "Resultados",
    "next_earnings": "Próximos resultados", "dividend": "Dividendo",
    "ex_dividend": "Fecha ex-dividendo", "filing_deadline": "Plazo de informe",
    "corporate_action": "Acción corporativa", "split": "Split",
    "reverse_split": "Contrasplit", "conference": "Conferencia",
    "investor_day": "Día del inversor", "product_launch": "Lanzamiento de producto",
    "clinical_trial": "Ensayo clínico", "fda_decision": "Decisión de la FDA",
    "contract": "Contrato", "launch": "Lanzamiento",
}
_CATALYST_TITLE_ES = {
    "earnings": "Resultados", "quarterly earnings": "Resultados trimestrales",
    "earnings release": "Resultados", "dividend payment": "Pago de dividendo",
    "ex dividend date": "Fecha ex-dividendo",
}


def _catalyst_label(cat: dict[str, Any], *, english: bool) -> str:
    raw = str(cat.get("title") or cat.get("name") or cat.get("type") or "catalizador").strip()
    raw = _fix_known_typos(raw)
    if english:
        return raw
    key = _norm_text(raw).replace(" ", "_")
    if key in _CATALYST_LABEL_ES:
        return _CATALYST_LABEL_ES[key]
    return _CATALYST_TITLE_ES.get(_norm_text(raw), raw)


def _upcoming_catalysts(inp: RecommendationInputs) -> tuple[list[dict[str, Any]], int]:
    """Catalizadores futuros fechados, deduplicados y en orden cronológico.

    Devuelve también cuántos se descartaron por pasados o sin fecha: se
    declaran, no desaparecen en silencio ni puntúan como «próximos».
    """
    today = _reference_day(inp)
    seen: set[tuple[str, str]] = set()
    kept: list[tuple[date, int, dict[str, Any]]] = []
    dropped = 0
    for index, cat in enumerate(inp.catalysts):
        if not isinstance(cat, dict):
            dropped += 1
            continue
        day = _parse_day(cat.get("date") or cat.get("event_date") or cat.get("as_of"))
        if day is None or day < today:
            dropped += 1
            continue
        key = (_norm_text(cat.get("type") or cat.get("title") or cat.get("name")),
               day.isoformat())
        # Mismo tipo y fecha con otro id/título es el mismo evento.
        title_key = (_norm_text(cat.get("title") or cat.get("name") or cat.get("type")),
                     day.isoformat())
        if key in seen or title_key in seen:
            continue
        seen.add(key)
        seen.add(title_key)
        kept.append((day, index, cat))
    kept.sort(key=lambda item: (item[0], item[1]))
    return [cat for _day, _i, cat in kept], dropped


def _unique_news(inp: RecommendationInputs) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[dict[str, Any]] = []
    for item in inp.news:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or item.get("summary") or "").strip()
        if not title:
            continue
        key = (_norm_text(title), _norm_text(item.get("url") or item.get("date") or ""),
               _norm_text(item.get("impact_direction") or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _unique_names(names: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        text = _fix_known_typos(str(name).strip())
        key = _norm_text(text)
        if text and key not in seen:
            seen.add(key)
            out.append(text)
    return out


#: Recomendaciones de analistas que no son una señal positiva (es/en).
NEGATIVE_ANALYST_TERMS = (
    "vender",
    "venta",
    "reducir",
    "infraponderar",
    "sell",
    "reduce",
    "underperform",
    "underweight",
)
POSITIVE_IMPACTS = ("positive", "positiva", "positivo")
NEGATIVE_IMPACTS = ("negative", "negativa", "negativo")


def _is_negative_recommendation(text: str | None) -> bool:
    low = str(text or "").lower()
    return any(term in low for term in NEGATIVE_ANALYST_TERMS)


def _score_components(inp: RecommendationInputs) -> dict[str, int]:
    """Puntos por bloque. Un bloque ausente suma 0 y queda en SIN_DATOS."""
    comps: dict[str, int] = {}
    comps["valoracion"] = _valuation_points(inp.upside_pct, inp.fair_value_plausible)
    comps["tesis"] = (
        10
        if isinstance(inp.thesis_version, int)
        and inp.thesis_version > 0
        and inp.thesis_status == "published"
        else 0
    )
    if (
        inp.analyst_target_mean is not None
        and math.isfinite(inp.analyst_target_mean)
        and inp.analyst_target_mean > 0
        and inp.price_major is not None
    ):
        # Objetivo en unidad principal; precio en peniques daría −99 %.
        analyst_upside = (inp.analyst_target_mean - inp.price_major) / inp.price_major
        if analyst_upside < 0:  # objetivo por debajo del precio: no es una señal positiva
            comps["analistas"] = 0
        else:
            comps["analistas"] = _interp_points(analyst_upside, _ANALYST_ANCHORS)
    elif inp.analyst_recommendation:
        comps["analistas"] = 0 if _is_negative_recommendation(inp.analyst_recommendation) else 5
    else:
        comps["analistas"] = 0
    # Duplicados no puntúan: el mismo screen/catalizador repetido cuatro
    # veces no es cuatro coincidencias.
    comps["screener"] = _count_points(len(_unique_names(inp.screener_matches)))
    # Solo catalizadores futuros fechados y únicos: uno pasado (ASTS
    # jul/abr leído en diciembre) no es señal de nada próximo.
    comps["catalizadores"] = _count_points(len(_upcoming_catalysts(inp)[0]))
    directions = [str(n.get("impact_direction", "")).lower() for n in _unique_news(inp)]
    if any(d in POSITIVE_IMPACTS for d in directions):
        comps["noticias"] = 5
    elif any(d not in NEGATIVE_IMPACTS for d in directions):
        comps["noticias"] = 2  # noticias sin signo negativo (neutras o sin dirección)
    else:
        comps["noticias"] = 0  # sin noticias, o todas negativas: no suman
    # Ausentes cuentan como 0; compras == ventas es neutro y no puntúa.
    buys = inp.insider_buys if isinstance(inp.insider_buys, int) and inp.insider_buys > 0 else 0
    sells = inp.insider_sells if isinstance(inp.insider_sells, int) and inp.insider_sells > 0 else 0
    comps["insider"] = 5 if buys > sells else 0
    comps["institucional"] = 5 if inp.institutional_buying is True else 0
    if inp.dca_level is None:
        comps["dca"] = 0
    elif inp.dca_level >= 3:
        comps["dca"] = 5
    elif inp.dca_level == 2:
        comps["dca"] = 3
    elif inp.dca_level == 1:
        comps["dca"] = 1
    else:  # nivel de recorte (< 1): no suma
        comps["dca"] = 0
    if inp.held is True:
        weight = inp.portfolio_weight_pct
        comps["cartera"] = (
            5 if weight is None or (math.isfinite(weight) and 0 <= weight <= 10) else 2
        )
    else:
        comps["cartera"] = 0
    return comps


def _present_blocks(inp: RecommendationInputs) -> set[str]:
    present: set[str] = set()
    fair_raw = inp.fair_value.get("value") if inp.fair_value is not None else None
    try:
        fair_number = float(fair_raw) if fair_raw is not None else None
    except (TypeError, ValueError):
        fair_number = None
    if fair_number is not None and math.isfinite(fair_number) and fair_number > 0:
        present.add("fair_value")
    if inp.price is not None and math.isfinite(inp.price) and inp.price > 0:
        present.add("price")
    if (
        isinstance(inp.thesis_version, int)
        and inp.thesis_version > 0
        and inp.thesis_status == "published"
    ):
        present.add("thesis")
    if (
        inp.analyst_target_mean is not None
        and math.isfinite(inp.analyst_target_mean)
        and inp.analyst_target_mean > 0
    ) or inp.analyst_recommendation:
        present.add("analysts")
    if _unique_names(inp.screener_matches):
        present.add("screener")
    if _upcoming_catalysts(inp)[0]:
        present.add("catalysts")
    if _unique_news(inp):
        present.add("news")
    if (
        inp.insider_buys is not None
        or inp.insider_sells is not None
        or inp.institutional_buying is not None
    ):
        present.add("insider_13f")
    if inp.dca_level is not None:
        present.add("dca")
    if inp.held is not None:
        present.add("portfolio")
    return present


def _missing_data(inp: RecommendationInputs, *, english: bool) -> list[str]:
    tag = NOT_DATA_EN if english else NOT_DATA_ES
    return [f"{tag}: {BLOCK_LABELS_ES[b]}" for b in DATA_BLOCKS if b not in _present_blocks(inp)]


def _thesis_label(inp: RecommendationInputs, *, english: bool) -> str:
    """«Tesis (estado) vN»: un borrador u otro estado no se cita como publicada."""
    when = ""
    if inp.thesis_as_of:
        when = f", updated {inp.thesis_as_of}" if english else f", actualizada {inp.thesis_as_of}"
    if inp.thesis_status == "published":
        head = "Published thesis" if english else "Tesis publicada"
    else:
        status = inp.thesis_status or (NOT_DATA_EN if english else NOT_DATA_ES)
        if not english:
            status = {"draft": "borrador", "archived": "archivada"}.get(status, status)
        head = f"Thesis (status: {status})" if english else f"Tesis (estado: {status})"
    return f"{head} v{inp.thesis_version}{when}"


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "SIN_DATOS"
    return f"{value * 100:.1f}%"


# -------------------------------------------------------------- motor puro


def build_recommendation(inp: RecommendationInputs) -> Recommendation:
    """Construye la recomendación explicada. Función pura, sin I/O ni LLM.

    Sin valor justo no hay recomendación: veredicto ``sin_base``,
    puntuación ``None`` y el motivo en ``missing_data`` / ``why``.
    """
    english = inp.language == "en"
    disclaimer = DISCLAIMER_EN if english else DISCLAIMER_ES
    ticker = inp.ticker.strip().upper()
    sources: list[SourceCitation] = []
    why: list[str] = []
    risks: list[str] = []
    invalidators: list[str] = []

    fair = inp.fair_value
    coherence = _model_coherence(fair)
    fair_value = None
    if fair is not None and fair.get("value") is not None:
        fair_value = {
            "value": fair.get("value"),
            "currency": fair.get("currency"),
            "source": fair.get("source"),
            "rule": fair.get("rule"),
            "stale": bool(fair.get("stale")),
            "publishable": inp.fair_value_publishable,
            "as_of": fair.get("as_of"),
            "thesis_version": fair.get("thesis_version"),
            "reason": fair.get("reason"),
            "plausible": inp.fair_value_plausible,
            # El rango viaja con la cifra: sin él la vista no podía saber
            # que los modelos discrepan (la ficha sí lo declara).
            "scenario_range": coherence["scenario_range"],
            "model_discrepancy": coherence["discrepancy"],
        }
        fv_when = str(fair_value.get("as_of") or "")[:10]
        fv_label = (
            f"Valor justo {fair_value['value']} {fair_value.get('currency') or ''} "
            f"(fuente: {fair_value.get('source') or 'SIN_DATOS'}, regla: {fair_value.get('rule') or 'SIN_DATOS'}, "
            f"{'a ' + fv_when if fv_when else 'sin fecha declarada'})"
            if not english
            else f"Fair value {fair_value['value']} {fair_value.get('currency') or ''} "
            f"(source: {fair_value.get('source') or 'NO_DATA'}, rule: {fair_value.get('rule') or 'NO_DATA'}, "
            f"{'as of ' + fv_when if fv_when else 'no declared date'})"
        )
        sources.append(SourceCitation(kind="valor_justo", label="fair_value_service.resolve_fair_values", detail=fv_label, as_of=fv_when or None))
        why.append(fv_label)
        if fair_value["stale"]:
            risks.append(
                "El valor justo procede de una tesis desactualizada: la cifra puede no reflejar los datos actuales."
                if not english
                else "The fair value comes from a stale thesis: it may not reflect current data."
            )
        if fair_value["plausible"] is False:
            comparable = inp.comparable_price
            ratio = float(fair_value["value"]) / comparable if comparable else 0.0
            risks.append(
                f"El valor justo es {ratio:.2f}x el precio, fuera de la banda de plausibilidad "
                "0,2x-5x del motor: el potencial no es evaluable, no se publica ningún "
                "porcentaje, no puntúa ni permite el veredicto «estudiar»."
                if not english
                else f"The fair value is {ratio:.2f}x the price, outside the engine's 0.2x-5x "
                "plausibility band: upside is not evaluable, no percentage is published, "
                "it scores no points and cannot support a 'study' verdict."
            )
        if inp.currency_mismatch:
            risks.append(
                "El valor justo y el precio están en divisas no comparables "
                f"({fair_value.get('currency') or 'sin divisa declarada'} frente a "
                f"{inp.price_currency or 'sin divisa declarada'}): el potencial no es "
                "evaluable sin un tipo de cambio fechado y no se publica ningún porcentaje."
                if not english
                else "Fair value and price are in non-comparable currencies "
                f"({fair_value.get('currency') or 'no declared currency'} vs "
                f"{inp.price_currency or 'no declared currency'}): upside is not "
                "evaluable without a dated FX rate and no percentage is published."
            )
        if not inp.fair_value_publishable:
            reason = _fix_known_typos(str(fair_value.get("reason") or "").strip())
            risks.append(
                "El valor justo no es publicable (orientativo): no debe leerse como precio objetivo."
                + (f" Motivo: {reason}" if reason else " Sin motivo declarado por el servicio de valoración.")
                if not english
                else "The fair value is not publishable (indicative): do not read it as a price target."
                + (f" Reason: {reason}" if reason else " No reason declared by the valuation service.")
            )
        if inp.extreme_upside:
            risks.append(
                "El valor justo supera el doble del precio (potencial extremo, "
                "más del +100 %): a esa distancia lo probable es error del modelo, "
                "así que el porcentaje exacto no se publica, no puntúa valoración "
                "ni permite el veredicto «estudiar» hasta contrastar los supuestos."
                if not english
                else "The fair value is more than twice the price (extreme upside, "
                "over +100%): at that distance a model error is more likely, so the "
                "exact percentage is not published, scores no valuation points and "
                "cannot support a 'study' verdict until the assumptions are checked."
            )
        if coherence["discrepancy"]:
            rng = coherence["scenario_range"]
            risks.append(
                f"Discrepancia entre modelos: la cifra canónica ({fair_value['value']}) cae fuera de su "
                f"propio rango de escenarios ({rng['low']}–{rng['high']}); manda la cifra canónica, el "
                "rango queda como referencia y el veredicto se limita a vigilar."
                if not english
                else f"Model discrepancy: the canonical figure ({fair_value['value']}) falls outside its "
                f"own scenario range ({rng['low']}–{rng['high']}); the canonical figure rules, the range "
                "stays as reference and the verdict is capped at watch."
            )
        elif coherence["wide_range"]:
            rng = coherence["scenario_range"]
            risks.append(
                f"Rango de escenarios muy ancho ({rng['low']}–{rng['high']}): la incertidumbre del "
                "modelo es alta y la confianza se topa."
                if not english
                else f"Very wide scenario range ({rng['low']}–{rng['high']}): model uncertainty is "
                "high and confidence is capped."
            )
        if coherence["warnings"]:
            risks.append(
                "El modelo de valoración declara avisos: la confianza se topa hasta resolverlos."
                if not english
                else "The valuation model declares warnings: confidence is capped until they are resolved."
            )
        if coherence["estimated_inputs"]:
            risks.append(
                "Parte de los inputs de valoración son estimados, no observados: la confianza se topa."
                if not english
                else "Some valuation inputs are estimated, not observed: confidence is capped."
            )

    if inp.price is not None:
        currency_suffix = f" {inp.price_currency}" if inp.price_currency else ""
        price_label = (
            f"Precio {inp.price}{currency_suffix} (fuente: {inp.price_source or 'SIN_DATOS'}"
            f"{', a ' + str(inp.price_as_of) if inp.price_as_of else ', sin fecha de sesión declarada'})"
            if not english
            else f"Price {inp.price}{currency_suffix} (source: {inp.price_source or 'NO_DATA'}"
            f"{', as of ' + str(inp.price_as_of) if inp.price_as_of else ', no declared session date'})"
        )
        sources.append(SourceCitation(kind="precio", label="cached_market_data.get_latest_price", detail=price_label, as_of=str(inp.price_as_of)[:10] if inp.price_as_of else None))
        why.append(price_label)

    upside = inp.upside_pct
    if upside is not None:
        # Potencial (V-P)/P, no margen de seguridad (V-P)/V: nombre propio.
        upside_label = (
            f"Potencial frente al valor justo: {_fmt_pct(upside)}"
            if not english
            else f"Upside vs fair value: {_fmt_pct(upside)}"
        )
        why.append(upside_label)
        if upside < 0:
            risks.append(
                "El precio está por encima del valor justo: comprar ahora pagaría más de lo que el modelo estima."
                if not english
                else "The price is above fair value: buying now would pay more than the model estimates."
            )

    if inp.thesis_version is not None:
        thesis_label = _thesis_label(inp, english=english)
        sources.append(SourceCitation(kind="tesis", label="ThesisVersion", detail=thesis_label, as_of=str(inp.thesis_as_of)[:10] if inp.thesis_as_of else None))
        why.append(thesis_label)

    if inp.analyst_target_mean is not None or inp.analyst_recommendation:
        detail = (
            f"Objetivo medio de analistas: {inp.analyst_target_mean}"
            + (f" ({inp.analyst_count} analistas)" if inp.analyst_count else "")
            + (f", recomendación: {inp.analyst_recommendation}" if inp.analyst_recommendation else "")
            + (f", a {str(inp.analyst_as_of)[:10]}" if inp.analyst_as_of else ", sin fecha declarada")
            if not english
            else f"Analyst mean target: {inp.analyst_target_mean}"
            + (f" ({inp.analyst_count} analysts)" if inp.analyst_count else "")
            + (f", recommendation: {inp.analyst_recommendation}" if inp.analyst_recommendation else "")
            + (f", as of {str(inp.analyst_as_of)[:10]}" if inp.analyst_as_of else ", no declared date")
        )
        sources.append(SourceCitation(kind="analistas", label="analyst_targets_service", detail=detail, as_of=str(inp.analyst_as_of)[:10] if inp.analyst_as_of else None))
        why.append(detail)

    for name in _unique_names(inp.screener_matches):
        matched_day = _parse_day({ _norm_text(k): v for k, v in inp.screener_match_dates.items() }.get(_norm_text(name)))
        matched_when = matched_day.isoformat() if matched_day else None
        sources.append(SourceCitation(
            kind="screener", label="SavedScreenMatch",
            detail=(f"El ticker casa el screen guardado «{name}»"
                    + (f" (último match: {matched_when})." if matched_when else " (sin fecha de match declarada)."))
            if not english else
            (f"The ticker matches the saved screen “{name}”"
             + (f" (last match: {matched_when})." if matched_when else " (no declared match date).")),
            as_of=matched_when,
        ))
        why.append(f"Casa el screen guardado «{name}»." if not english else f"Matches the saved screen “{name}”.")
    upcoming, dropped_catalysts = _upcoming_catalysts(inp)
    for cat in upcoming:
        label = _catalyst_label(cat, english=english)
        day = _parse_day(cat.get("date") or cat.get("event_date") or cat.get("as_of"))
        when = day.isoformat() if day else ""
        detail = f"{label} ({when})" if when else label
        sources.append(SourceCitation(kind="catalizador", label="catalyst_calendar_service.build_catalysts", detail=detail, as_of=when or None))
        why.append(f"Catalizador próximo: {detail}." if not english else f"Upcoming catalyst: {detail}.")
    if dropped_catalysts:
        risks.append(
            f"{dropped_catalysts} catalizador(es) pasado(s) o sin fecha no cuentan como próximos: "
            "no puntúan ni completan el bloque de catalizadores."
            if not english
            else f"{dropped_catalysts} past or undated catalyst(s) do not count as upcoming: "
            "they score no points and do not complete the catalysts block."
        )
    for item in _unique_news(inp):
        title = str(item.get("title") or item.get("summary") or "")
        if not title:
            continue
        news_day = _parse_day(item.get("date") or item.get("published_at") or item.get("as_of"))
        news_when = news_day.isoformat() if news_day else None
        sources.append(
            SourceCitation(
                kind="noticia",
                label=str(item.get("source") or "NewsEvent"),
                detail=f"{title} ({news_when})" if news_when else f"{title} (sin fecha declarada)" if not english else f"{title} (no declared date)",
                url=str(item["url"]) if item.get("url") else None,
                as_of=news_when,
                period=str(item["period"]) if item.get("period") else None,
            )
        )
        why.append(
            f"Noticia ({news_when}): {title}." if news_when and not english
            else f"News ({news_when}): {title}." if news_when
            else f"Noticia (sin fecha declarada): {title}." if not english
            else f"News (no declared date): {title}."
        )
    negative_news = [n for n in _unique_news(inp) if str(n.get("impact_direction", "")).lower() in NEGATIVE_IMPACTS]
    if negative_news:
        risks.append(
            f"Hay {len(negative_news)} noticia(s) de impacto negativo en los datos consultados."
            if not english
            else f"There are {len(negative_news)} negative-impact news item(s) in the consulted data."
        )
    if _is_negative_recommendation(inp.analyst_recommendation):
        risks.append(
            "La recomendación de los analistas es de venta o reducción."
            if not english
            else "The analyst recommendation is to sell or reduce."
        )
    for entry in _unique_names(inp.entry_alerts):
        alert_day = _parse_day({ _norm_text(k): v for k, v in inp.entry_alert_dates.items() }.get(_norm_text(entry)))
        sources.append(SourceCitation(
            kind="alerta", label="entry_level_alerts / ResearchAlert", detail=entry,
            as_of=alert_day.isoformat() if alert_day else None,
        ))
        why.append(f"Alerta: {entry}." if not english else f"Alert: {entry}.")

    if inp.insider_buys is not None or inp.insider_sells is not None:
        detail = (
            f"Insiders (Form 4): {inp.insider_buys or 0} compras, {inp.insider_sells or 0} ventas"
            f" ({inp.insider_period or 'sin periodo declarado'})."
            if not english
            else f"Insiders (Form 4): {inp.insider_buys or 0} buys, {inp.insider_sells or 0} sells"
            f" ({inp.insider_period or 'no declared period'})."
        )
        sources.append(SourceCitation(kind="insider", label="InsiderTransaction", detail=detail, period=inp.insider_period))
        why.append(detail)
        if (inp.insider_sells or 0) > (inp.insider_buys or 0):
            risks.append(
                f"Las ventas de insiders superan a las compras ({inp.insider_period or 'sin periodo declarado'})."
                if not english
                else f"Insider sells outweigh buys ({inp.insider_period or 'no declared period'})."
            )
    if inp.institutional_note:
        sources.append(SourceCitation(kind="institucional_13f", label="brain_13f_tools / ManagerHolding", detail=inp.institutional_note))
        why.append(inp.institutional_note)

    if inp.dca_level is not None:
        if english:
            detail = f"DCA level {inp.dca_level}"
            if inp.dca_status:
                detail += f" ({inp.dca_status})"
            if inp.dca_source:
                detail += f", source: {inp.dca_source}"
        else:
            detail = f"Nivel DCA {inp.dca_level}"
            if inp.dca_status:
                detail += f" ({inp.dca_status})"
            if inp.dca_source:
                detail += f", fuente: {inp.dca_source}"
        dca_day = _parse_day(inp.dca_as_of)
        sources.append(SourceCitation(
            kind="dca", label="dca_level_reader.read_dca_levels", detail=detail,
            as_of=dca_day.isoformat() if dca_day else None,
            period=inp.dca_period or None,
        ))
        why.append(detail)
        if inp.dca_level < 1:
            risks.append(
                "El motor DCA está en zona de recorte para este ticker."
                if not english
                else "The DCA engine is in trim zone for this ticker."
            )

    if inp.held is True:
        detail = (
            f"En cartera"
            + (
                f" con un peso del {inp.portfolio_weight_pct:.1f}% sobre la renta variable, sin caja"
                if inp.portfolio_weight_pct is not None
                else ""
            )
            if not english
            else f"In portfolio"
            + (
                f" with a {inp.portfolio_weight_pct:.1f}% weight of equities, excluding cash"
                if inp.portfolio_weight_pct is not None
                else ""
            )
        )
        sources.append(SourceCitation(kind="cartera", label="cached_portfolio_valuation", detail=detail))
        why.append(detail + ".")
        if inp.portfolio_weight_pct is not None and inp.portfolio_weight_pct > 10:
            risks.append(
                "El peso en cartera ya supera el 10%: añadir más concentraría el riesgo."
                if not english
                else "The portfolio weight already exceeds 10%: adding more would concentrate risk."
            )
    elif inp.held is False:
        why.append("No está en cartera." if not english else "Not in the portfolio.")

    # Solo se citan las fuentes RAG que existen de verdad.
    for cite in inp.rag_sources:
        sources.append(cite)
        if cite.detail:
            why.append(f"Fuente documental: {cite.detail}." if not english else f"Document source: {cite.detail}.")

    # Veredicto persistido del panel de expertos (A22): evidencia explicada,
    # sin puntos (los expertos ya leyeron valoración/noticias: puntuarlo
    # contaría dos veces lo mismo). Fecha siempre visible: un veredicto
    # viejo no se presenta como de hoy.
    if inp.expert_verdict:
        ev = inp.expert_verdict
        when = str(ev.get("finished_at") or "")[:10]
        label = str(ev.get("label") or "").strip()
        answered = [str(a) for a in ev.get("answered") or [] if str(a).strip()]
        if label:
            detail = (
                f"Veredicto del equipo de expertos: {label}"
                + (f" ({when})" if when else "")
                + (f"; respondieron {', '.join(answered)}" if answered else "")
                + "."
            ) if not english else (
                f"Expert team verdict: {label}"
                + (f" ({when})" if when else "")
                + (f"; answered: {', '.join(answered)}" if answered else "")
                + "."
            )
            why.append(detail)
            rationale = str(ev.get("rationale") or "").strip()
            if rationale:
                why.append(rationale if rationale.endswith(".") else rationale + ".")
            sources.append(
                SourceCitation(
                    kind="expertos",
                    label="expert_team (veredicto persistido)" if not english else "expert_team (stored verdict)",
                    detail=detail,
                    as_of=when or None,
                )
            )
        elif ev.get("judge_timed_out"):
            risks.append(
                "El equipo de expertos corrió pero el juez no llegó a tiempo: no hay veredicto, solo posturas por experto en la tesis."
                if not english
                else "The expert team ran but the judge timed out: no verdict, only per-expert stances in the thesis."
            )
        stances = ev.get("stances") if isinstance(ev.get("stances"), dict) else {}
        negative = [str(k) for k, v in stances.items() if str(v).lower() in ("negative", "bearish")]
        if negative:
            risks.append(
                f"Expertos en contra en la última corrida guardada: {', '.join(negative)}."
                if not english
                else f"Experts against in the latest stored run: {', '.join(negative)}."
            )
        for conflict in ev.get("conflicts") or []:
            if str(conflict).strip():
                risks.append(
                    f"Choque entre expertos: {conflict}."
                    if not english
                    else f"Expert disagreement: {conflict}."
                )

    # Qué invalidaría la tesis: reglas de la tesis, descritas por el servicio.
    try:
        from app.services.thesis_invalidation_rules import describe_rule

        for rule in inp.invalidation_rules:
            if isinstance(rule, dict):
                invalidators.append(describe_rule(rule))
    except Exception:  # noqa: BLE001 - sin el servicio, reglas en crudo
        for rule in inp.invalidation_rules:
            if isinstance(rule, dict):
                invalidators.append(str(rule.get("description") or rule))
    if not invalidators:
        invalidators.append(
            "Sin reglas de invalidación registradas para esta tesis: no hay un criterio explícito de qué la invalidaría."
            if not english
            else "No invalidation rules registered for this thesis: there is no explicit criterion for what would invalidate it."
        )
        if fair_value is not None:
            invalidators.append(
                "Que el precio supere el valor justo de forma sostenida."
                if not english
                else "The price sustainably exceeding fair value."
            )
    if not risks:
        risks.append(
            "Sin riesgos específicos registrados en los datos consultados: la ausencia de riesgo visible no es ausencia de riesgo."
            if not english
            else "No specific risks recorded in the consulted data: no visible risk is not the absence of risk."
        )

    missing = _missing_data(inp, english=english)
    present = _present_blocks(inp)
    confidence = len(present) / len(DATA_BLOCKS)
    # Tope de confianza visible en la UI: un valor justo desactualizado o no
    # publicable limita la confianza (0,6 / 0,5) y el veredicto. Se expone en
    # to_dict() para que la vista lo explique como cobertura de datos, no
    # como probabilidad de acierto.
    confidence_cap: float | None = None
    confidence_cap_reason: str | None = None

    def _apply_cap(cap: float, reason: str) -> None:
        # Gana el tope más estricto; a igualdad, el primer motivo (el más
        # grave en el orden de aplicación) no se pisa. El motivo viaja
        # aunque la confianza ya estuviera bajo el tope: sin él la vista
        # no podía explicar la puerta cerrada.
        nonlocal confidence, confidence_cap, confidence_cap_reason
        confidence = min(confidence, cap)
        if confidence_cap is None or cap < confidence_cap:
            confidence_cap, confidence_cap_reason = cap, reason

    if fair_value is not None:
        if not fair_value["publishable"]:
            _apply_cap(0.5, "not_publishable")
        if fair_value.get("plausible") is False:
            _apply_cap(0.5, "fair_value_not_plausible")
        if coherence["discrepancy"]:
            _apply_cap(0.5, "model_discrepancy")
        if inp.extreme_upside:
            _apply_cap(0.5, "extreme_upside")
        if fair_value["stale"]:
            _apply_cap(0.6, "stale_fair_value")
        if coherence["wide_range"] and not coherence["discrepancy"]:
            _apply_cap(0.6, "wide_scenario_range")
        if coherence["warnings"]:
            _apply_cap(0.6, "model_warnings")
        if coherence["estimated_inputs"]:
            _apply_cap(0.6, "estimated_inputs")
    components = _score_components(inp)
    present_blocks = [b for b in DATA_BLOCKS if b in present]
    # Calidad (señal) y completitud (cobertura) por separado: el total y la
    # «confianza» mezclaban ambas y una fila completa pero floja leía como
    # buena, o una señal fuerte con huecos como mala sin decir por qué.
    quality_score = _score_groups(components)["calidad"]["score"]
    completeness_score = round(100 * len(present) / len(DATA_BLOCKS))
    why = _dedupe_texts(why)
    risks = _dedupe_texts(risks)
    invalidators = _dedupe_texts(invalidators)
    sources = _dedupe_citations(sources)

    # Sin valor justo no hay recomendación: fail-closed.
    if fair_value is None:
        no_fv = (
            "Sin valor justo: no hay tesis publicada ni valoración del motor para este ticker, "
            "así que no se puede estimar potencial ni recomendar nada."
            if not english
            else "No fair value: there is no published thesis or engine valuation for this ticker, "
            "so no upside can be estimated and nothing can be recommended."
        )
        return Recommendation(
            ticker=ticker,
            verdict="sin_base",
            score=None,
            confidence=0.0,
            upside_pct=None,
            fair_value=None,
            price=inp.price,
            what=no_fv,
            why=_dedupe_texts([no_fv, *why]),
            risks=risks,
            invalidators=invalidators,
            sources=sources,
            missing_data=missing,
            disabled_sources=list(inp.disabled_sources),
            disclaimer=disclaimer,
            language=inp.language,
            score_components=components,
            confidence_blocks_present=present_blocks,
            confidence_cap=confidence_cap,
            confidence_cap_reason=confidence_cap_reason,
            quality_score=None,
            completeness_score=completeness_score,
            study_blockers=["no_fair_value"],
            study_blocker_reason=no_fv,
            thesis_version=inp.thesis_version,
            thesis_status=inp.thesis_status,
            thesis_as_of=inp.thesis_as_of,
            price_as_of=inp.price_as_of or None,
        )

    score = int(sum(components.values()))
    score = max(0, min(100, score))

    # Puerta única y embudo coherentes: «estudiar» si y solo si ningún
    # filtro bloquea, en el mismo orden que pinta la vista (publicable →
    # vigente → plausible → discrepancia entre modelos → divisa →
    # potencial → puntuación/corroboración → cobertura). Umbrales rec-v3:
    # puntuación >= STUDY_SCORE_MIN (50) y corroboración >=
    # STUDY_CORROBORATION_MIN (15 puntos fuera de valoración; sin ella, un
    # potencial alto solo más presencia suelta llegaba a «estudiar» por
    # completitud). Antes un valor no publicable o con modelos
    # discrepantes y puntuación alta se leía «vigilar» genérico y el
    # potencial orientativo de otra superficie (+88…+197 %) parecía un
    # fallo del motor; ahora el primer bloqueo va en llano en ``what``.
    # Detrás de la puerta el upside es None por diseño: el motivo de tope
    # sale igual aunque la puntuación ya no diera «estudiar».
    corroboration = sum(
        points for block, points in components.items() if block != "valoracion"
    )
    blockers: list[str] = []
    if not inp.fair_value_publishable:
        blockers.append("not_publishable")
    if fair_value["stale"]:
        blockers.append("stale")
    if fair_value.get("plausible") is False:
        blockers.append("not_plausible")
    if coherence["discrepancy"]:
        blockers.append("model_discrepancy")
    if inp.currency_mismatch:
        blockers.append("currency_mismatch")
    if inp.extreme_upside:
        blockers.append("extreme_upside")
    if not blockers and (upside is None or upside < 0.15):
        blockers.append("upside_below_15")
    if score < STUDY_SCORE_MIN or corroboration < STUDY_CORROBORATION_MIN:
        blockers.append("score_below_threshold")
    if confidence < 0.5:
        blockers.append("confidence_below_50")

    fair_reason = _fix_known_typos(str(fair_value.get("reason") or "").strip())
    if score < STUDY_SCORE_MIN:
        score_reason = (
            f"no llega a «estudiar» porque su puntuación es {score}/100 y se piden {STUDY_SCORE_MIN} "
            f"(calidad de señal {quality_score}/100, completitud {completeness_score}/100)"
            if not english else
            f"it does not reach 'study' because its score is {score}/100 and {STUDY_SCORE_MIN} is required "
            f"(signal quality {quality_score}/100, completeness {completeness_score}/100)"
        )
    else:
        score_reason = (
            f"no llega a «estudiar» porque su corroboración fuera de la valoración es "
            f"{corroboration} puntos y se piden {STUDY_CORROBORATION_MIN} "
            f"(calidad de señal {quality_score}/100, completitud {completeness_score}/100)"
            if not english else
            f"it does not reach 'study' because its corroboration outside valuation is "
            f"{corroboration} points and {STUDY_CORROBORATION_MIN} is required "
            f"(signal quality {quality_score}/100, completeness {completeness_score}/100)"
        )
    blocker_text = {
        "not_publishable": (
            "no llega a «estudiar» porque su valoración todavía es orientativa, no publicable"
            + (f" ({fair_reason})" if fair_reason else "")
            + "; el potencial que se vea en otra pantalla es orientativo y no cuenta hasta publicarla"
            if not english else
            "it does not reach 'study' because its valuation is still indicative, not publishable"
            + (f" ({fair_reason})" if fair_reason else "")
            + "; any upside shown elsewhere is indicative and does not count until it is published"
        ),
        "stale": ("no llega a «estudiar» porque su valoración está desactualizada"
                  if not english else "it does not reach 'study' because its valuation is stale"),
        "not_plausible": ("no llega a «estudiar» porque el valor estimado se aleja demasiado del precio para fiarse"
                          if not english else "it does not reach 'study' because the estimated value is too far from the price to trust"),
        "model_discrepancy": ("no llega a «estudiar» porque los modelos discrepan: la cifra canónica cae fuera de su propio rango de escenarios"
                              if not english else "it does not reach 'study' because the models disagree: the canonical figure falls outside its own scenario range"),
        "extreme_upside": (
            "no llega a «estudiar» porque su valoración implica un potencial extremo "
            "(más del +100 %, valor justo más del doble del precio) y a esa distancia "
            "lo probable es error del modelo: el porcentaje exacto no se publica "
            "hasta contrastar los supuestos en la ficha"
            if not english else
            "it does not reach 'study' because its valuation implies extreme upside "
            "(over +100%, fair value more than twice the price) and at that distance "
            "a model error is more likely: the exact percentage is not published "
            "until the assumptions are checked on the company page"
        ),
        "currency_mismatch": ("no llega a «estudiar» porque valor justo y precio están en divisas no comparables"
                              if not english else "it does not reach 'study' because fair value and price are in non-comparable currencies"),
        "upside_below_15": (f"no llega a «estudiar» porque el potencial estimado ({_fmt_pct(upside)}) es menor del 15 %"
                            if not english else f"it does not reach 'study' because the estimated upside ({_fmt_pct(upside)}) is below 15%"),
        "score_below_threshold": score_reason,
        "confidence_below_50": (f"no llega a «estudiar» porque solo hay {len(present)} de {len(DATA_BLOCKS)} bloques de datos"
                                if not english else
                                f"it does not reach 'study' because only {len(present)} of {len(DATA_BLOCKS)} data blocks are present"),
    }
    study_blocker_reason = blocker_text[blockers[0]] if blockers else None

    if not blockers:
        verdict = "estudiar"
    elif score >= 40:
        verdict = "vigilar"
    else:
        verdict = "no_prioritaria"

    if verdict == "estudiar":
        what = (
            f"Estudiar {ticker} en profundidad: potencial del {_fmt_pct(upside)} frente al valor justo, "
            f"puntuación {score}/100 (calidad de señal {quality_score}/100, completitud {completeness_score}/100)."
            if not english
            else f"Study {ticker} in depth: {_fmt_pct(upside)} upside vs fair value, score {score}/100 "
            f"(signal quality {quality_score}/100, completeness {completeness_score}/100)."
        )
    elif verdict == "vigilar":
        what = (
            f"Vigilar {ticker}: puntuación {score}/100 (calidad de señal {quality_score}/100, "
            f"completitud {completeness_score}/100); {study_blocker_reason}."
            if not english
            else f"Watch {ticker}: score {score}/100 (signal quality {quality_score}/100, "
            f"completeness {completeness_score}/100); {study_blocker_reason}."
        )
    else:
        what = (
            f"{ticker} no es prioritaria ahora: puntuación {score}/100 (calidad de señal "
            f"{quality_score}/100, completitud {completeness_score}/100); {study_blocker_reason}."
            if not english
            else f"{ticker} is not a priority now: score {score}/100 (signal quality "
            f"{quality_score}/100, completeness {completeness_score}/100); {study_blocker_reason}."
        )

    return Recommendation(
        ticker=ticker,
        verdict=verdict,
        score=score,
        confidence=confidence,
        upside_pct=upside,
        fair_value=fair_value,
        price=inp.price,
        what=what,
        why=why,
        risks=risks,
        invalidators=invalidators,
        sources=sources,
        missing_data=missing,
        disabled_sources=list(inp.disabled_sources),
        disclaimer=disclaimer,
        language=inp.language,
        score_components=components,
        confidence_blocks_present=present_blocks,
        confidence_cap=confidence_cap,
        confidence_cap_reason=confidence_cap_reason,
        quality_score=quality_score,
        completeness_score=completeness_score,
        study_blockers=blockers,
        study_blocker_reason=study_blocker_reason,
        thesis_version=inp.thesis_version,
        thesis_status=inp.thesis_status,
        thesis_as_of=inp.thesis_as_of,
        price_as_of=inp.price_as_of or None,
    )


# ------------------------------------------------------- adaptador desde BD


def _vector_chat_enabled() -> bool:
    """RAG legacy: en chat está apagado salvo CAVAAI_ENABLE_VECTOR_CHAT=1.

    El adaptador respeta el mismo interruptor en lugar de puentearlo.
    """
    import os

    return os.getenv("CAVAAI_ENABLE_VECTOR_CHAT") == "1"


def disabled_source_notes(*, expert_verdict_present: bool = False) -> list[str]:
    """Fuentes no consultadas en esta vía, declaradas (A22).

    Encendido no significa consumido: el RAG v2 y el panel de expertos
    están encendidos en producción, y antes eso hacía desaparecer la nota
    sin que la recomendación los leyera (omisión silenciosa). Ahora cada
    fuente declara su estado real en esta vía.
    """
    from app.core.config import get_settings

    notes: list[str] = []
    try:
        settings = get_settings()
    except Exception:  # noqa: BLE001 - sin settings, se declaran por defecto
        settings = None
    if settings is None or not getattr(settings, "knowledge_rag_enabled", False):
        notes.append(
            "RAG de conocimiento apagado: KNOWLEDGE_RAG_ENABLED=false"
        )
    else:
        notes.append(
            "RAG de conocimiento v2 encendido pero no consultado en la "
            "recomendación (doctrina de Biblioteca, no datos de empresa; "
            "su búsqueda no cabe en esta vía determinista): se usa en el "
            "chat del Cerebro, no aquí"
        )
    if settings is None or not getattr(settings, "expert_team_enabled", False):
        notes.append(
            "Equipo de expertos apagado: EXPERT_TEAM_ENABLED=false"
        )
    elif not expert_verdict_present:
        notes.append(
            "Equipo de expertos encendido pero sin corrida guardada para "
            "este ticker: la recomendación no lo dispara (sin gasto de "
            "cuota); se genera desde la pantalla de tesis"
        )
    if not _vector_chat_enabled():
        notes.append(
            "RAG legacy (portfolio_research_documents) apagado en chat salvo CAVAAI_ENABLE_VECTOR_CHAT=1"
        )
    notes.append(
        "Consenso de analistas no cableado en el adaptador (solo se acepta ya resuelto por quien llama)"
    )
    notes.append(
        "13F por ticker sin inferencia: ManagerHolding guarda CUSIP + nombre del emisor, nunca un ticker inferido"
    )
    return notes

def _expert_verdict_summary(run, result, language: str) -> dict[str, Any]:
    """Resumen del veredicto persistido que consume la recomendación."""
    from app.services.expert_team import view as expert_view

    shown = expert_view.thesis_view(run, result, language)
    return {
        "label": shown.verdict.label if shown.verdict else None,
        "rationale": shown.verdict.rationale if shown.verdict else "",
        "finished_at": shown.finished_at.isoformat() if shown.finished_at else None,
        "answered": [
            section.expert for section in shown.sections if section.cited > 0
        ],
        "stances": {
            section.expert: section.stance
            for section in shown.sections
            if section.cited > 0
        },
        "conflicts": list(shown.conflicts),
        "judge_timed_out": bool(shown.judge_timed_out),
    }


def build_inputs(
    db,
    company,
    *,
    language: str = "es",
    rag_sources: list[SourceCitation] | None = None,
    analyst: dict[str, Any] | None = None,
    shared: dict[str, Any] | None = None,
) -> RecommendationInputs:
    """Reúne los datos del ticker desde los servicios existentes.

    Solo lectura. Cada fuente va en su propio ``try/except``: si una falla
    o no tiene datos, ese bloque queda ausente (``SIN_DATOS``) y el resto
    sigue. No recalcula el motor de valoración (usa lo persistido) ni
    ejecuta órdenes ni persiste recomendaciones.

    ``shared`` (solo lote, ver ``recommend_for_companies``): lecturas ya
    hechas una vez para todo el lote (valor justo por lotes, resumen de
    cartera, acciones corporativas, dividendos, niveles DCA y hits RAG).
    Sin ``shared`` el camino de un ticker es el de siempre. Una clave
    ausente significa «no precalculado»: se lee aquí como antes, así un
    fallo del precalculo degrada igual que un fallo por ticker.
    """
    from sqlalchemy import desc, select

    shared = shared or {}

    ticker = str(company.ticker).upper()
    inp = RecommendationInputs(ticker=ticker, language=language, rag_sources=list(rag_sources or []))

    # 1. Valor justo único (tesis o motor persistido, sin recalcular).
    try:
        from app.services.fair_value_service import resolve_fair_values

        readings = shared.get("fair_values")
        if readings is None:
            readings = resolve_fair_values(db, [company])
        reading = readings.get(int(company.id))
        if reading is not None:
            inp.fair_value = dict(reading)
            if reading.get("thesis_version") is not None:
                inp.thesis_version = int(reading["thesis_version"])
                inp.thesis_status = "published"
                as_of = reading.get("as_of")
                inp.thesis_as_of = str(as_of) if as_of else None
    except Exception:  # noqa: BLE001 - degrada a SIN_DATOS
        logger.warning("recommendations: valor justo no disponible para %s", ticker, exc_info=True)

    # 2. Precio de mercado en caché (5 min TTL). En lote viene precargado
    # con get_prices_batch (1 consulta para todo el universo; antes una
    # por empresa en frío, hasta 60).
    try:
        from app.services.cached_market_data import CachedMarketDataService

        prices = shared.get("prices")
        quote = (
            prices.get(int(company.id))
            if prices is not None
            else CachedMarketDataService().get_latest_price(db, int(company.id))
        )
        if quote:
            inp.price = float(quote["price"])
            inp.price_as_of = str(quote.get("as_of") or "")
            inp.price_source = str(quote.get("source") or "")
            inp.price_currency = str(quote.get("currency") or "") or None
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: precio no disponible para %s", ticker, exc_info=True)

    # 3. Reglas de invalidación de la última tesis publicada.
    try:
        from app.services.thesis_invalidation_rules import latest_thesis, syncable_thesis_rules

        thesis = (
            shared["latest_theses"].get(int(company.id))
            if "latest_theses" in shared
            else latest_thesis(db, int(company.id))
        )
        if thesis is not None and getattr(thesis, "status", None) == "published":
            inp.thesis_version = int(thesis.version)
            inp.thesis_status = "published"
            inp.invalidation_rules = list(syncable_thesis_rules(thesis))
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: reglas de tesis no disponibles para %s", ticker, exc_info=True)

    # 4. Screener: screens guardados que casa el ticker (persistidos).
    try:
        from app.models import SavedScreen, SavedScreenMatch

        if "screen_matches" in shared:
            inp.screener_matches = list(shared["screen_matches"].get(int(company.id), []))
            inp.screener_match_dates = dict(
                (shared.get("screen_match_dates") or {}).get(int(company.id), {})
            )
        else:
            rows = db.scalars(
                select(SavedScreenMatch).where(
                    SavedScreenMatch.company_id == int(company.id),
                    SavedScreenMatch.active.is_(True),
                )
            ).all()
            if rows:
                screens = {
                    int(s.id): str(s.name)
                    for s in db.scalars(
                        select(SavedScreen).where(SavedScreen.id.in_([int(r.saved_screen_id) for r in rows]))
                    ).all()
                }
                inp.screener_matches = [screens[int(r.saved_screen_id)] for r in rows if int(r.saved_screen_id) in screens]
                for r in rows:
                    name = screens.get(int(r.saved_screen_id))
                    matched = getattr(r, "last_matched_at", None)
                    if name and matched is not None:
                        day = str(matched)[:10]
                        if day > inp.screener_match_dates.get(name, ""):
                            inp.screener_match_dates[name] = day
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: screener no disponible para %s", ticker, exc_info=True)

    # 5. Catalizadores próximos (90 días; solo tablas guardadas).
    # Antes se llamaba a build_catalysts con listas vacías y el bloque
    # salía siempre vacío: ahora se alimenta con EarningsDate (refresco
    # programado), DividendRecord y CorporateAction persistidos.
    try:
        from app.models import EarningsDate
        from app.services.catalyst_calendar_service import (
            build_catalysts,
            pending_actions,
            upcoming_dividend_records,
        )

        today = date.today()
        from datetime import timedelta

        until = today + timedelta(days=90)
        if "earnings_by_ticker" in shared:
            earnings = list(shared["earnings_by_ticker"].get(ticker, []))
        else:
            earnings_rows = db.scalars(
                select(EarningsDate).where(
                    EarningsDate.ticker == ticker,
                    EarningsDate.event_date >= today,
                    EarningsDate.event_date <= until,
                )
            ).all()
            earnings = [
                {
                    "symbol": ticker,
                    "date": row.event_date.isoformat(),
                    "time": row.session or "time-not-supplied",
                }
                for row in earnings_rows
            ]
        events = build_catalysts(
            held={ticker},
            held_us=set(),
            desde=today,
            hasta=until,
            earnings=earnings,
            dividends=[],
            actions=(
                shared["pending_actions"]
                if "pending_actions" in shared
                else pending_actions(db, today, until)
            ),
            watchlist={ticker},
            watchlist_us={ticker},
            records=(
                shared["dividend_records"].get(ticker, [])
                if "dividend_records" in shared
                else upcoming_dividend_records(db, {ticker}, today, until)
            ),
        )
        inp.catalysts = [dict(e) for e in events if str(e.get("ticker", "")).upper() == ticker][:10]
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: catalizadores no disponibles para %s", ticker, exc_info=True)

    # 6. Noticias recientes de la empresa (persistidas, con su fuente y URL).
    try:
        from app.models import NewsEvent

        if "latest_news" in shared:
            rows = shared["latest_news"].get(int(company.id), [])
        else:
            rows = db.scalars(
                select(NewsEvent)
                .where(NewsEvent.company_id == int(company.id))
                .order_by(desc(NewsEvent.date), desc(NewsEvent.id))
                .limit(5)
            ).all()
        inp.news = [
            {
                "title": r.title,
                "source": r.source,
                "url": r.url,
                "impact_direction": r.impact_direction,
                "date": r.date.isoformat() if isinstance(r.date, datetime) else str(r.date),
            }
            for r in rows
        ]
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: noticias no disponibles para %s", ticker, exc_info=True)

    # 7. Insider Form 4 recientes (compras vs ventas, sin derivados).
    try:
        from app.services.recommendation_batch_reads import insider_counts

        counts = shared.get("insider_counts")
        if counts is None:
            counts = insider_counts(db, [ticker])
        if ticker in counts:
            inp.insider_buys, inp.insider_sells = counts[ticker]
        periods = shared.get("insider_periods")
        if periods is None and "insider_counts" not in shared:
            from app.services.recommendation_batch_reads import insider_periods

            periods = insider_periods(db, [ticker])
        if periods and periods.get(ticker):
            inp.insider_period = str(periods[ticker])
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: insider no disponible para %s", ticker, exc_info=True)

    # 8. Nivel DCA guardado (sin recalcular el motor).
    try:
        from app.core.tenancy import session_tenant_id
        from app.services.dca_level_reader import read_dca_levels

        tenant = session_tenant_id(db)
        if tenant is not None:
            levels = shared.get("dca_levels")
            if levels is None:
                levels = read_dca_levels(db, int(tenant), [ticker])
            reading = (levels or {}).get(ticker)
            if reading is not None:
                inp.dca_level = int(reading.level)
                inp.dca_status = str(reading.status)
                inp.dca_source = "dca_signal_engine (persistido)"
                signal_day = getattr(reading, "signal_date", None) or getattr(
                    reading, "evaluated_at", None
                )
                inp.dca_as_of = str(signal_day)[:10] if signal_day else None
                inp.dca_period = str(getattr(reading, "period", "") or "") or None
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: nivel DCA no disponible para %s", ticker, exc_info=True)

    # 9. Cartera: ¿en cartera? ¿con qué peso?
    try:
        from app.services.cached_portfolio_valuation import CachedPortfolioValuationService

        summary = shared.get("portfolio_summary")
        if summary is None:
            # get_positions_summary no trae la lista de posiciones: held y
            # peso quedaban siempre sin poblar. El snapshot si la trae, con
            # value_base canonico por posicion y total en la misma divisa.
            summary = CachedPortfolioValuationService().get_portfolio_snapshot(db)
        summary = summary or {}
        positions = summary.get("positions") or summary.get("items") or []
        total = float(summary.get("total_value") or summary.get("total") or 0) or None
        for pos in positions:
            pos_ticker = str(pos.get("ticker") or pos.get("symbol") or "").upper()
            if pos_ticker == ticker:
                inp.held = True
                # Numerador en divisa base como el denominador: «value» es
                # el nativo (peniques en GBp, dolares en USD) y mezclarlo
                # con el total en base daba un peso de otra moneda. El
                # respaldo «value» conserva el contrato compartido de lote.
                value = pos.get("value_base")
                if value is None:
                    value = pos.get("value") or pos.get("market_value")
                if value is not None and total:
                    inp.portfolio_weight_pct = float(value) / float(total) * 100.0
                break
        else:
            if positions:
                inp.held = False
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: cartera no disponible para %s", ticker, exc_info=True)

    # 10. Alertas de nivel de entrada activas para la empresa.
    try:
        from app.models import ResearchAlert
        from app.services.recommendation_batch_reads import ENTRY_STATUSES

        if "entry_alerts" in shared:
            inp.entry_alerts = list(shared["entry_alerts"].get(int(company.id), []))
            inp.entry_alert_dates = dict(
                (shared.get("entry_alert_dates") or {}).get(int(company.id), {})
            )
        else:
            rows = db.scalars(
                select(ResearchAlert).where(
                    ResearchAlert.company_id == int(company.id),
                    ResearchAlert.status.in_(ENTRY_STATUSES),
                )
            ).all()
            for row in rows:
                label = str(getattr(row, "title", "") or getattr(row, "name", "") or f"alerta {row.id}")
                inp.entry_alerts.append(label)
                fired = getattr(row, "last_triggered_at", None) or getattr(
                    row, "created_at", None
                )
                if fired is not None:
                    day = str(fired)[:10]
                    if day > inp.entry_alert_dates.get(label, ""):
                        inp.entry_alert_dates[label] = day
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: alertas no disponibles para %s", ticker, exc_info=True)

    # 11. RAG legacy: solo si el llamador aporta tenant Y el interruptor
    # de chat vectorial está encendido (CAVAAI_ENABLE_VECTOR_CHAT=1). El
    # adaptador respeta el mismo gate que chat_service: apagado, no se
    # busca y la fuente queda declarada en disabled_sources, no simulada.
    # El RAG de conocimiento v2 no se consulta en esta vía (declarado).
    try:
        from app.core.tenancy import session_tenant_id
        from app.services.rag import RAGIndex

        tenant = session_tenant_id(db)
        if tenant is not None and _vector_chat_enabled():
            if "rag_hits" in shared:
                hits = shared["rag_hits"].get(ticker, [])
            else:
                hits = RAGIndex().search(ticker, ticker=ticker, limit=3, tenant_id=int(tenant))
            for hit in hits or []:
                title = str(hit.get("title") or hit.get("text", "")[:120] or "")
                if not title:
                    continue
                inp.rag_sources.append(
                    SourceCitation(
                        kind="rag",
                        label=str(hit.get("source_type") or hit.get("document_id") or "RAG"),
                        detail=title,
                    )
                )
    except Exception:  # noqa: BLE001
        logger.warning("recommendations: RAG no disponible para %s", ticker, exc_info=True)

    # 12. Veredicto YA persistido del panel de expertos (A22): solo
    # lectura de workflow_runs completado de este tenant/ticker. Nunca se
    # encola ni se llama al LLM desde la recomendación (cuota intacta).
    try:
        from app.core.config import get_settings

        if get_settings().expert_team_enabled:
            if "expert_verdicts" in shared:
                # Lote: resuelto una vez para todo el universo (None =
                # sin corrida guardada para este ticker, no un fallo).
                inp.expert_verdict = shared["expert_verdicts"].get(ticker)
            else:
                from app.services.expert_team import view as expert_view

                found = expert_view.latest_expert_thesis(db, ticker)
                if found is not None:
                    inp.expert_verdict = _expert_verdict_summary(
                        found[0], found[1], language
                    )
    except Exception:  # noqa: BLE001 - degrada a declarado, nunca rompe
        logger.warning("recommendations: veredicto de expertos no disponible para %s", ticker, exc_info=True)

    # Fuentes no consultadas en esta vía: se declaran en la respuesta.
    try:
        inp.disabled_sources = disabled_source_notes(
            expert_verdict_present=inp.expert_verdict is not None
        )
    except Exception:  # noqa: BLE001 - la declaración nunca rompe la lectura
        logger.warning("recommendations: no se pudo declarar fuentes apagadas para %s", ticker, exc_info=True)

    # 13. Consenso de analistas, solo si el llamador lo aporta ya resuelto.
    if analyst:
        try:
            if analyst.get("target_mean") is not None:
                inp.analyst_target_mean = float(analyst["target_mean"])
            if analyst.get("recommendation"):
                inp.analyst_recommendation = str(analyst["recommendation"])
            if analyst.get("count") is not None:
                inp.analyst_count = int(analyst["count"])
            if analyst.get("as_of"):
                inp.analyst_as_of = str(analyst["as_of"])
        except (TypeError, ValueError):
            logger.warning("recommendations: consenso de analistas inválido para %s", ticker)

    return inp


def recommend_for_company(db, company, *, language: str = "es", analyst: dict[str, Any] | None = None) -> Recommendation:
    """Atajo: reúne los datos y construye la recomendación (solo lectura)."""
    return build_recommendation(build_inputs(db, company, language=language, analyst=analyst))


def recommend_for_companies(
    db, companies, *, language: str = "es"
) -> dict[str, Recommendation]:
    """Lote de recomendaciones compartiendo las lecturas comunes.

    Antes la ruta por lotes llamaba a ``recommend_for_company`` en serie:
    cada ticker repetía el resumen de cartera, las acciones corporativas
    de toda la ventana, los dividendos, el nivel DCA, el valor justo de
    una en una y una búsqueda RAG completa (embedding + ensure de
    colección + query_points). Medido en producción 2026-12-13 con el
    universo real (57 tickers, 48 empresas): lote caliente 6,12 s en
    proceso (RAG 4,09 s, valor justo 1,34 s) y en logs 10,8-47,9 s bajo
    carga, con reintento del cliente a los 15 s apilando otra ejecución.

    Aquí cada lectura común se hace una vez (valor justo y dividendos ya
    aceptaban lote; RAG usa ``search_many``) y ``build_inputs`` consume el
    contexto compartido. Mismo resultado por ticker; un fallo al
    precalcular omite la clave y cada ticker degrada como antes.
    """
    from app.services.recommendation_batch_reads import batch_reads

    companies = list(companies)
    if not companies:
        return {}
    tickers = [str(company.ticker).upper() for company in companies]
    shared = batch_reads(db, [int(company.id) for company in companies], tickers)

    try:
        from app.services.fair_value_service import resolve_fair_values

        shared["fair_values"] = resolve_fair_values(db, companies)
    except Exception:  # noqa: BLE001 - por ticker degradará igual
        logger.warning("recommendations lote: valor justo no precalculado", exc_info=True)

    try:
        from app.services.cached_market_data import CachedMarketDataService

        # 1 consulta (y 1 entrada de caché) para todo el lote en vez de
        # una por empresa en frío: era el N+1 que quedaba (hasta 60).
        shared["prices"] = CachedMarketDataService().get_prices_batch(
            db, tuple(int(company.id) for company in companies)
        )
    except Exception:  # noqa: BLE001 - por ticker degradará igual
        logger.warning("recommendations lote: precios no precalculados", exc_info=True)

    try:
        from app.services.cached_portfolio_valuation import CachedPortfolioValuationService

        shared["portfolio_summary"] = (
            CachedPortfolioValuationService().get_portfolio_snapshot(db) or {}
        )
    except Exception:  # noqa: BLE001
        logger.warning("recommendations lote: cartera no precalculada", exc_info=True)

    try:
        from datetime import timedelta

        from app.services.catalyst_calendar_service import (
            pending_actions,
            upcoming_dividend_records,
        )

        today = date.today()
        until = today + timedelta(days=90)
        shared["pending_actions"] = pending_actions(db, today, until)
        grouped: dict[str, list[dict]] = {}
        for record in upcoming_dividend_records(db, set(tickers), today, until):
            grouped.setdefault(str(record.get("ticker", "")).upper(), []).append(record)
        shared["dividend_records"] = grouped
    except Exception:  # noqa: BLE001
        logger.warning("recommendations lote: catalizadores no precalculados", exc_info=True)

    try:
        from app.core.tenancy import session_tenant_id
        from app.services.dca_level_reader import read_dca_levels

        tenant = session_tenant_id(db)
        if tenant is not None:
            shared["dca_levels"] = read_dca_levels(db, int(tenant), tickers) or {}
    except Exception:  # noqa: BLE001
        logger.warning("recommendations lote: DCA no precalculado", exc_info=True)

    try:
        from app.core.tenancy import session_tenant_id
        from app.services.rag import RAGIndex

        tenant = session_tenant_id(db)
        if tenant is not None and _vector_chat_enabled():
            hits = RAGIndex().search_many(
                [(ticker, ticker) for ticker in tickers],
                limit=3,
                tenant_id=int(tenant),
            )
            shared["rag_hits"] = dict(zip(tickers, hits))
    except Exception:  # noqa: BLE001
        logger.warning("recommendations lote: RAG no precalculado", exc_info=True)

    try:
        from app.core.config import get_settings

        if get_settings().expert_team_enabled:
            from app.services.expert_team import view as expert_view

            # Antes: una consulta JSON + hidratación de payloads por
            # ticker (hasta 60) dentro de build_inputs; el presupuesto
            # de queries del lote ni lo veía porque el test corre con
            # el panel apagado y producción lo tiene encendido.
            found_by_ticker = expert_view.latest_expert_theses(db, tickers)
            shared["expert_verdicts"] = {
                ticker: (
                    _expert_verdict_summary(*found_by_ticker[ticker], language)
                    if ticker in found_by_ticker
                    else None
                )
                for ticker in tickers
            }
    except Exception:  # noqa: BLE001 - por ticker degradará igual
        logger.warning("recommendations lote: expertos no precalculados", exc_info=True)

    return {
        str(company.ticker).upper(): build_recommendation(
            build_inputs(db, company, language=language, shared=shared)
        )
        for company in companies
    }
