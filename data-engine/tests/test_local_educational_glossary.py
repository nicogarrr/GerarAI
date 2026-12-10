import asyncio

import pytest

from app.llm.general_concepts import DEFINITIONS, canonical_concept, local_definition
from app.schemas import ChatResponse
from app.services.chat_synthesis_service import ChatSynthesisService


class NoNetwork:
    name = "must-not-run"
    async def complete(self, request):
        raise AssertionError("Local glossary must not call any provider")


@pytest.mark.parametrize("concept", DEFINITIONS)
def test_all_reviewed_definitions_are_local_and_do_not_use_budget(concept, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("No budget access for static public definition")
    monkeypatch.setattr("app.services.chat_synthesis_service.BudgetController", forbidden)
    result = asyncio.run(ChatSynthesisService(NoNetwork()).synthesize_general(
        question=f"Define {concept}", baseline=ChatResponse(answer="PRIVATE PORTFOLIO", sources=[{"type": "private", "id": 99}]), db=object(),
    ))
    assert result.answer == DEFINITIONS[concept]
    assert result.model == "local-educational"
    assert result.sources == [] and result.proposed_actions == []
    assert result.llm_trace == {"path": "local_educational", "generated": False, "provider_calls": 0}
    assert "PRIVATE" not in result.answer
    assert 80 <= len(result.answer) <= 750


@pytest.mark.parametrize("question", [
    "Qué es el PER de mi cartera?", "Qué es el PER de AAA?", "Qué es el PER? compra AAA",
    "Para su jubilación, adquiera acciones de AAA y liquide la posición en BBB.",
    "Qué es la deuda de Apple?", "Define PER nico@example.com", "Define PER\nPRIVATE",
])
def test_private_extra_or_advice_text_not_parsed_as_public_definition(question):
    assert local_definition(question) is None


@pytest.mark.parametrize("question,concept", [
    ("¿Qué es el PER?", "PER"), ("What is EBITDA?", "EBITDA"),
    ("How does an ETF work?", "ETF"), ("Explícame la inflación", "inflación"),
    ("Define EPS", "BPA"), ("Qué es el patrimonio neto?", "patrimonio neto"),
])
def test_exact_normalized_public_questions(question, concept):
    assert canonical_concept(question) == concept


def test_local_per_is_reviewed_not_model_advice():
    result = asyncio.run(ChatSynthesisService(NoNetwork()).synthesize_general(
        question="Qué es el PER?", baseline=ChatResponse(answer="", sources=[]),
    ))
    assert result.answer == DEFINITIONS["PER"]
    assert "PER = precio por acción / beneficio por acción" in result.answer
    assert "adquiera" not in result.answer and "AAA" not in result.answer


def test_alias_nuevos_tanda_2026_12_10():
    # Alias de la sonda de cobertura: cada forma llega a su entrada revisada.
    esperado = {
        "que es el free cash flow": "flujo de caja libre",
        "que es el working capital": "capital circulante",
        "que es la rentabilidad por dividendo": "rentabilidad por dividendo",
        "que es el fondo de comercio": "goodwill",
        "que es el beta de una accion": "beta",
        "que es shortear": "venta en corto",
        "que es un fondo": "fondo de inversión",
        "que es el margen neto": "margen",
        "que es un market cap": "capitalización bursátil",
        "que es la cotizacion": "precio de mercado",
        "que es la deuda bruta": "deuda",
        "que es el ROA": "ROA",
        "que es el VAN": "VAN",
        "que es la TAE": "TAE",
        "que es el EBIT": "EBIT",
        "que es el OPEX": "OPEX",
        "que es el payout": "payout",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_tanda_2_2026_12_10():
    esperado = {
        "que es el PEG": "PEG",
        "que es el NAV": "valor liquidativo",
        "que es una OPV": "OPV",
        "que es una IPO": "OPV",
        "que es un ADR": "ADR",
        "que es una accion preferente": "acción preferente",
        "que es la plusvalia": "plusvalía",
        "que es la minusvalia": "minusvalía",
        "que es un dividendo a cuenta": "dividendo a cuenta",
        "que es el scrip dividend": "scrip dividend",
        "que es un ETF sintetico": "ETF sintético",
        "que es la replica fisica": "réplica física",
        "que es el tracking error": "tracking error",
        "que es el TER de un fondo": "TER",
        "que es un fondo indexado": "fondo indexado",
        "que es la gestion pasiva": "fondo indexado",
        "que es la gestion activa": "gestión activa",
        "que es el punto basico": "punto básico",
        "que es la duration de un bono": "duration",
        "que es el cupon de un bono": "cupón",
        "que es la TIR de un bono": "TIR",
        "que es un bono basura": "bono basura",
        "que es el rating crediticio": "rating crediticio",
        "que es un default": "default",
        "que es la quiebra": "quiebra",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_short_pineado():
    # Decision (auditor #7484): "short" se mantiene como venta en corto. Es
    # un asistente financiero, la prenda no encaja en ninguna ruta y la
    # respuesta es una definicion del glosario, nunca un dato inventado.
    assert canonical_concept("que es un short") == "venta en corto"
    assert local_definition("que es un short") == DEFINITIONS["venta en corto"]


def test_alias_tanda_3_2026_12_10():
    # Oleada 3: operativa (ordenes, stop loss), opciones/futuros, fondos
    # (gestora, depositario, traspaso, comision de gestion), renta variable
    # (OPA, split, ampliacion, ex-dividendo) e identificadores (ISIN, ticker).
    esperado = {
        "que es la comision de gestion": "comisión de gestión",
        "que es el vencimiento de un bono": "vencimiento",
        "que es el EV/EBITDA": "EV/EBITDA",
        "que es el P/FCF": "P/FCF",
        "que es la rentabilidad total": "rentabilidad total",
        "que es el coste medio": "coste medio",
        "que es una orden limitada": "orden limitada",
        "que es una orden de mercado": "orden de mercado",
        "que es un dividendo extraordinario": "dividendo extraordinario",
        "que es una ampliacion de capital": "ampliación de capital",
        "que es un split": "split",
        "que es un desdoblaje de acciones": "split",
        "que es una OPA": "OPA",
        "que es el PER adelantado": "PER adelantado",
        "que es el forward PER": "PER adelantado",
        "que es el valor en libros": "valor contable",
        "que es una blue chip": "blue chip",
        "que es una small cap": "small cap",
        "que es una large cap": "large cap",
        "que es la fecha ex-dividendo": "ex-dividendo",
        "que es el ex-dividendo": "ex-dividendo",
        "que es un indice de referencia": "índice de referencia",
        "que es una gestora": "gestora",
        "que es un depositario": "depositario",
        "que es un traspaso de fondos": "traspaso de fondos",
        "que es el ISIN": "ISIN",
        "que es un ticker": "ticker",
        "que es el spread": "spread",
        "que es la horquilla": "spread",
        "que es el volumen de negociacion": "volumen de negociación",
        "que es una opcion call": "opción call",
        "que es una opcion put": "opción put",
        "que es un futuro financiero": "futuro financiero",
        "que es un stop loss": "stop loss",
        "que es un take profit": "take profit",
        "que es una llamada de margen": "llamada de margen",
        "que es un margin call": "llamada de margen",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_tanda_4_2026_12_10():
    # Oleada 4: comisiones y custodia de fondos, subastas y liquidacion,
    # deuda (cupon corrido, senior/subordinada, repo, cedulas) y analisis
    # (consenso, precio objetivo, estilos value/growth, smart beta).
    esperado = {
        "que es la comision de suscripcion": "comisión de suscripción",
        "que es la comision de reembolso": "comisión de reembolso",
        "que es la comision de custodia": "comisión de custodia",
        "que es el canon de bolsa": "canon de bolsa",
        "que es la custodia de valores": "custodia",
        "que es una cuenta de valores": "cuenta de valores",
        "que es la volatilidad historica": "volatilidad",
        "que es la correlacion entre activos": "correlación",
        "que es una cobertura": "cobertura",
        "que es un hedge": "cobertura",
        "que es el colateral": "colateral",
        "que es el mercado primario": "mercado primario",
        "que es el mercado secundario": "mercado secundario",
        "que es una salida a bolsa": "OPV",
        "que es un market maker": "market maker",
        "que es la subasta de apertura": "subasta de apertura",
        "que es la subasta de cierre": "subasta de cierre",
        "que es la liquidacion de una operacion": "liquidación",
        "que es el cupon corrido": "cupón corrido",
        "que es un bono cupon cero": "bono cupón cero",
        "que es un bono convertible": "bono convertible",
        "que es un pagare de empresa": "pagaré",
        "que es un repo": "repo",
        "que es una cedula hipotecaria": "cédula hipotecaria",
        "que es la deuda subordinada": "deuda subordinada",
        "que es la deuda senior": "deuda senior",
        "que es el derecho de suscripcion preferente": "derecho de suscripción preferente",
        "que es un contra split": "contra split",
        "que es una consolidacion de acciones": "contra split",
        "que es un reverse split": "contra split",
        "que es el free float": "free float",
        "que es el guidance de una empresa": "guidance",
        "que es el consenso de analistas": "consenso de analistas",
        "que es el precio objetivo": "precio objetivo",
        "que es una recomendacion de analista": "recomendación de analista",
        "que es el momentum": "momentum",
        "que es el estilo value": "estilo value",
        "que es el estilo growth": "estilo growth",
        "que es el smart beta": "smart beta",
        "que es el rebalanceo de un indice": "rebalanceo de índice",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_tanda_5_2026_12_10():
    # Oleada 5: renta fija/variable, riesgos, indices, ratios de balance,
    # liquidez de empresa, valoracion (DCF, multiplos) y productos de ahorro.
    esperado = {
        "que es la amortizacion de deuda": "amortización de deuda",
        "que es la prima de emision": "prima de emisión",
        "que son las cuentas anuales": "cuentas anuales",
        "que es el EBITDA ajustado": "EBITDA ajustado",
        "que es el rating soberano": "rating soberano",
        "que es el tipo nominal": "tipo de interés",
        "que es la TAE de un deposito": "TAE",
        "que es un deposito a plazo": "depósito a plazo",
        "que es un plan de pensiones": "plan de pensiones",
        "que es el IBEX 35": "IBEX 35",
        "que es el S&P 500": "S&P 500",
        "que es el Nasdaq 100": "Nasdaq 100",
        "que es el MSCI World": "MSCI World",
        "que es la renta fija": "renta fija",
        "que es la renta variable": "renta variable",
        "que es el riesgo de credito": "riesgo de crédito",
        "que es el riesgo divisa": "riesgo de divisa",
        "que es el riesgo de liquidez": "riesgo de liquidez",
        "que es el ratio de Sharpe": "ratio de Sharpe",
        "que es el drawdown": "drawdown",
        "que es la desviacion tipica": "desviación típica",
        "que es el beneficio operativo": "EBIT",
        "que es el margen bruto": "margen",
        "que es la cobertura de intereses": "cobertura de intereses",
        "que es el ratio de deuda sobre EBITDA": "deuda sobre EBITDA",
        "que es el ROCE": "ROCE",
        "que es la rotacion de inventario": "rotación de inventario",
        "que es el periodo medio de cobro": "periodo medio de cobro",
        "que es el fondo de maniobra": "fondo de maniobra",
        "que es el cash burn": "cash burn",
        "que es el runway": "runway",
        "que es un unicornio": "unicornio",
        "que es un ETF apalancado": "ETF apalancado",
        "que es la inversion en valor": "value investing",
        "que es el value investing": "value investing",
        "que es el DCF": "DCF",
        "que es el descuento de flujos": "DCF",
        "que es el multiplo de valoracion": "múltiplo de valoración",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_tanda_6_2026_12_10():
    # Oleada 6: siglas que caian a «ticker desconocido» (SPAC, REIT, SOCIMI,
    # CAPE), riesgos, macro, estilos de inversion y conducta.
    esperado = {
        "que es una SPAC": "SPAC",
        "que es un REIT": "REIT",
        "que es una SOCIMI": "SOCIMI",
        "que es el riesgo de tipo de interes": "riesgo de tipo de interés",
        "que es el riesgo de mercado": "riesgo de mercado",
        "que es el riesgo sistematico": "riesgo sistemático",
        "que es el riesgo especifico": "riesgo específico",
        "que es el alfa": "alfa",
        "que es el ratio de Sortino": "ratio de Sortino",
        "que es la frontera eficiente": "frontera eficiente",
        "que es la asignacion de activos": "asignación de activos",
        "que es el rebalanceo de cartera": "rebalanceo de cartera",
        "que es un mercado alcista": "mercado alcista",
        "que es un mercado bajista": "mercado bajista",
        "que es una burbuja": "burbuja",
        "que es una correccion de mercado": "corrección de mercado",
        "que es la recesion": "recesión",
        "que es el PIB": "PIB",
        "que es el IPC": "IPC",
        "que es el QE": "QE",
        "que es la politica monetaria": "política monetaria",
        "que es la politica fiscal": "política fiscal",
        "que es el deficit publico": "déficit público",
        "que es la deuda publica": "deuda pública",
        "que es el stock picking": "stock picking",
        "que es el market timing": "market timing",
        "que es el sesgo de confirmacion": "sesgo de confirmación",
        "que es el efecto manada": "efecto manada",
        "que es el aportacion periodica": "aportación periódica",
        "que es el interes real": "interés real",
        "que es el PER de Shiller": "CAPE",
        "que es el CAPE": "CAPE",
        "que es un fondo de fondos": "fondo de fondos",
        "que es un fondo monetario": "fondo monetario",
        "que es un fondo de renta fija": "fondo de renta fija",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question
