import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Company, Position
from app.services.llm_router import route_model
from app.services.news_relevance import (
    ANALYST_MAX_MATERIALITY,
    genre_materiality_cap,
    headline_other_listed_entity_only,
    headline_place_only,
    is_analyst_action_headline,
    news_genre_tier,
)
from app.services.position_value import position_base_value
from app.services.source_hierarchy_service import SourceTier, classify_source

MATERIAL_KEYWORDS = {
    # "shares" a secas y "atm" como subcadena marcaban dilucion en cualquier
    # titular bursatil ("Shares of AT&T fell", "platform"): solo cuentan frases
    # de emision/venta de acciones y el programa ATM como palabra completa.
    "dilution": [
        "dilution", "dilutive", "atm program", "atm offering", "at-the-market",
        "capital raise", "convertible", "share issuance", "issue new shares",
        "new shares", "share sale", "stock sale", "public offering",
        "equity offering", "stock offering", "share offering", "secondary offering",
        "direct offering", "follow-on offering", "common stock offering",
        "offering of common stock", "offering of shares", "offering of ordinary shares",
        "emision de acciones", "ampliacion de capital",
        "dilucion de los accionistas", "dilucion accionarial", "dilutivo", "oferta de acciones", "oferta publica de acciones",
        "colocacion de acciones",
    ],
    "earnings": [
        "earnings", "guidance", "revenue", "eps", "fcf", "margin",
        # Castellano: sin esto un titular de resultados en español no abre
        # revision (la guarda de titular generico exige un evento concreto).
        "resultados trimestrales", "resultados anuales", "resultados financieros",
        "resultados del primer trimestre", "resultados del segundo trimestre",
        "resultados del tercer trimestre", "resultados del cuarto trimestre",
        "ingresos de explotacion", "ingresos trimestrales", "cifra de ingresos",
        "beneficio neto", "beneficios trimestrales", "beneficio por accion",
        "margen operativo", "margen bruto", "margen neto",
        "prevision de resultados", "prevision de ingresos",
        "previsiones de resultados", "previsiones de ingresos",
    ],
    "regulatory": [
        "fda", "sec", "fcc", "ema", "regulatory", "investigation", "approval",
        "cnmv", "regulador financiero", "regulador bancario", "regulatorio", "regulatoria",
        "investigacion de la fiscalia",
        "investigacion antimonopolio",
    ],
    # "launch", "customer" y "award" como palabra suelta marcaban ruido como
    # evento de contrato (QA: «Reese Witherspoon launches lifestyle brand»):
    # solo cuentan frases con contexto de negocio.
    "contract": [
        "contract", "backlog", "partnership",
        "launches new", "product launch", "launch of", "new customers",
        "customer win", "contract award", "awarded",
        "nuevo contrato", "contrato de suministro", "contrato de defensa",
        "firma un acuerdo", "firma acuerdo", "signs deal", "signs agreement",
        "signed deal", "signed agreement", "new deal", "acuerdo comercial",
        "cartera de pedidos", "adjudicacion de contrato", "nuevos clientes",
    ],
    "capital_allocation": [
        "buyback", "repurchase", "dividend", "spin-off", "asset sale",
        "recompra de acciones", "dividendo extraordinario", "dividendo trimestral",
        "dividendo anual", "dividendo por accion", "escision de su filial", "escision de la filial", "venta de activos",
    ],
    # Tesis viva al dia: lo operativo tambien abre revision. Frases con
    # contexto (como contract): "launch" suelto no marca nada.
    "produccion": [
        "production delay", "factory delay", "manufacturing delay",
        "production ramp", "production rate", "retraso de produccion",
        "retraso de fabrica", "retraso en la fabrica", "produccion en marcha",
        "ritmo de produccion", "cadencia de produccion", "satelites por mes",
    ],
    "lanzamiento": [
        "launch delay", "launch date", "launch-constrained", "awaiting launch",
        "satellite launch", "launches satellite", "lanzamiento del satelite",
        "waiting for launch", "retraso del lanzamiento", "fecha de lanzamiento",
        "esperando lanzamiento", "cuello de botella en el lanzamiento",
    ],
    "permiso": [
        "permiso denegado", "permiso aprobado", "licencia denegada",
        "licencia aprobada", "permit denied", "permit approved",
        "regulatory approval granted", "autorizacion denegada",
    ],
    "capacidad": [
        "capacidad instalada", "ampliacion de capacidad", "capacity expansion",
        "capacity delay", "retraso de capacidad", "nueva planta en marcha",
        "plant commissioning", "puesta en marcha de la planta",
    ],
    "cliente": [
        "cliente perdido", "pierde un cliente", "lost customer",
        "customer loss", "contrato cancelado", "contract cancelled",
        "contract canceled", "resolucion del contrato",
    ],
    "financiacion": [
        "financiacion cerrada", "financing closed", "linea de credito aprobada",
        "credit facility approved", "deuda refinanciada", "refinanciacion cerrada",
        "financiacion denegada", "financing denied",
    ],
}

