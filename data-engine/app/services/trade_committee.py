"""Comité de 21 agentes que debate si se toma o no una operación simulada.

Referencia: el sistema de Nuria (@user_nuria) del 18-nov-2026, «Centinela», 21
agentes de IA que debaten entre sí si tomar una operación de trading. Aquí el
debate se aplica a una propuesta del libro de paper trading: la propuesta es la
operación, y el comité solo dictamina si se toma, no se toma o se espera.

Diseño (dos reglas que no se negocian):
- El LLM argumenta, el CÓDIGO cuenta. La decisión sale del recuento de votos y
  de umbrales fijos; el juez redacta el acta sobre esa decisión y no puede
  cambiarla. Así una salida creativa del modelo no puede convertir 7 votos en
  contra en un «tomar».
- Coste acotado: 20 agentes en 3 llamadas agrupadas (7/7/6) + 1 juez = 4
  llamadas como máximo, con el mismo control de presupuesto y de salida que el
  debate de tesis. Cada lote que falla degrada a voto determinista; nunca se
  propaga una excepción ni se inventa un voto.

Determinismo: los votos de reserva salen de los datos que el llamador pasa en
``TradeFacts`` (niveles, convicción, cotización, peso, señales). Un agente sin
dato se abstiene y lo dice: «sin datos en esta corrida», nunca un voto falso.
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from app.llm import LLMRequest, LLMResponse, Message, parse_json_response
from app.llm.base import LLMProvider
from app.services.budget import BudgetController, BudgetExceededError
from app.services.llm_output_guard import complete_guarded
from app.services.number_format import format_percent_es
from app.services.prompt_registry import get_prompt

#: Tope de llamadas LLM de un debate completo (20 votantes en 3 lotes + juez).
LLM_CALLS_PER_DEBATE = 4
#: Coste reservado antes de cada llamada, igual que el debate de tesis.
SPEND_PER_CALL_EUR = 0.02
#: Agentes por llamada: con más, el JSON se corta y el lote entero degrada.
AGENTS_PER_CALL = 7
#: Abajo de este número de votos no abstencionistas no hay quórum para decidir.
MIN_DECIDING_VOTES = 10

STANCES = ("favor", "contra", "abstencion")
DECISIONS = ("tomar", "no_tomar", "esperar")

_RASON_MAX = 220


@dataclass(frozen=True)
class CommitteeAgent:
    """Un agente del comité: nombre estable, mandato y qué dato mira."""

    name: str
    label_es: str
    label_en: str
    mandate_es: str
    kind: str = "voter"  # voter | judge


def agent_roster() -> list[CommitteeAgent]:
    """Los 21 agentes, en el orden en que hablan (el juez, el último)."""
    return [
        CommitteeAgent("fundamental", "Fundamental", "Fundamentals",
                       "Calidad del negocio y tendencia de márgenes e ingresos."),
        CommitteeAgent("valoracion", "Valoración", "Valuation",
                       "Si el precio ya descuenta el caso bueno; margen de seguridad."),
        CommitteeAgent("tecnico", "Técnico", "Technical",
                       "Tendencia y estructura de precio del valor."),
        CommitteeAgent("momento", "Momento", "Momentum",
                       "Señal de momento y nivel DCA: comprar fuerza o debilidad."),
        CommitteeAgent("riesgo", "Riesgo", "Risk",
                       "Distancia al stop y volatilidad asumida."),
        CommitteeAgent("asimetria", "Asimetría", "Asymmetry",
                       "Relación beneficio/riesgo entre objetivo y stop."),
        CommitteeAgent("liquidez", "Liquidez", "Liquidity",
                       "Que haya precio fresco y ejecutable."),
        CommitteeAgent("macro", "Macro", "Macro",
                       "Régimen macro y tipos: viento a favor o en contra."),
        CommitteeAgent("sector", "Sector", "Sector",
                       "Fuerza relativa del sector frente al mercado."),
        CommitteeAgent("noticias", "Noticias", "News",
                       "Materialidad de las noticias recientes."),
        CommitteeAgent("catalizadores", "Catalizadores", "Catalysts",
                       "Eventos próximos (resultados, juntas) que puedan romper el plan."),
        CommitteeAgent("consenso", "Consenso", "Consensus",
                       "Distancia al precio objetivo de los analistas."),
        CommitteeAgent("cartera", "Cartera", "Portfolio",
                       "Peso del valor en la cartera y concentración."),
        CommitteeAgent("correlacion", "Correlación", "Correlation",
                       "Si la operación añade diversificación o duplica riesgo."),
        CommitteeAgent("fiscal", "Fiscal", "Tax",
                       "Coste fiscal de mover la posición."),
        CommitteeAgent("dividendos", "Dividendos", "Dividends",
                       "Renta por dividendo y fechas de descuento."),
        CommitteeAgent("divisa", "Divisa", "FX",
                       "Riesgo de tipo de cambio en la moneda del valor."),
        CommitteeAgent("tesis", "Tesis", "Thesis",
                       "Si la operación es coherente con la tesis vigente y tiene ancla."),
        CommitteeAgent("abogado_del_diablo", "Abogado del diablo", "Devil's advocate",
                       "Qué tendría que creerse para que salga y qué la falsaría."),
        CommitteeAgent("disciplina", "Disciplina", "Discipline",
                       "Si el plan está completo: stop, objetivo, horizonte y convicción."),
        CommitteeAgent("juez", "Juez", "Judge",
                       "No vota: redacta el acta sobre el recuento del código.", kind="judge"),
    ]


def voters() -> list[CommitteeAgent]:
    return [a for a in agent_roster() if a.kind == "voter"]


@dataclass(frozen=True)
class TradeFacts:
    """Todo lo que el comité puede mirar. Un campo a None es un dato que NO hay.

    Lo rellena el llamador con lo que ya tiene la app (propuesta, cotización,
    cartera); nunca se inventa aquí un valor para que un agente opine.
    """

    ticker: str
    direction: str  # long | short
    horizon: str  # short | five_years
    entry: Decimal
    stop: Decimal
    target: Decimal
    conviction: Decimal
    thesis_excerpt: str = ""
    quote: Decimal | None = None
    quote_age_h: float | None = None
    portfolio_weight_pct: float | None = None
    dca_level: float | None = None
    news_materiality: int | None = None
    analyst_gap_pct: float | None = None
    earnings_in_days: int | None = None
    beta: float | None = None
    tax_pct: float | None = None
    dividend_yield_pct: float | None = None
    sector_rel_pct: float | None = None

    # --- derivados (aritmética del plan, no datos nuevos) ---
    @property
    def risk_pct(self) -> float | None:
        return _pct(self.entry, self.stop)

    @property
    def reward_pct(self) -> float | None:
        return _pct(self.entry, self.target)

    @property
    def reward_risk(self) -> float | None:
        risk, reward = self.risk_pct, self.reward_pct
        if risk is None or reward is None or risk == 0:
            return None
        return reward / risk

    def payload(self) -> dict[str, Any]:
        """Lo que ve el LLM: solo estos hechos, con None para lo que falta."""
        return {
            "ticker": self.ticker,
            "direccion": self.direction,
            "horizonte": self.horizon,
            "entrada": str(self.entry),
            "stop": str(self.stop),
            "objetivo": str(self.target),
            "conviccion": str(self.conviction),
            "riesgo_pct": _round(self.risk_pct),
            "beneficio_pct": _round(self.reward_pct),
            "beneficio_riesgo": _round(self.reward_risk),
            "cotizacion": str(self.quote) if self.quote is not None else None,
            "antiguedad_cotizacion_h": _round(self.quote_age_h),
            "peso_cartera_pct": _round(self.portfolio_weight_pct),
            "nivel_dca": _round(self.dca_level),
            "materialidad_noticias": self.news_materiality,
            "distancia_objetivo_analistas_pct": _round(self.analyst_gap_pct),
            "resultados_en_dias": self.earnings_in_days,
            "beta": _round(self.beta),
            "fiscal_pct": _round(self.tax_pct),
            "rentabilidad_dividendo_pct": _round(self.dividend_yield_pct),
            "sector_vs_mercado_pct": _round(self.sector_rel_pct),
            "tesis_vigente": (self.thesis_excerpt or "").strip()[:1200] or None,
        }


def _pct(base: Decimal, other: Decimal) -> float | None:
    try:
        base_d = Decimal(str(base))
        other_d = Decimal(str(other))
        if not base_d.is_finite() or not other_d.is_finite() or base_d == 0:
            return None
        return abs(float((other_d - base_d) / base_d)) * 100.0
    except (InvalidOperation, TypeError, ValueError):
        return None


def _num_es(value: float, digits: int = 2) -> str:
    """Número con coma decimal («2,50»), como el resto de textos visibles."""
    return f"{value:.{digits}f}".replace(".", ",")


def _pct_es(value: float, digits: int = 1) -> str:
    """Porcentaje ya calculado en puntos (4.0 -> «4,0 %») con el formateador del repo."""
    return format_percent_es(value / 100.0, digits) or f"{value:.{digits}f} %"


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


@dataclass(frozen=True)
class Vote:
    agent: str
    stance: str
    reason: str
    confidence: float = 0.5
    source: str = "llm"  # llm | determinista

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "stance": self.stance,
            "reason": self.reason,
            "confidence": self.confidence,
            "source": self.source,
        }


def _v(stance: str, reason: str, confidence: float = 0.5) -> Vote:
    return Vote(agent="", stance=stance, reason=reason, confidence=confidence, source="determinista")


def deterministic_vote(agent: CommitteeAgent, facts: TradeFacts) -> Vote:
    """Voto de reserva: solo con datos presentes; si falta el dato, se abstiene.

    Es el suelo del comité: si el LLM no está, el acta sigue siendo honesta y
    auditable en vez de inventada.
    """
    long_side = facts.direction == "long"
    risk, rr = facts.risk_pct, facts.reward_risk
    verdict: Vote | None = None

    if agent.name == "riesgo":
        if risk is None:
            verdict = _v("abstencion", "Sin niveles de stop utilizables.")
        elif risk > 8:
            verdict = _v("contra", f"El stop queda a {_pct_es(risk)} de la entrada: demasiado castigo por ruido.", 0.6)
        elif risk <= 5:
            verdict = _v("favor", f"El stop queda a {_pct_es(risk)}: riesgo acotado y medible.", 0.6)
        else:
            verdict = _v("abstencion", f"Stop a {_pct_es(risk)}: en la banda gris del 5-8 %.", 0.3)
    elif agent.name == "asimetria":
        if rr is None:
            verdict = _v("abstencion", "Sin niveles para calcular beneficio/riesgo.")
        elif rr >= 2:
            verdict = _v("favor", f"Beneficio/riesgo {_num_es(rr)}: el plan paga el doble de lo que arriesga.", 0.7)
        elif rr < 1.5:
            verdict = _v("contra", f"Beneficio/riesgo {_num_es(rr)}: no compensa el riesgo asumido.", 0.7)
        else:
            verdict = _v("abstencion", f"Beneficio/riesgo {_num_es(rr)}: justo en el límite.", 0.3)
    elif agent.name == "disciplina":
        if facts.conviction < Decimal("0.4"):
            verdict = _v("contra", f"Convicción {_num_es(float(facts.conviction))}: por debajo de 0,40 no se abre nada.", 0.6)
        elif facts.conviction >= Decimal("0.6") and rr is not None and rr >= 1.5:
            verdict = _v("favor", "Plan completo y convicción suficiente para ejecutar.", 0.6)
        else:
            verdict = _v("abstencion", "Plan incompleto o convicción media: no basta para decidir.", 0.3)
    elif agent.name == "liquidez":
        if facts.quote_age_h is None:
            verdict = _v("abstencion", "Sin cotización con fecha en esta corrida.")
        elif facts.quote_age_h > 24:
            verdict = _v("contra", f"Última cotización de hace {facts.quote_age_h:.0f} h: no se opera a ciegas.", 0.7)
        else:
            verdict = _v("favor", "Hay cotización fresca para anclar los niveles.", 0.5)
    elif agent.name == "cartera":
        if facts.portfolio_weight_pct is None:
            verdict = _v("abstencion", "Sin posición ni peso conocido en cartera.")
        elif facts.portfolio_weight_pct > 20:
            verdict = _v("contra", f"Ya pesa {_pct_es(facts.portfolio_weight_pct)}: más concentración no.", 0.7)
        else:
            verdict = _v("favor", f"Peso actual {_pct_es(facts.portfolio_weight_pct)}: queda sitio.", 0.5)
    elif agent.name == "momento":
        if facts.dca_level is None:
            verdict = _v("abstencion", "Sin señal de momento/DCA para este valor.")
        elif long_side and facts.dca_level >= 3:
            verdict = _v("favor", f"Nivel DCA {facts.dca_level:g}X: zona de compra.", 0.5)
        elif long_side and facts.dca_level <= 1:
            verdict = _v("contra", f"Nivel DCA {facts.dca_level:g}X: el momento está en contra.", 0.5)
        else:
            verdict = _v("abstencion", f"Nivel DCA {facts.dca_level:g}X: sin señal clara.", 0.3)
    elif agent.name == "noticias":
        if facts.news_materiality is None:
            verdict = _v("abstencion", "Sin noticias materiales evaluadas.")
        elif facts.news_materiality >= 3:
            verdict = _v("contra", "Hay noticias materiales recientes: el plan puede quedar viejo en horas.", 0.5)
        else:
            verdict = _v("favor", "Sin noticias materiales que cambien la tesis.", 0.4)
    elif agent.name == "catalizadores":
        if facts.earnings_in_days is None:
            verdict = _v("abstencion", "Sin fecha de resultados conocida.")
        elif 0 <= facts.earnings_in_days <= 5:
            verdict = _v("contra", f"Resultados en {facts.earnings_in_days} días: no se abre justo antes.", 0.6)
        else:
            verdict = _v("favor", "Sin resultados inminentes en el calendario.", 0.4)
    elif agent.name == "consenso":
        gap = facts.analyst_gap_pct
        if gap is None:
            verdict = _v("abstencion", "Sin precio objetivo de analistas.")
        elif long_side and gap > 10:
            verdict = _v("favor", f"El consenso ve un {_pct_es(gap)} de recorrido.", 0.4)
        elif long_side and gap < -10:
            verdict = _v("contra", f"El consenso ve el precio un {_pct_es(abs(gap))} por encima de su objetivo.", 0.4)
        else:
            verdict = _v("abstencion", "Consenso sin recorrido claro.", 0.3)
    elif agent.name == "fiscal":
        if facts.tax_pct is None:
            verdict = _v("abstencion", "Sin estimación fiscal para este movimiento.")
        elif facts.tax_pct > 20:
            verdict = _v("contra", f"El movimiento cuesta un {_pct_es(facts.tax_pct)} en impuestos.", 0.5)
        else:
            verdict = _v("favor", f"Coste fiscal contenido ({_pct_es(facts.tax_pct)}).", 0.4)
    elif agent.name == "dividendos":
        if facts.dividend_yield_pct is None:
            verdict = _v("abstencion", "Sin dividendo declarado.")
        elif facts.dividend_yield_pct >= 2:
            verdict = _v("favor", f"Renta del {_pct_es(facts.dividend_yield_pct)} mientras se mantiene.", 0.4)
        else:
            verdict = _v("abstencion", "Dividendo irrelevante para la decisión.", 0.2)
    elif agent.name == "sector":
        if facts.sector_rel_pct is None:
            verdict = _v("abstencion", "Sin fuerza relativa del sector.")
        elif facts.sector_rel_pct >= 0:
            verdict = _v("favor", "El sector va por delante del mercado.", 0.4)
        else:
            verdict = _v("contra", "El sector va por detrás del mercado.", 0.4)
    elif agent.name == "divisa":
        if facts.beta is None:
            verdict = _v("abstencion", "Sin beta ni exposición a divisa declarada.")
        elif facts.beta > 1.5:
            verdict = _v("contra", f"Beta {facts.beta:g}: la posición amplifica el mercado.", 0.4)
        else:
            verdict = _v("favor", f"Beta {facts.beta:g}: sensibilidad contenida.", 0.4)
    elif agent.name == "tesis":
        if not (facts.thesis_excerpt or "").strip():
            verdict = _v("contra", "No hay tesis vigente publicable: la operación va sin ancla.", 0.6)
        else:
            verdict = _v("favor", "La operación se apoya en la tesis vigente de la empresa.", 0.5)
    elif agent.name == "abogado_del_diablo":
        if rr is None:
            verdict = _v("abstencion", "Sin niveles no hay nada que falsar.")
        elif rr < 2:
            verdict = _v("contra", "Con este beneficio/riesgo, que el precio se mueva en contra una vez ya anula el plan.", 0.5)
        else:
            verdict = _v("abstencion", "El plan aguanta una primera vuelta en contra; falta el dato que lo falsaría.", 0.3)

    if verdict is None:
        return Vote(agent=agent.name, stance="abstencion",
                    reason="Sin datos en esta corrida: no opina.", confidence=0.0, source="determinista")
    return Vote(agent=agent.name, stance=verdict.stance, reason=verdict.reason,
                confidence=verdict.confidence, source="determinista")


def tally(votes: list[Vote]) -> dict[str, Any]:
    favor = sum(v.stance == "favor" for v in votes)
    contra = sum(v.stance == "contra" for v in votes)
    abstain = sum(v.stance == "abstencion" for v in votes)
    deciding = favor + contra
    ratio = (favor / deciding) if deciding else None
    return {"favor": favor, "contra": contra, "abstencion": abstain, "deciding": deciding, "favor_ratio": ratio}


def decide(votes: list[Vote]) -> tuple[str, str]:
    """Decisión por umbrales fijos sobre el recuento. Devuelve (decisión, motivo)."""
    counts = tally(votes)
    by_agent = {v.agent: v for v in votes}
    veto = by_agent.get("abogado_del_diablo")
    risk = by_agent.get("riesgo")
    if veto and risk and veto.stance == "contra" and risk.stance == "contra":
        return "no_tomar", "Veto: riesgo y abogado del diablo votan en contra."
    if counts["deciding"] < MIN_DECIDING_VOTES:
        return "esperar", f"Solo {counts['deciding']} agentes con datos: sin quórum para decidir."
    ratio = counts["favor_ratio"] or 0.0
    if ratio >= 0.6:
        return "tomar", f"{counts['favor']} a favor frente a {counts['contra']} en contra."
    if ratio <= 0.4:
        return "no_tomar", f"{counts['contra']} en contra frente a {counts['favor']} a favor."
    return "esperar", f"Comité dividido ({counts['favor']} a favor, {counts['contra']} en contra): esperar."


def _batches(agents: list[CommitteeAgent], size: int = AGENTS_PER_CALL) -> list[list[CommitteeAgent]]:
    return [agents[i:i + size] for i in range(0, len(agents), size)]


def _votes_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "votos": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "agente": {"type": "string"},
                        "postura": {"type": "string", "enum": list(STANCES)},
                        "confianza": {"type": "number"},
                        "razon": {"type": "string"},
                    },
                    "required": ["agente", "postura", "razon"],
                },
            }
        },
        "required": ["votos"],
    }


def parse_votes(raw: Any, expected: list[CommitteeAgent]) -> dict[str, Vote]:
    """Votos válidos del lote: nombre pedido, postura conocida y razón con texto.

    Lo que no cumple se descarta (ese agente cae a su voto determinista): un
    voto con nombre inventado o postura rara no entra en el recuento.
    """
    valid: dict[str, Vote] = {}
    if not isinstance(raw, dict):
        return valid
    items = raw.get("votos")
    if not isinstance(items, list):
        return valid
    names = {a.name for a in expected}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("agente", "")).strip()
        stance = str(item.get("postura", "")).strip().lower()
        reason = str(item.get("razon", "")).strip()
        if name not in names or name in valid or stance not in STANCES or not reason:
            continue
        confidence = item.get("confianza")
        try:
            confidence_f = max(0.0, min(1.0, float(confidence)))
        except (TypeError, ValueError):
            confidence_f = 0.5
        valid[name] = Vote(agent=name, stance=stance, reason=reason[:_RASON_MAX],
                           confidence=confidence_f, source="llm")
    return valid


def _resolve_provider(provider: LLMProvider | None) -> LLMProvider:
    if provider is not None:
        return provider
    from app.llm.adapters import DisabledProvider
    from app.llm.free_interactive import create_free_interactive_provider

    try:
        return create_free_interactive_provider()
    except Exception:  # noqa: BLE001 - sin cadena: degradar, no lanzar
        return DisabledProvider("committee_chain_unavailable")


def _prompt(name: str):
    return get_prompt(name, allow_remote=False)


async def _ask_votes(
    provider: LLMProvider,
    facts: TradeFacts,
    agents: list[CommitteeAgent],
    *,
    db: Any | None,
    calls: list[int],
) -> dict[str, Vote]:
    prompt = _prompt("trade_committee_round")
    payload = {
        "operacion": facts.payload(),
        "agentes": [{"agente": a.name, "mandato": a.mandate_es} for a in agents],
    }
    budget = BudgetController() if db is not None else None
    if calls[0] >= LLM_CALLS_PER_DEBATE:
        raise BudgetExceededError("committee call budget exhausted")
    if budget is not None and not budget.can_spend(db, SPEND_PER_CALL_EUR):
        raise BudgetExceededError("LLM budget exhausted")
    request = LLMRequest(
        messages=[Message("system", prompt.text), Message("user", json.dumps(payload, ensure_ascii=False))],
        task=prompt.task,
        temperature=0.2,
        max_tokens=900,
    )

    def _before_retry() -> None:
        # El reintento del control de salida es otra llamada real: si ya no
        # cabe en el tope del debate o el tenant se quedó sin presupuesto, el
        # lote degrada en vez de gastar una llamada más.
        if calls[0] >= LLM_CALLS_PER_DEBATE:
            raise BudgetExceededError("committee call budget exhausted")
        if budget is not None and db is not None and not budget.can_spend(db, SPEND_PER_CALL_EUR):
            raise BudgetExceededError("LLM budget exhausted")


    def _tally(resp: LLMResponse) -> None:
        calls[0] += 1
        if budget is not None and db is not None:
            usage = resp.usage
            model = getattr(resp, "model", None) or "unknown"
            budget.record(db, model, "trade_committee.votes",
                          budget.estimate_cost_eur(model, usage.input_tokens, usage.output_tokens),
                          usage.total_tokens)

    guarded = await complete_guarded(
        provider, request, source="trade_committee.votes", on_response=_tally, before_retry=_before_retry
    )
    text = (guarded.response.text or "").strip()
    if not text:
        raise ValueError("empty LLM response")
    return parse_votes(parse_json_response(text), agents)


async def _ask_acta(
    provider: LLMProvider,
    facts: TradeFacts,
    votes: list[Vote],
    decision: str,
    reason: str,
    *,
    db: Any | None,
    calls: list[int],
) -> str:
    prompt = _prompt("trade_committee_judge")
    payload = {
        "operacion": facts.payload(),
        "votos": [v.as_dict() for v in votes],
        "recuento": tally(votes),
        "decision_del_codigo": decision,
        "motivo_del_codigo": reason,
    }
    budget = BudgetController() if db is not None else None
    if calls[0] >= LLM_CALLS_PER_DEBATE:
        raise BudgetExceededError("committee call budget exhausted")
    if budget is not None and not budget.can_spend(db, SPEND_PER_CALL_EUR):
        raise BudgetExceededError("LLM budget exhausted")
    request = LLMRequest(
        messages=[Message("system", prompt.text), Message("user", json.dumps(payload, ensure_ascii=False))],
        task=prompt.task,
        temperature=0.2,
        max_tokens=600,
    )

    def _before_retry() -> None:
        # El reintento del control de salida es otra llamada real: si ya no
        # cabe en el tope del debate o el tenant se quedó sin presupuesto, el
        # lote degrada en vez de gastar una llamada más.
        if calls[0] >= LLM_CALLS_PER_DEBATE:
            raise BudgetExceededError("committee call budget exhausted")
        if budget is not None and db is not None and not budget.can_spend(db, SPEND_PER_CALL_EUR):
            raise BudgetExceededError("LLM budget exhausted")


    def _tally(resp: LLMResponse) -> None:
        calls[0] += 1
        if budget is not None and db is not None:
            usage = resp.usage
            model = getattr(resp, "model", None) or "unknown"
            budget.record(db, model, "trade_committee.acta",
                          budget.estimate_cost_eur(model, usage.input_tokens, usage.output_tokens),
                          usage.total_tokens)

    guarded = await complete_guarded(
        provider, request, source="trade_committee.acta", on_response=_tally, before_retry=_before_retry
    )
    text = (guarded.response.text or "").strip()
    if not text:
        raise ValueError("empty LLM response")
    return text


def _acta_fallback(facts: TradeFacts, votes: list[Vote], decision: str, reason: str) -> str:
    """Acta sin LLM: la decisión y los votos que la sostienen, sin adornos."""
    counts = tally(votes)
    against = [v.reason for v in votes if v.stance == "contra"][:3]
    label = {"tomar": "tomar la operación", "no_tomar": "no tomar la operación", "esperar": "esperar"}[decision]
    parts = [
        f"El comité de {len(votes)} agentes recomienda {label} en {facts.ticker}.",
        f"Recuento: {counts['favor']} a favor, {counts['contra']} en contra, {counts['abstencion']} abstenciones. {reason}",
    ]
    if against:
        parts.append("En contra: " + " ".join(against))
    return " ".join(parts)


async def debate_trade(
    facts: TradeFacts,
    *,
    provider: LLMProvider | None = None,
    db: Any | None = None,
    timeout_s: float = 90.0,
) -> dict[str, Any]:
    """Debate completo del comité sobre una operación. Nunca lanza excepción.

    Devuelve ``{ticker, votes, tally, decision, decision_reason, acta, llm_calls,
    degraded, agents, model}``. Los votos LLM que falten se completan con el
    voto determinista del agente, y ``degraded`` lo dice.
    """
    llm = _resolve_provider(provider)
    calls = [0]
    degraded = False
    acta: str | None = None
    model: str | None = None

    async def _round_one() -> dict[str, Vote]:
        nonlocal degraded
        groups = _batches(voters())
        results = await asyncio.gather(
            *(_ask_votes(llm, facts, group, db=db, calls=calls) for group in groups),
            return_exceptions=True,
        )
        merged: dict[str, Vote] = {}
        for group, outcome in zip(groups, results, strict=True):
            if isinstance(outcome, BaseException):
                degraded = True
                continue
            merged.update(outcome)
        return merged

    try:
        merged = await asyncio.wait_for(_round_one(), timeout=timeout_s)
    except (TimeoutError, BudgetExceededError, Exception):  # noqa: BLE001 - el comité degrada, no rompe
        merged = {}
        degraded = True

    votes: list[Vote] = []
    for agent in voters():
        vote = merged.get(agent.name)
        if vote is None:
            vote = deterministic_vote(agent, facts)
            degraded = degraded or vote.source == "determinista" and vote.confidence > 0
        votes.append(vote)

    decision, reason = decide(votes)
    try:
        acta = await asyncio.wait_for(
            _ask_acta(llm, facts, votes, decision, reason, db=db, calls=calls), timeout=timeout_s
        )
    except (TimeoutError, BudgetExceededError, Exception):  # noqa: BLE001 - acta plantilla
        degraded = True
        acta = None

    if not acta:
        acta = _acta_fallback(facts, votes, decision, reason)
        degraded = True
    else:
        model = getattr(llm, "name", None)

    return {
        "ticker": facts.ticker,
        "votes": [v.as_dict() for v in votes],
        "tally": tally(votes),
        "decision": decision,
        "decision_reason": reason,
        "acta": acta,
        "llm_calls": calls[0],
        "degraded": degraded,
        "agents": len(votes),
        "model": model,
    }


_LABEL_RE = re.compile(r"^[a-z_]+$")


def validate_roster() -> None:
    """Contrato del comité: 21 agentes, nombres únicos y etiquetas en minúsculas."""
    roster = agent_roster()
    if len(roster) != 21:
        raise AssertionError(f"el comité debe tener 21 agentes, tiene {len(roster)}")
    names = [a.name for a in roster]
    if len(set(names)) != len(names):
        raise AssertionError("nombres de agente duplicados")
    if sum(a.kind == "judge" for a in roster) != 1:
        raise AssertionError("el comité necesita exactamente un juez")
    for agent in roster:
        if not _LABEL_RE.match(agent.name):
            raise AssertionError(f"nombre de agente no normalizado: {agent.name}")