ASSUMPTIONS_BY_EVENT_TYPE = {
    "dilution": ["share_count", "cash_runway", "dilution_risk"],
    "earnings": ["revenue_growth", "fcf_margin", "guidance"],
    "regulatory": ["approval_probability", "regulatory_risk"],
    "contract": ["revenue_timing", "backlog_conversion"],
    "capital_allocation": ["share_count", "capital_allocation"],
    "produccion": ["production_timeline", "revenue_timing"],
    "lanzamiento": ["launch_timeline", "revenue_timing"],
    "permiso": ["approval_probability", "regulatory_risk"],
    "capacidad": ["capacity_timeline", "revenue_timing"],
    "cliente": ["backlog_conversion", "revenue_timing"],
    "financiacion": ["cash_runway", "financing_risk"],
}

# Palabra completa inequívoca; lo ambiguo va por frase con contexto abajo.
# Verbos de mercado habituales: sin ellos el 85-100 % de los titulares salía
# «neutral» (medido en prod 28-oct-2026: BABA 60/60 neutral) y «upgrade» no
# era positivo mientras «downgrade» sí era negativo (asimetría). Las formas
# irregulares van explícitas: la flexión automática no cubre «won», «fell»,
# «sank», «slid» ni la doble consonante de «dropped»/«slipped».
POSITIVE_TERMS = [
    "approval", "buyback", "accelerate",
    "upgrade", "upgrading", "outperform", "overweight",
    "surge", "surging", "rally", "rallies", "rallied",
    "jump", "gain", "climb", "soar", "win", "won",
    "secure", "rise", "rose", "rising",
    "sube", "suben", "repunta", "aprueba", "aprueban",
]
NEGATIVE_TERMS = [
    "delay", "offering", "investigation", "default", "halt", "fraud",
    "overvalued", "downgrade", "sell-off", "selloff", "plunge", "plunging",
    "lawsuit",
    "tumble", "tumbling", "slump", "sink", "sank", "slide", "slid", "sliding",
    "slip", "slipped", "slipping", "fell", "falls", "falling",
    "drop", "dropped", "dropping", "warn", "downside", "scrutiny",
    "crackdown", "curb", "setback", "underperform", "underweight",
    "cae", "caen", "desploma", "multa",
]
CRITICAL_TERMS = ["bankruptcy", "fraud", "halt", "default"]

# Sentimiento por patrón verificado: «raise»/«record»/«beat»/«miss»/«cut» a
# palabra suelta invertían el signo con ruido (QA: «preorders fuertes» salía
# negativo; «praise» no debe contar como «raise»). Cada frase fija el objeto.
POSITIVE_PATTERNS = [
    "beats estimates", "beat estimates", "beats expectations",
    "beat expectations", "tops estimates", "tops expectations",
    "record revenue", "record sales", "record earnings", "record quarter",
    "record preorders", "record orders", "record demand", "record profit",
    "record results",
    "raises guidance", "raised guidance", "raises outlook", "raises forecast",
    "raises its dividend", "raises the dividend", "raises price target",
    "price target raised",
    "strong demand", "strong preorders", "preorders strong", "strong orders",
    "strong sales", "demand exceeds",
    "contract award",
]
NEGATIVE_PATTERNS = [
    "under pressure",
    "misses estimates", "missed estimates", "misses expectations",
    "missed expectations", "earnings miss", "revenue miss",
    "cuts guidance", "cut guidance", "guidance cut", "cuts forecast",
    "cuts outlook", "dividend cut", "price target cut",
    "priced for perfection", "valuation concern", "valuation risk",
    "stretched valuation",
    "weak demand", "weak preorders", "slowing demand", "demand slows",
]

def _fold(text: str) -> str:
    """Minusculas y sin tildes: "emisión" casa con "emision"."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


# Flexiones habituales (plural y verbo regular). Las siglas cortas (<= 3
# letras: sec, fda, atm, eps) no las admiten.
_INFLECTION = r"(?:s|es|ed|d|ing)?"


def _has_term(lower_text: str, term: str) -> bool:
    """Palabra completa con plural/flexion: "contracts" casa "contract",
    "repurchases" casa "repurchase", pero "sec" no casa dentro de "second"."""
    text, word = _fold(lower_text), _fold(term)
    suffix = "" if len(word) <= 3 else _INFLECTION
    return re.search(rf"(?<![a-z0-9]){re.escape(word)}{suffix}(?![a-z0-9])", text) is not None


def _has_phrase(lower_text: str, phrase: str) -> bool:
    """Frase con contexto, borde de palabra en ambos extremos y sin flexion:
    "raises guidance" no casa "praises guidance" ni "raised his guidance"."""
    text, words = _fold(lower_text), _fold(phrase)
    return re.search(rf"(?<![a-z0-9]){re.escape(words)}(?![a-z0-9])", text) is not None



def _contested_selloff(text: str) -> bool:
    """Opinión explícita sobre una venta excesiva, no un hecho de la tesis."""
    folded = _fold(text)
    return re.search(
        r"\bsell[ -]?off\b[^.!?]{0,140}(?:"
        r"(?:may|might|could) have punished[^.!?]{0,100}beyond[^.!?]{0,50}fundamentals"
        r"|(?:is|was|seems|looks|may be|might be|could be) (?:the )?overdone)",
        folded,
    ) is not None


def _has_resumption(lower_text: str) -> bool:
    """El texto anuncia la reanudación de la cotización tras un halt."""
    return (
        _has_term(lower_text, "resumption")
        or _has_phrase(lower_text, "resumes trading")
        or _has_phrase(lower_text, "trading resumes")
        or _has_phrase(lower_text, "resume trading")
    )


_NAME_NOISE = {
    "inc", "corp", "corporation", "ltd", "limited", "plc", "holdings", "holding", "group",
    "company", "co", "the", "sa", "nv", "ag", "se", "class", "common", "stock", "adr", "ordinary",
}
# Fuentes que publican de todo (medios y agregadores): solo ahí la mención de la
# empresa decide si la noticia es sobre ella. Filings, IR, transcripciones y
# notas del usuario nunca se degradan.
_GENERIC_SOURCE_TIERS = {"tier_4_reputable_media", "tier_5_data_provider", "tier_unknown"}
# Jerarquía de materialidad (auditoría 2026-12-18: todo salía alto y no
# discriminaba). Antes: base 3 + 2 por CADA tipo de keyword que el texto
# mencionara (un resumen largo toca earnings+contract+regulatory+
# dividend y llegaba a 10 sin hecho crítico), +2 extra por dilución
# (doble conteo del mismo tipo) y hasta +4 de contexto (especulativa,
# fuente, peso en cartera, negativo): un titular genérico sin evento
# salía 7/10 «alto». Ahora manda el hecho, no el vocabulario:
# - Nivel A (cambia valoración/tesis por sí solo): base 7.
# - Nivel B (operativo relevante): base 5.
# - Sin evento concreto: base 3.
# - Tipos adicionales: +1 en total, no +2 por tipo mencionado.
# - Contexto (fuente/cartera/especulativa/signo): capado a [-1, +1] en
#   total; el contexto modula, nunca crea materialidad de la nada.
# - Crítico (quiebra/fraude/halt/default): 10, como antes.
# El event_type es el de mayor jerarquía, no el primero del diccionario.
MATERIALITY_TIER_A = frozenset({"dilution", "earnings", "regulatory", "financiacion", "cliente"})
MATERIALITY_TIER_B = frozenset({
    "contract", "capital_allocation", "produccion", "lanzamiento", "permiso", "capacidad",
})
UNRELATED_NEWS_MAX_MATERIALITY = 6
SOCIAL_NEWS_MAX_MATERIALITY = 2

#: Clave de db.info para la foto de posiciones de UNA tanda de ingesta.
#: Cada noticia con empresa pagaba un select(Position) completo en
#: portfolio_weight (medido: 1 lectura de toda la cartera por noticia,
#: 25 sentencias en un barrido GDELT de 25 items). La tanda la precarga
#: una vez; fuera de tanda (noticia suelta por API) se lee como siempre.
#: Solo guarda datos LEIDOS (nunca pendientes), asi que un rollback a
#: media tanda no deja fantasmas; y las tandas de noticias no tocan
#: Position, asi que la foto no queda vieja dentro de su vida.
POSITIONS_SNAPSHOT_KEY = "materiality_positions_snapshot"


def mentions_company(text: str, company: Company | None) -> bool:
    """El texto cita el ticker o una palabra distintiva del nombre de la empresa.

    El token compartido con el topónimo o con una filial cotizada no
    cita a la empresa: «Brookfield boys basketball…» o la distribución
    de BEP no hacen material para BN el vocabulario de esa noticia.
    """
    if company is None:
        return True
    if headline_place_only(company.ticker, company.name, text):
        return False
    if headline_other_listed_entity_only(company.ticker, company.name, text):
        return False
    folded = _fold(text or "")
    ticker = (company.ticker or "").strip().lower()
    if ticker and re.search(rf"(?<![a-z0-9]){re.escape(ticker)}(?![a-z0-9])", folded):
        return True
    # Alias verificados (marca/producto): la prensa cita «AST SpaceMobile»,
    # «iPhones» o «Google» sin ticker ni nombre legal. _cites_company ya los
    # aceptaba como cita y este filtro los vetaba despues, asi que noticias
    # materiales guardadas salian en el Cerebro como «sin noticias
    # materiales» (gate 2026-12-21, tras #10876). Plural incluido: el
    # producto en plural cita a la empresa igual que en singular.
    # Import perezoso para no crear ciclo con el carril de noticias.
    from app.services.ticker_news_lane import _verified_aliases

    for alias in _verified_aliases(company):
        folded_alias = _fold(alias)
        if folded_alias and re.search(
            rf"(?<![a-z0-9]){re.escape(folded_alias)}(?:s|es)?(?![a-z0-9])", folded
        ):
            return True
    for token in re.findall(r"[a-z0-9]+", _fold(company.name or "")):
        if len(token) >= 3 and token not in _NAME_NOISE:
            if re.search(rf"(?<![a-z0-9]){re.escape(token)}", folded):
                return True
    return not (ticker or (company.name or "").strip())


def is_unrelated_generic_news(text: str, company: Company | None, source: str, url: str | None) -> bool:
    """Titular de una fuente genérica que no menciona ni el ticker ni el nombre."""
    if company is None:
        return False
    if classify_source(source, url).key not in _GENERIC_SOURCE_TIERS:
        return False
    return not mentions_company(text, company)

# Un evento mas viejo que esta ventana nunca es "urgente" por recencia: un
# filing de 2025 ingerido hoy no puede abrir una cola de revision urgente.
RECENT_URGENCY_WINDOW = timedelta(days=7)


def apply_recency_policy(
    requires_update: bool, published_at: datetime | None, reasons: list[str]
) -> bool:
    """La urgencia solo aplica a eventos recientes (o sin fecha conocida).

    El score de materialidad se conserva intacto; lo que se suprime es la
    cola de revision urgente sobre historia antigua.
    """
    if not requires_update or published_at is None:
        return requires_update
    moment = published_at if published_at.tzinfo is not None else published_at.replace(tzinfo=UTC)
    age = datetime.now(UTC) - moment
    if age > RECENT_URGENCY_WINDOW:
        if not any(r.startswith("historical_event") for r in reasons):
            reasons.append(f"historical_event age={age.days}d => urgencia por recencia suprimida")
        return False
    return requires_update


@dataclass(frozen=True)
class MaterialityAssessment:
    event_type: str
    matched_event_types: list[str]
    materiality_score: int
    impact_direction: str
    affected_assumptions: list[str]
    requires_update: bool
    portfolio_weight: float
    source_tier: str
    source_trust_score: float
    reasons: list[str]
    model_route: str
    source_policy: str


class MaterialityService:
    def assess_news(
        self,
        db: Session,
        company: Company | None,
        text: str,
        source: str,
        url: str | None,
        *,
        use_jev: bool = True,
        published_at: datetime | None = None,
        headline: str | None = None,
    ) -> MaterialityAssessment:
        lower_text = text.lower()
        matched_types = [
            event_type
            for event_type, keywords in MATERIAL_KEYWORDS.items()
            if any(_has_term(lower_text, keyword) for keyword in keywords)
        ]
        # Tipo principal por jerarquía (A antes que B; dentro del nivel,
        # orden del catálogo), no por posición en el diccionario.
        matched_types.sort(key=lambda t: 0 if t in MATERIALITY_TIER_A else 1)
        event_type = matched_types[0] if matched_types else "general_news"
        source_tier = classify_source(source, url)
        portfolio_weight = self.portfolio_weight(db, company) if company else 0.0

        # Jerarquía por dónde se declara el hecho: el texto que llega es
        # titular+resumen y el resumen de cualquier nota cita revenue,
        # margin, contract, dividend y SEC de pasada. Sin distinguir, una
        # nota de analista salía 9/10 y un recorte de guidance 8/10.
        # Hecho en el titular = nivel completo; hecho solo en el cuerpo =
        # un escalón menos (A->5, B->3) y los tipos extra del cuerpo no
        # suman. Fuentes primarias (regulador/empresa/transcripción)
        # exentas: su titular es genérico («8-K presentado») y el hecho
        # vive en el cuerpo. Sin titular (análisis manual) manda el texto.
        headline_types = [
            event_type
            for event_type, keywords in MATERIAL_KEYWORDS.items()
            if headline and any(_has_term(headline.lower(), keyword) for keyword in keywords)
        ] if headline else list(matched_types)
        primary_source = source_tier.key.startswith(("tier_1", "tier_2", "tier_3"))
        body_only = bool(headline) and not headline_types and bool(matched_types) and not primary_source
        if any(t in MATERIALITY_TIER_A for t in matched_types):
            materiality, tier = (5, "A_solo_cuerpo") if body_only else (7, "A")
        elif matched_types:
            materiality, tier = (3, "B_solo_cuerpo") if body_only else (5, "B")
        else:
            materiality, tier = 3, "sin_evento"
        reasons = [f"jerarquia={tier} base={materiality}"]
        if matched_types:
            reasons.append(f"matched_event_types={','.join(matched_types)}")
            if len(headline_types) > 1:
                # Hechos adicionales declarados en el titular corroboran;
                # mencionar vocabulario de otro tipo en el resumen no suma.
                materiality += 1
                reasons.append("tipos_adicionales_titular +1 (tope)")
        critical_hits = [word for word in CRITICAL_TERMS if _has_term(lower_text, word)]
        # Un aviso de reanudación («Trade Resumption», «trading resumes»)
        # siempre convive con la palabra «halt»: el crítico es el halt, no la
        # reanudación. Sin esta excepción la reanudación heredaba el 10/10
        # negativo del halt (QA prod 28-oct-2026: CIRO «Trade Resumption -
        # BN.PF.N» a 10/10 negativo con aviso de tesis).
        if _has_resumption(lower_text) and "halt" in critical_hits:
            critical_hits.remove("halt")
            reasons.append("trade_resumption: halt no critico")
        if critical_hits:
            materiality = max(materiality, 10)
            reasons.append("critical_term => 10")
        context_points = 0
        if company and ("pre_fcf" in company.factor_tags or "speculative" in company.factor_tags):
            context_points += 1
            reasons.append("speculative/pre_fcf company +1 contexto")
        source_adjustment = self._source_adjustment(source_tier)
        if source_adjustment:
            context_points += source_adjustment
            reasons.append(f"{source_tier.key} {source_adjustment:+d} contexto")
        portfolio_adjustment = self._portfolio_adjustment(portfolio_weight)
        if portfolio_adjustment:
            context_points += portfolio_adjustment
            reasons.append(f"portfolio_weight={portfolio_weight:.4f} {portfolio_adjustment:+d} contexto")
        impact_direction = self._impact_direction(lower_text)
        if impact_direction == "negative" and portfolio_weight >= 0.05:
            context_points += 1
            reasons.append("negative event on meaningful position +1 contexto")
        # El contexto modula +-1 en total: sin este tope, cartera+fuente+
        # especulativa convertían un titular genérico en 7/10 «alto».
        capped_context = max(-1, min(1, context_points))
        if critical_hits and capped_context < 0:
            capped_context = 0  # un crítico no baja por contexto
        if capped_context != context_points:
            reasons.append(f"contexto {context_points:+d} => {capped_context:+d} (tope)")
        materiality += capped_context

        if use_jev:
            # nosemgrep: gerarai-broad-except-pass -- triage opcional de Jev; nunca rompe la ingesta
            try:
                from app.services.jev_triage_service import (
                    apply_to_materiality,
                    classify_urgency_sync,
                )

                triage = classify_urgency_sync(text)
                if triage is not None and not triage.error:
                    materiality = apply_to_materiality(materiality, reasons, triage)
            except Exception:  # noqa: BLE001 — Jev es best-effort, nunca rompe ingesta
                pass

        # Redes sociales (tier_8_social, conversación pública): conversación sin
        # verificar. Nunca material: techo duro por debajo del umbral de
        # revisión, fuera de cualquier conteo de fuentes verificadas.
        if source_tier.key == "tier_8_social" and materiality > SOCIAL_NEWS_MAX_MATERIALITY:
            materiality = SOCIAL_NEWS_MAX_MATERIALITY
            reasons.append(f"fuente social sin verificar => max {SOCIAL_NEWS_MAX_MATERIALITY}")
        # Relevancia conservadora: nunca se descarta, solo se baja por debajo del
        # umbral de revisión (7) si la fuente es genérica y el texto no cita a la
        # empresa (QA: titulares de CoreWeave/HOOD con materialidad 10 en AAPL).
        if is_unrelated_generic_news(text, company, source, url) and materiality > UNRELATED_NEWS_MAX_MATERIALITY:
            materiality = UNRELATED_NEWS_MAX_MATERIALITY
            reasons.append(f"sin mención de la empresa en fuente genérica => max {UNRELATED_NEWS_MAX_MATERIALITY}")
        # Nota de analista sin hecho propio: techo bajo el umbral de
        # revisión aunque el resumen sume vocabulario material.
        analyst_note = is_analyst_action_headline(headline) and not primary_source
        if analyst_note and materiality > ANALYST_MAX_MATERIALITY:
            materiality = ANALYST_MAX_MATERIALITY
            reasons.append(f"nota de analista sin hecho => max {ANALYST_MAX_MATERIALITY}")
        # Género editorial en ingesta, no solo en lectura: opinión/lista
        # con vocabulario material (o un término crítico citado) nacía
        # en 9-10 con requires_update y solo la lectura lo capaba a 2,
        # dejando el flag incoherente en cada superficie que lo lee.
        # Mismo techo que effective_materiality (genre_materiality_cap);
        # sin titular (análisis manual) no hay género que declarar.
        genre_cap = genre_materiality_cap(headline, source_tier.key, source) if headline else None
        if genre_cap is not None and materiality > genre_cap:
            materiality = int(genre_cap)
            reasons.append(f"genero editorial sin hecho => max {int(genre_cap)}")
        opinion_or_list = bool(headline) and news_genre_tier(headline, source_tier.key, source) == 2
        materiality = max(1, min(materiality, 10))
        requires_update = materiality >= 7 or (portfolio_weight >= 0.10 and materiality >= 6)
        if analyst_note or opinion_or_list or (body_only and not critical_hits):
            # Ni la nota de analista ni el vocabulario del cuerpo abren
            # revisión de tesis: el hecho que la abre se declara.
            if requires_update:
                reasons.append("sin hecho en titular => sin revision de tesis")
            requires_update = False
        # Titular generico: sin ningun evento concreto (resultados, dilucion,
        # regulatorio, contrato, capital) ni termino critico, la nota solo
        # sube por contexto (peso en cartera, empresa especulativa, triaje).
        # Eso no es una cifra ni un riesgo de la tesis: no abre revision.
        if not matched_types and not critical_hits:
            # La razón se declara siempre, no solo cuando el contexto
            # había abierto revisión: sin ella el score bajo no se explica.
            requires_update = False
            reasons.append("titular generico: sin evento concreto => sin revision de tesis")
        requires_update = apply_recency_policy(requires_update, published_at, reasons)
        model_route = route_model(
            "deep_thesis" if requires_update else "news_triage",
            materiality_score=materiality,
            portfolio_weight=portfolio_weight,
        ).task

        return MaterialityAssessment(
            event_type=event_type,
            matched_event_types=matched_types,
            materiality_score=materiality,
            impact_direction=impact_direction,
            affected_assumptions=self._affected_assumptions(matched_types),
            requires_update=requires_update,
            portfolio_weight=portfolio_weight,
            source_tier=source_tier.key,
            source_trust_score=source_tier.trust_score,
            reasons=reasons,
            model_route=model_route,
            source_policy=source_tier.policy,
        )

    def portfolio_weight(self, db: Session, company: Company | None) -> float:
        if company is None:
            return 0.0
        snapshot = db.info.get(POSITIONS_SNAPSHOT_KEY)
        if snapshot is not None:
            positions = snapshot
        else:
            positions = list(db.scalars(select(Position)).all())
            if POSITIONS_SNAPSHOT_KEY in db.info:
                # Tanda de ingesta activa (la clave existe aunque valga
                # None): la primera lectura queda para las demas noticias.
                db.info[POSITIONS_SNAPSHOT_KEY] = positions
        # El peso es un cociente de importes: solo vale si todos están en la
        # misma divisa. Con una cartera en una sola divisa sirve el importe
        # nativo; si se mezclan (USD, EUR, JPY…) se usa el valor en divisa base
        # de cada posición. Antes se sumaban 2.000.000 JPY con 100.000 EUR como
        # si fueran la misma unidad y el peso de la acción japonesa salía 95 %.
        single_currency = len({position.currency for position in positions}) <= 1
        values: list[tuple[Position, Decimal]] = []
        for position in positions:
            if getattr(position, "valuation_hold_reason", None):
                # Valoracion suspendida: fuera del peso, como en Inicio.
                continue
            if single_currency:
                # Cociente en la misma unidad: sirve el nativo, pero el
                # cero nativo manda sobre un market_value viejo (con el
                # viejo, una posicion a cero pesaba y abria revisiones).
                native = position.market_value_native
                values.append(
                    (position, Decimal(native if native is not None else position.market_value))
                )
            else:
                # Regla unica: «eur» es la base y GBp/100 = GBP; la
                # igualdad estricta dejaba esas posiciones fuera del peso
                # mientras Inteligencia si las pesaba.
                value = position_base_value(position)
                if value is not None:
                    values.append((position, value))
            # Sin valor en base no hay forma honesta de sumarla: queda fuera.
        total_equity = sum((value for _, value in values), Decimal("0"))
        if total_equity <= 0:
            return 0.0
        company_value = sum(
            (value for position, value in values if position.company_id == company.id),
            Decimal("0"),
        )
        return float(company_value / total_equity)

    def _affected_assumptions(self, matched_types: list[str]) -> list[str]:
        assumptions: list[str] = []
        for event_type in matched_types:
            assumptions.extend(ASSUMPTIONS_BY_EVENT_TYPE.get(event_type, []))
        return sorted(set(assumptions))

    def _impact_direction(self, lower_text: str) -> str:
        # Palabra completa para lo inequívoco y frase con contexto para lo
        # ambiguo: "cut" no casa en "execute", "raise" no casa en "praise" y
        # "preorders fuertes" es positivo aunque el titular traiga ruido.
        positive = any(_has_term(lower_text, word) for word in POSITIVE_TERMS) or any(
            _has_phrase(lower_text, phrase) for phrase in POSITIVE_PATTERNS
        )
        negative_terms = [
            word
            for word in NEGATIVE_TERMS
            # La reanudación de cotización no es el halt: «Trade Resumption»
            # vuelve a neutral en vez de heredar el negativo de «halt».
            if not (word == "halt" and _has_resumption(lower_text))
            # Una caída que el autor considera excesiva no afirma deterioro.
            # Solo se suprime la señal de precio selloff, nunca fraude, recorte
            # de guidance ni otros hechos negativos del mismo texto.
            and not (word in {"selloff", "sell-off"} and _contested_selloff(lower_text))
        ]
        negative = any(_has_term(lower_text, word) for word in negative_terms) or any(
            _has_phrase(lower_text, phrase) for phrase in NEGATIVE_PATTERNS
        )
        if positive and negative:
            return "mixed"
        if positive:
            return "positive"
        if negative:
            return "negative"
        return "neutral"

    def _source_adjustment(self, source_tier: SourceTier) -> int:
        if source_tier.key in {"tier_1_regulatory", "tier_2_company"}:
            return 1
        if source_tier.key in {"tier_6_bootstrap", "tier_unknown"}:
            return -1
        return 0

    def _portfolio_adjustment(self, portfolio_weight: float) -> int:
        if portfolio_weight >= 0.15:
            return 2
        if portfolio_weight >= 0.05:
            return 1
        return 0
