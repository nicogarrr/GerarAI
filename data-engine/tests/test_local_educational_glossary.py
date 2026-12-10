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


def test_alias_oleada_6_formas_plurales_y_variantes():
    # Pin (auditor #7570): cada alias de la oleada 6 apunta a su concepto;
    # un objetivo corrupto en cualquier forma plural/variante rompe aqui.
    esperado = {
        "que son los reits": "REIT",
        "que son los socimis": "SOCIMI",
        "que son los spacs": "SPAC",
        "que es el per de shiller": "CAPE",
        "que es el shiller pe": "CAPE",
        "que es el per ajustado ciclicamente": "CAPE",
        "que son los riesgo de tipos": "riesgo de tipo de interés",
        "que es el sistematico": "riesgo sistemático",
        "que es el especifico": "riesgo específico",
        "que es el riesgo no sistematico": "riesgo específico",
        "que es el riesgo idiosincratico": "riesgo específico",
        "que es el sortino": "ratio de Sortino",
        "que es el ratio sortino": "ratio de Sortino",
        "que es el frontera de eficiencia": "frontera eficiente",
        "que es el asset allocation": "asignación de activos",
        "que es el rebalanceo": "rebalanceo de cartera",
        "que es el rebalancear la cartera": "rebalanceo de cartera",
        "que es el bull market": "mercado alcista",
        "que es el bear market": "mercado bajista",
        "que es el mercado a la baja": "mercado bajista",
        "que es el correccion": "corrección de mercado",
        "que es el bubble": "burbuja",
        "que es el recesion economica": "recesión",
        "que es el producto interior bruto": "PIB",
        "que es el gdp": "PIB",
        "que es el indice de precios de consumo": "IPC",
        "que es el cpi": "IPC",
        "que es el quantitative easing": "QE",
        "que es el expansion cuantitativa": "QE",
        "que es el deficit fiscal": "déficit público",
        "que es el deficit": "déficit público",
        "que es el cronometrar el mercado": "market timing",
        "que son los confirmation bias": "sesgo de confirmación",
        "que es el efecto rebano": "efecto manada",
        "que es el herd behavior": "efecto manada",
        "que son los aportaciones periodicas": "aportación periódica",
        "que es el aportacion mensual": "aportación periódica",
        "que es el tipo de interes real": "tipo de interés",
        "que son los fondos de fondos": "fondo de fondos",
        "que son los fondos monetarios": "fondo monetario",
        "que es el fondos de renta fija": "fondo de renta fija",
        "que es el tae de un deposito": "TAE",
        "que es el deposito": "depósito a plazo",
        "que es el depositos a plazo": "depósito a plazo",
        "que es el tipo nominal": "tipo de interés",
        "que es el tipo de interes nominal": "tipo de interés",
        "que es el amortizacion de la deuda": "amortización de deuda",
        "que es el amortizar deuda": "amortización de deuda",
        "que es el cuentas anuales de una empresa": "cuentas anuales",
        "que son los estados financieros": "cuentas anuales",
        "que es el adjusted ebitda": "EBITDA ajustado",
        "que son los rating de un pais": "rating soberano",
        "que es el calificacion soberana": "rating soberano",
        "que es el plan de jubilacion": "plan de pensiones",
        "que son los planes de pensiones": "plan de pensiones",
        "que es el ibex": "IBEX 35",
        "que es el sp500": "S&P 500",
        "que es el s&p500": "S&P 500",
        "que es el sp 500": "S&P 500",
        "que es el nasdaq100": "Nasdaq 100",
        "que es el msci world index": "MSCI World",
        "que es el riesgo divisa": "riesgo de divisa",
        "que es el riesgo de cambio": "riesgo de divisa",
        "que es el sharpe": "ratio de Sharpe",
        "que es el ratio sharpe": "ratio de Sharpe",
        "que es el maximo drawdown": "drawdown",
        "que es el desviacion estandar": "desviación típica",
        "que es el beneficio operativo": "EBIT",
        "que es el resultado operativo": "EBIT",
        "que es el ratio de deuda sobre ebitda": "deuda sobre EBITDA",
        "que es el deuda neta sobre ebitda": "deuda sobre EBITDA",
        "que es el deuda/ebitda": "deuda sobre EBITDA",
        "que es el deuda ebitda": "deuda sobre EBITDA",
        "que son los descuento de flujos": "DCF",
        "que es el descuento de flujos de caja": "DCF",
        "que es el discounted cash flow": "DCF",
        "que es el cash burn rate": "cash burn",
        "que es el quema de caja": "cash burn",
        "que es el inversion en valor": "value investing",
        "que es el multiplos de valoracion": "múltiplo de valoración",
        "que son los etf apalancados": "ETF apalancado",
        "que son los unicornios": "unicornio",
        "que es el salida a bolsa": "OPV",
        "que es el salidas a bolsa": "OPV",
        "que es el volatilidad historica": "volatilidad",
        "que es el hedge": "cobertura",
        "que es el hedging": "cobertura",
        "que son los coberturas": "cobertura",
        "que son los consolidacion de acciones": "contra split",
        "que es el contrasplit": "contra split",
        "que es el reverse split": "contra split",
        "que son los custodia de valores": "custodia",
        "que es el settlement": "liquidación",
        "que es el liquidacion de una operacion": "liquidación",
        "que es el bono con cupon": "bono",
        "que es el bonos con cupon": "bono",
        "que es el target price": "precio objetivo",
        "que son los correlacion entre activos": "correlación",
        "que es el canon de bolsa espanol": "canon de bolsa",
        "que es el canones de bolsa": "canon de bolsa",
        "que es el pagare de empresa": "pagaré",
        "que son los pagares": "pagaré",
        "que es el guidance de una empresa": "guidance",
        "que es el rebalanceo de un indice": "rebalanceo de índice",
        "que es el primario": "mercado primario",
        "que es el secundario": "mercado secundario",
        "que es el subordinada": "deuda subordinada",
        "que es el senior": "deuda senior",
        "que es el second order thinking": "segundas derivadas",
        "que es el interes compuesto vs simple": "interés simple",
        "que es el tasa interna de retorno": "TIR",
        "que es el tasa interna de rentabilidad": "TIR",
        "que es el irr": "TIR",
        "que es el risk premium": "prima de riesgo",
        "que son los prima de riesgo pais": "prima de riesgo",
        "que es el buyback": "recompra de acciones",
        "que son los buybacks": "recompra de acciones",
        "que son los recompras de acciones": "recompra de acciones",
        "que es el autocartera": "recompra de acciones",
        "que es el opportunity cost": "coste de oportunidad",
        "que es el free cash flow": "flujo de caja libre",
        "que es el working capital": "capital circulante",
        "que es el dividend yield": "rentabilidad por dividendo",
        "que es el rentabilidad del dividendo": "rentabilidad por dividendo",
        "que es el fondo de comercio": "goodwill",
        "que es el beta de una accion": "beta",
        "que es el short": "venta en corto",
        "que es el shortear": "venta en corto",
        "que es el venta corta": "venta en corto",
        "que es el corto": "venta en corto",
        "que son los cortos": "venta en corto",
        "que es el fondo": "fondo de inversión",
        "que son los fondos": "fondo de inversión",
        "que es el margen neto": "margen",
        "que es el margen bruto": "margen",
        "que es el margen operativo": "margen",
        "que es el market cap": "capitalización bursátil",
        "que es el capitalizacion": "capitalización bursátil",
        "que es el cotizacion": "precio de mercado",
        "que es el precio de cotizacion": "precio de mercado",
        "que es el deuda bruta": "deuda",
        "que es el apalancamiento financiero": "apalancamiento",
        "que es el nav": "valor liquidativo",
        "que es el ipo": "OPV",
        "que son los acciones preferentes": "acción preferente",
        "que son los plusvalias": "plusvalía",
        "que son los minusvalias": "minusvalía",
        "que es el replica completa": "réplica física",
        "que son los etf sinteticos": "ETF sintético",
        "que es el total expense ratio": "TER",
        "que es el comision total": "TER",
        "que es el ter de un fondo": "TER",
        "que es el gestion pasiva": "fondo indexado",
        "que es el indexado": "fondo indexado",
        "que son los indexados": "fondo indexado",
        "que son los fondos indexados": "fondo indexado",
        "que son los puntos basicos": "punto básico",
        "que es el pb": "punto básico",
        "que es el duration de un bono": "duration",
        "que es el cupon de un bono": "cupón",
        "que son los cupones": "cupón",
        "que es el tir de un bono": "TIR",
        "que es el high yield": "bono basura",
        "que es el bonos basura": "bono basura",
        "que es el rating": "rating crediticio",
        "que es el rating de credito": "rating crediticio",
        "que es el impago": "default",
        "que son los suspension de pagos": "quiebra",
        "que es el bancarrota": "quiebra",
        "que es el interes nominal": "tipo de interés",
        "que es el tipo real": "tipo de interés",
        "que es el tipo de interes real": "tipo de interés",
        "que es el forward per": "PER adelantado",
        "que es el per forward": "PER adelantado",
        "que son los valor en libros": "valor contable",
        "que es el horquilla": "spread",
        "que son los horquillas": "spread",
        "que es el margin call": "llamada de margen",
        "que es el fecha ex-dividendo": "ex-dividendo",
        "que es el exdividendo": "ex-dividendo",
        "que es el benchmark": "índice de referencia",
        "que es el indice benchmark": "índice de referencia",
        "que son los gestora de fondos": "gestora",
        "que son los depositario de fondos": "depositario",
        "que es el traspaso": "traspaso de fondos",
        "que son los traspasos": "traspaso de fondos",
        "que es el traspasar un fondo": "traspaso de fondos",
        "que es el vencimiento de un bono": "vencimiento",
        "que son los vencimientos": "vencimiento",
        "que es el orden limite": "orden limitada",
        "que es el orden a mercado": "orden de mercado",
        "que es el call": "opción call",
        "que son los calls": "opción call",
        "que es el put": "opción put",
        "que son los puts": "opción put",
        "que es el opcion": "opción call",
        "que es el futuro": "futuro financiero",
        "que son los futuros": "futuro financiero",
        "que es el desdoblaje": "split",
        "que son los desdoblaje de acciones": "split",
        "que es el dividendo especial": "dividendo extraordinario",
        "que es el ampliacion": "ampliación de capital",
        "que son los blue chips": "blue chip",
        "que son los small caps": "small cap",
        "que son los large caps": "large cap",
    }
    for question, concept in esperado.items():
        assert canonical_concept(question) == concept, question
        assert local_definition(question) == DEFINITIONS[concept], question


def test_alias_oleada_7_formas_plurales_y_variantes():
    # Pin oleada 7: cada alias apunta a su concepto, incluidas variantes y plurales.
    esperado = {
        "que son los dividendos brutos": "dividendo bruto",
        "que son los dividendos netos": "dividendo neto",
        "que es la retencion sobre dividendos": "retención de dividendos",
        "que es la retencion en origen": "retención de dividendos",
        "que es el convenio de doble imposicion": "doble imposición",
        "que es reinvertir dividendos": "reinversión de dividendos",
        "que son los dividend aristocrats": "aristócratas del dividendo",
        "que es el yoc": "yield on cost",
        "que es la convexidad de un bono": "convexidad",
        "que es el diferencial de credito": "spread de crédito",
        "que es la preferentes": "participaciones preferentes",
        "que son los warrants": "warrant",
        "que es el precio de ejercicio": "strike",
        "que es el strike price": "strike",
        "que es la prima de opcion": "prima de una opción",
        "que son las garantias de futuros": "margen de garantía",
        "que es el bid ask": "spread bid-ask",
        "que es la horquilla de precios": "spread bid-ask",
        "que son los dark pools": "dark pool",
        "que es la regla de 72": "regla del 72",
        "que es el ipc subyacente": "inflación subyacente",
        "que es el bpa diluido": "EPS diluido",
        "que es el endeudamiento": "ratio de endeudamiento",
        "que es la estanflacion": "estanflación",
        "que es el efecto de riqueza": "efecto riqueza",
        "que es la duracion de un bono": "duration",
        "que es la duracion modificada": "duration",
        "que es el book value": "valor contable",
        "que es el ratio peg": "PEG",
        "que es el ratio de cobertura de intereses": "cobertura de intereses",
        "que es un bono high yield": "bono basura",
        "que son los bonos high yield": "bono basura",
        "que es la ventaja competitiva": "foso competitivo",
        "que son las ventajas competitivas": "foso competitivo",
    }
    for question, concept in esperado.items():
        assert local_definition(question) == DEFINITIONS[concept], question


def test_oleada_7_contenido_clave_de_las_definiciones():
    # El texto distingue lo que suele confundirse.
    assert "antes de impuestos" in DEFINITIONS["dividendo bruto"]
    assert "retención" in DEFINITIONS["dividendo neto"]
    assert "No es el precio de la opción" in DEFINITIONS["strike"]
    assert "Es lo máximo que pierde" in DEFINITIONS["prima de una opción"]
    assert "apalancamiento" in DEFINITIONS["warrant"]
    assert "subordinadas" in DEFINITIONS["participaciones preferentes"]



def test_alias_oleada_8_formas_plurales_y_variantes():
    # Pin oleada 8: cada alias apunta a su concepto (variantes, plurales, siglas).
    esperado = {
        "que es split inverso": "contra split",
        "que es stock split inverso": "contra split",
        "que es agrupacion de acciones": "contra split",
        "que es cash flow operativo": "flujo de caja operativo",
        "que es flujo de caja de operaciones": "flujo de caja operativo",
        "que es cfo": "flujo de caja operativo",
        "que es rotacion de existencias": "rotación de inventarios",
        "que es rotacion de inventarios": "rotación de inventarios",
        "que es grado de apalancamiento operativo": "apalancamiento operativo",
        "que es volatilidad implicita": "volatilidad implícita",
        "que es iv": "volatilidad implícita",
        "que es vix": "VIX",
        "que es indice del miedo": "VIX",
        "que es indice vix": "VIX",
        "que es valor en riesgo": "value at risk",
        "que es var": "value at risk",
        "que es ratio de calmar": "ratio de Calmar",
        "que es ratio calmar": "ratio de Calmar",
        "que es calmar": "ratio de Calmar",
        "que es inversion por factores": "inversión por factores",
        "que es factor value": "inversión por factores",
        "que es factor quality": "inversión por factores",
        "que es factor momentum": "inversión por factores",
        "que es factores de inversion": "inversión por factores",
        "que es inversion factorial": "inversión por factores",
        "que es acciones growth": "acciones de crecimiento",
        "que es growth": "acciones de crecimiento",
        "que es acciones value": "acciones de valor",
        "que es value": "acciones de valor",
        "que es sectores ciclicos": "acciones cíclicas",
        "que es ciclicas": "acciones cíclicas",
        "que es acciones ciclicas": "acciones cíclicas",
        "que es defensivas": "acciones defensivas",
        "que es sectores defensivos": "acciones defensivas",
        "que es green bond": "bono verde",
        "que es green bonds": "bono verde",
        "que es bonos verdes": "bono verde",
        "que es esg": "inversión ESG",
        "que es inversion sostenible": "inversión ESG",
        "que es inversion esg": "inversión ESG",
        "que es criterios esg": "inversión ESG",
        "que es capital privado": "private equity",
        "que es capital riesgo": "private equity",
        "que es inversion en startups": "venture capital",
        "que es capital de riesgo": "venture capital",
        "que es vc": "venture capital",
        "que es periodo de bloqueo": "lock-up",
        "que es lockup": "lock-up",
        "que es periodo de lock-up": "lock-up",
        "que es fusion": "fusión",
        "que es m&a": "fusión",
        "que es fusiones": "fusión",
        "que es fusiones y adquisiciones": "fusión",
        "que es compra apalancada": "LBO",
        "que es lbo": "LBO",
        "que es adquisicion apalancada": "LBO",
        "que es dividendos en especie": "dividendo en especie",
        "que es chapter 11": "concurso de acreedores",
        "que es covenant financiero": "covenant",
        "que es covenants": "covenant",
        "que es bonos soberanos": "bono soberano",
        "que es deuda soberana": "bono soberano",
        "que es bund aleman": "bund",
        "que es bunds": "bund",
        "que es divisas": "tipo de cambio",
        "que es forex": "tipo de cambio",
        "que es cambio de divisas": "tipo de cambio",
        "que es ppa": "paridad de poder adquisitivo",
        "que es carry": "carry trade",
        "que es superavit comercial": "balanza comercial",
        "que es deficit comercial": "balanza comercial",
        "que es cuenta corriente": "déficit por cuenta corriente",
        "que es deficit por cuenta corriente": "déficit por cuenta corriente",
        "que es balanza por cuenta corriente": "déficit por cuenta corriente",
        "que es fed": "Reserva Federal",
        "que es reserva federal": "Reserva Federal",
        "que es banco central de estados unidos": "Reserva Federal",
        "que es la fed": "Reserva Federal",
        "que es facilidad de deposito": "tipo de facilidad de depósito",
        "que es tipo de deposito del bce": "tipo de facilidad de depósito",
        "que es tipo de facilidad de deposito": "tipo de facilidad de depósito",
        "que es m1": "oferta monetaria",
        "que es m2": "oferta monetaria",
        "que es oferta monetaria m2": "oferta monetaria",
        "que es agregados monetarios": "oferta monetaria",
        "que es phillips": "curva de Phillips",
        "que es curva de phillips": "curva de Phillips",
        "que es multiplicador del gasto": "multiplicador fiscal",
        "que es hiperinflacion": "hiperinflación",
        "que es patron oro": "patrón oro",
        "que es activos refugio": "divisa refugio",
        "que es moneda refugio": "divisa refugio",
        "que es activo refugio": "divisa refugio",
        "que es commodity": "materias primas",
        "que es commodities": "materias primas",
        "que es moneda estable": "stablecoin",
        "que es stablecoins": "stablecoin",
        "que es cadena de bloques": "blockchain",
        "que es fondo de imprevistos": "fondo de emergencia",
        "que es colchon de ahorro": "fondo de emergencia",
        "que es porcentaje de ahorro": "tasa de ahorro",
        "que es tipo de interes nominal anual": "TIN",
        "que es tin": "TIN",
        "que es hipotecas variables": "hipoteca variable",
        "que es amortizacion anticipada": "amortización anticipada",
        "que es cancelacion anticipada": "amortización anticipada",
        "que es amortizar anticipadamente": "amortización anticipada",
        "que es fondos de pensiones": "fondo de pensiones",
        "que es roboadvisor": "robo advisor",
        "que es gestor automatizado": "robo advisor",
        "que es asesor automatizado": "robo advisor",
        "que es robo-advisor": "robo advisor",
    }
    for question, concept in esperado.items():
        assert local_definition(question) == DEFINITIONS[concept], question


def test_oleada_8_contenido_clave_de_las_definiciones():
    assert "No es lo mismo que el apalancamiento financiero" in DEFINITIONS["apalancamiento operativo"]
    assert "30 días" in DEFINITIONS["VIX"]
    assert "últimos" in DEFINITIONS["concurso de acreedores"]
    assert "garantiza" in DEFINITIONS["inversión ESG"]
    assert "ilíquid" in DEFINITIONS["private equity"]
    assert "reserva" in DEFINITIONS["stablecoin"].lower()



def test_alias_oleada_9_formas_plurales_y_variantes():
    # Pin oleada 9: cada alias apunta a su concepto (variantes, plurales, siglas).
    esperado = {
        "que es fomo": "FOMO",
        "que es miedo a perderse algo": "FOMO",
        "que es fear of missing out": "FOMO",
        "que es drip": "DRIP",
        "que es plan de reinversion de dividendos": "DRIP",
        "que es dividend reinvestment plan": "DRIP",
        "que es pias": "PIAS",
        "que es plan individual de ahorro sistematico": "PIAS",
        "que es sicav": "SICAV",
        "que es sicavs": "SICAV",
        "que es sociedad de inversion de capital variable": "SICAV",
        "que es bce": "BCE",
        "que es banco central europeo": "BCE",
        "que es el bce": "BCE",
        "que es curva invertida de tipos": "curva de tipos invertida",
        "que es inversion de la curva": "curva de tipos invertida",
        "que es inversion de la curva de tipos": "curva de tipos invertida",
        "que es soporte y la resistencia": "soporte y resistencia",
        "que es analisis tecnico": "análisis técnico",
        "que es chartismo": "análisis técnico",
        "que es analisis grafico": "análisis técnico",
        "que es analisis fundamental": "análisis fundamental",
        "que es soporte": "soporte y resistencia",
        "que es resistencia": "soporte y resistencia",
        "que es soportes y resistencias": "soporte y resistencia",
        "que es media movil": "media móvil",
        "que es medias moviles": "media móvil",
        "que es sma": "media móvil",
        "que es media movil simple": "media móvil",
        "que es media movil exponencial": "media móvil",
        "que es ema": "media móvil",
        "que es indice de fuerza relativa": "RSI",
        "que es rsi indicador": "RSI",
        "que es rsi": "RSI",
        "que es macd indicador": "MACD",
        "que es convergencia divergencia de medias moviles": "MACD",
        "que es macd": "MACD",
        "que es bollinger": "bandas de Bollinger",
        "que es bandas bollinger": "bandas de Bollinger",
        "que es bandas de bollinger": "bandas de Bollinger",
        "que es gap alcista": "gap",
        "que es gap bajista": "gap",
        "que es gaps": "gap",
        "que es hueco de precios": "gap",
        "que es velas japonesas": "vela japonesa",
        "que es candlestick": "vela japonesa",
        "que es candlesticks": "vela japonesa",
        "que es grafico de velas": "vela japonesa",
        "que es doble suelo": "doble techo",
        "que es patron doble techo": "doble techo",
        "que es hombro cabeza hombro": "doble techo",
        "que es patron grafico": "doble techo",
        "que es patrones graficos": "doble techo",
        "que es breakout": "ruptura",
        "que es ruptura de resistencia": "ruptura",
        "que es falsa ruptura": "ruptura",
        "que es retroceso": "pullback",
        "que es trading intradia": "day trading",
        "que es intradia": "day trading",
        "que es daytrading": "day trading",
        "que es scalping": "day trading",
        "que es swing trading": "day trading",
        "que es position trading": "day trading",
        "que es trading algoritmico": "trading algorítmico",
        "que es algotrading": "trading algorítmico",
        "que es algo trading": "trading algorítmico",
        "que es trading automatico": "trading algorítmico",
        "que es hft": "trading de alta frecuencia",
        "que es alta frecuencia": "trading de alta frecuencia",
        "que es high frequency trading": "trading de alta frecuencia",
        "que es arbitrajes": "arbitraje",
        "que es arbitrage": "arbitraje",
        "que es operar arbitraje": "arbitraje",
        "que es hedge fund": "fondo de cobertura",
        "que es hedge funds": "fondo de cobertura",
        "que es fondo de inversion libre": "fondo de cobertura",
        "que es fondos de cobertura": "fondo de cobertura",
        "que es fondos de inversion libre": "fondo de cobertura",
        "que es fondos mixtos": "fondo mixto",
        "que es fondo de asignacion": "fondo mixto",
        "que es fondo flexible": "fondo mixto",
        "que es comision de exito": "comisión de éxito",
        "que es comision sobre resultados": "comisión de éxito",
        "que es performance fee": "comisión de éxito",
        "que es cfds": "CFD",
        "que es contrato por diferencias": "CFD",
        "que es contratos por diferencias": "CFD",
        "que es cfd": "CFD",
        "que es stop order": "orden stop",
        "que es orden de stop": "orden stop",
        "que es stop limit": "orden stop limit",
        "que es orden stop-limit": "orden stop limit",
        "que es orden stop limitada": "orden stop limit",
        "que es oco": "orden OCO",
        "que es orden oco": "orden OCO",
        "que es one cancels the other": "orden OCO",
        "que es orden trailing stop": "trailing stop",
        "que es stop dinamico": "trailing stop",
        "que es stop encadenado": "trailing stop",
        "que es gtc": "orden GTC",
        "que es good till cancelled": "orden GTC",
        "que es orden valida hasta cancelacion": "orden GTC",
        "que es orden gtc": "orden GTC",
        "que es after hours": "mercado fuera de horario",
        "que es premarket": "mercado fuera de horario",
        "que es pre-market": "mercado fuera de horario",
        "que es pre market": "mercado fuera de horario",
        "que es horario ampliado": "mercado fuera de horario",
        "que es extended hours": "mercado fuera de horario",
        "que es circuit breakers": "circuit breaker",
        "que es interruptor de circuito": "circuit breaker",
        "que es parada de cotizacion": "circuit breaker",
        "que es suspension de cotizacion": "circuit breaker",
        "que es indice equiponderado": "índice equiponderado",
        "que es equal weight": "índice equiponderado",
        "que es equiponderado": "índice equiponderado",
        "que es alfa de jensen": "alfa de Jensen",
        "que es jensen alpha": "alfa de Jensen",
        "que es jensen": "alfa de Jensen",
        "que es ratio de informacion": "ratio de información",
        "que es information ratio": "ratio de información",
        "que es ratio de treynor": "ratio de Treynor",
        "que es treynor": "ratio de Treynor",
        "que es ratio treynor": "ratio de Treynor",
        "que es varianza de una cartera": "varianza",
        "que es varianza de rentabilidades": "varianza",
        "que es riesgo de concentracion": "riesgo de concentración",
        "que es concentracion de cartera": "riesgo de concentración",
        "que es cartera concentrada": "riesgo de concentración",
        "que es riesgo de reinversion": "riesgo de reinversión",
        "que es riesgo de inflacion": "riesgo de inflación",
        "que es riesgo inflacionario": "riesgo de inflación",
        "que es riesgo pais": "riesgo país",
        "que es riesgo soberano": "riesgo país",
        "que es riesgo normativo": "riesgo regulatorio",
        "que es black swan": "cisne negro",
        "que es cisnes negros": "cisne negro",
        "que es anclaje": "sesgo de anclaje",
        "que es efecto anclaje": "sesgo de anclaje",
        "que es aversion a las perdidas": "aversión a las pérdidas",
        "que es aversion a la perdida": "aversión a las pérdidas",
        "que es loss aversion": "aversión a las pérdidas",
        "que es efecto disposicion": "efecto disposición",
        "que es disposition effect": "efecto disposición",
        "que es survivorship bias": "sesgo de supervivencia",
        "que es sesgo reciente": "sesgo de recencia",
        "que es recencia": "sesgo de recencia",
        "que es recency bias": "sesgo de recencia",
        "que es sobreconfianza": "exceso de confianza",
        "que es overconfidence": "exceso de confianza",
        "que es mental accounting": "contabilidad mental",
        "que es costes hundidos": "coste hundido",
        "que es sunk cost": "coste hundido",
        "que es falacia del coste hundido": "coste hundido",
        "que es valor del dinero en el tiempo": "valor temporal del dinero",
        "que es time value of money": "valor temporal del dinero",
        "que es tipo de descuento": "tasa de descuento",
        "que es modelo de gordon": "modelo de Gordon",
        "que es gordon shapiro": "modelo de Gordon",
        "que es modelo de dividendos descontados": "modelo de Gordon",
        "que es ddm": "modelo de Gordon",
        "que es valor residual": "valor terminal",
        "que es p/s": "precio sobre ventas",
        "que es price to sales": "precio sobre ventas",
        "que es precio ventas": "precio sobre ventas",
        "que es ratio precio ventas": "precio sobre ventas",
        "que es precio/ventas": "precio sobre ventas",
        "que es p/b": "precio sobre valor contable",
        "que es price to book": "precio sobre valor contable",
        "que es precio valor contable": "precio sobre valor contable",
        "que es precio/valor contable": "precio sobre valor contable",
        "que es ratio precio valor contable": "precio sobre valor contable",
        "que es rentabilidad por beneficios": "earnings yield",
        "que es rentabilidad del beneficio": "earnings yield",
        "que es inversa del per": "earnings yield",
        "que es liquidez corriente": "ratio de liquidez",
        "que es ratio corriente": "ratio de liquidez",
        "que es current ratio": "ratio de liquidez",
        "que es test acido": "test ácido",
        "que es prueba acida": "test ácido",
        "que es quick ratio": "test ácido",
        "que es ratio rapido": "test ácido",
        "que es solvencia": "ratio de solvencia",
        "que es valor actual neto": "VAN",
        "que es flujo de caja descontado": "DCF",
        "que es flujos de caja descontados": "DCF",
        "que es coste del capital": "WACC",
        "que es multiplo ev ebitda": "EV/EBITDA",
        "que es fondo de rotacion": "fondo de maniobra",
        "que es comisiones de gestion": "comisión de gestión",
        "que es coeficiente de correlacion": "correlación",
        "que es correlacion negativa": "correlación",
    }
    for question, concept in esperado.items():
        assert local_definition(question) == DEFINITIONS[concept], question


def test_oleada_9_contenido_clave_de_las_definiciones():
    assert "No analiza el negocio" in DEFINITIONS["análisis técnico"]
    assert "sobrecompra" in DEFINITIONS["RSI"]
    assert "pueden superar lo depositado" in DEFINITIONS["CFD"]
    assert "esperar a recuperar" in DEFINITIONS["sesgo de anclaje"]
    assert "ignora" in DEFINITIONS["coste hundido"] or "ignora" in DEFINITIONS["coste hundido"].lower()
    assert "inversa del PER" in DEFINITIONS["earnings yield"]
    assert "sin existencias" in DEFINITIONS["test ácido"]
    assert "fear of missing out" in DEFINITIONS["FOMO"]
    for acronimo in ("FOMO", "DRIP", "PIAS", "SICAV", "MACD", "RSI", "CFD"):
        assert acronimo in DEFINITIONS


def test_acronimos_oleada_9_no_caen_a_ticker_desconocido():
    from app.services.chat_unknown_ticker import unknown_ticker_mentions

    for sigla in ("FOMO", "DRIP", "PIAS", "SICAV", "MACD"):
        assert not unknown_ticker_mentions(f"que es el {sigla}", set()), sigla



def test_alias_oleada_10_formas_plurales_y_variantes():
    # Pin oleada 10: cada alias apunta a su concepto (variantes, plurales, siglas).
    esperado = {
        "que es vencimiento de una opcion": "vencimiento",
        "que es vencimiento de la opcion": "vencimiento",
        "que es derechos de suscripcion": "derecho de suscripción preferente",
        "que es derechos de ampliacion": "derecho de suscripción preferente",
        "que es velocidad de circulacion del dinero": "velocidad del dinero",
        "que es ley de okun": "ley de Okun",
        "que es serie a": "serie A",
        "que es ronda serie a": "serie A",
        "que es series a": "serie A",
        "que es semilla": "capital semilla",
        "que es seed capital": "capital semilla",
        "que es fase semilla": "capital semilla",
        "que es ronda semilla": "capital semilla",
        "que es inversion de impacto": "inversión de impacto",
        "que es impact investing": "inversión de impacto",
        "que es inversion con impacto": "inversión de impacto",
        "que es crowdlending inmobiliario": "crowdfunding inmobiliario",
        "que es crowdlending": "crowdfunding inmobiliario",
        "que es planes de ahorro": "plan de ahorro",
        "que es ahorro sistematico": "plan de ahorro",
        "que es ahorro periodico": "plan de ahorro",
        "que es cuentas de ahorro": "cuenta de ahorro",
        "que es cuenta ahorro": "cuenta de ahorro",
        "que es tendencia bajista": "tendencia alcista",
        "que es tendencias": "tendencia alcista",
        "que es tendencia del mercado": "tendencia alcista",
        "que es cubrir con futuros": "cobertura con futuros",
        "que es cobertura con derivados": "cobertura con futuros",
        "que es fondos garantizados": "fondo garantizado",
        "que es garantia de un fondo": "fondo garantizado",
        "que es operar con margen": "trading con margen",
        "que es operar con apalancamiento": "trading con margen",
        "que es cuenta de margen": "trading con margen",
        "que es horario de la bolsa": "horario de mercado",
        "que es horario bursatil": "horario de mercado",
        "que es precio de fixing": "fixing",
        "que es fixing del oro": "fixing",
        "que es indice ponderado por capitalizacion": "índice ponderado por capitalización",
        "que es ponderado por capitalizacion": "índice ponderado por capitalización",
        "que es indice ponderado": "índice ponderado por capitalización",
        "que es capitalizacion ponderada": "índice ponderado por capitalización",
        "que es rentas vitalicias": "renta vitalicia",
        "que es vitalicio": "renta vitalicia",
        "que es rentas temporales": "renta temporal",
        "que es regla del 4 por ciento": "regla del 4%",
        "que es regla del cuatro por ciento": "regla del 4%",
        "que es 4 por ciento": "regla del 4%",
        "que es regla del 4": "regla del 4%",
        "que es impuesto sobre sociedades": "impuesto de sociedades",
        "que es tipo del impuesto de sociedades": "impuesto de sociedades",
        "que es ampliacion de capital liberada": "ampliación de capital liberada",
        "que es ampliacion liberada": "ampliación de capital liberada",
        "que es acciones gratis": "ampliación de capital liberada",
        "que es scrip issue": "ampliación de capital liberada",
        "que es reduccion de capital": "reducción de capital",
        "que es reduccion de capital social": "reducción de capital",
        "que es amortizacion de acciones": "reducción de capital",
        "que es mid caps": "mid cap",
        "que es mediana capitalizacion": "mid cap",
        "que es medianas capitalizaciones": "mid cap",
        "que es valores refugio": "valor refugio",
        "que es oro como refugio": "valor refugio",
        "que es el oro como refugio": "valor refugio",
        "que es refugio": "valor refugio",
        "que es cruz de la muerte": "cruce dorado",
        "que es golden cross": "cruce dorado",
        "que es death cross": "cruce dorado",
        "que es media movil de 200 sesiones": "cruce dorado",
        "que es media de 200 sesiones": "cruce dorado",
        "que es media movil de 200": "cruce dorado",
        "que es ratio put call": "ratio put/call",
        "que es put call ratio": "ratio put/call",
        "que es put/call": "ratio put/call",
        "que es estrategia collar": "collar",
        "que es collar de opciones": "collar",
        "que es call cubierta": "covered call",
        "que es venta de call cubierta": "covered call",
        "que es put protectora": "protective put",
        "que es put de proteccion": "protective put",
        "que es curva de laffer": "curva de Laffer",
        "que es laffer": "curva de Laffer",
        "que es trampa de la liquidez": "trampa de liquidez",
        "que es multiplicador bancario": "multiplicador monetario",
        "que es multiplicador del dinero": "multiplicador monetario",
        "que es tasa de desempleo": "tasa de paro",
        "que es paro": "tasa de paro",
        "que es desempleo": "tasa de paro",
        "que es tasa de desempleo epa": "tasa de paro",
        "que es actividad laboral": "tasa de actividad",
        "que es poblacion activa": "tasa de actividad",
        "que es clu": "costes laborales unitarios",
        "que es ulc": "costes laborales unitarios",
        "que es coste laboral unitario": "costes laborales unitarios",
        "que es productividad por hora": "productividad",
        "que es brecha de produccion": "output gap",
        "que es brecha del producto": "output gap",
        "que es superavit primario": "superávit primario",
        "que es saldo primario": "superávit primario",
        "que es deficit primario": "superávit primario",
        "que es superavit por contabilidad": "superávit primario",
        "que es regla de oro": "regla de oro presupuestaria",
        "que es regla de oro del presupuesto": "regla de oro presupuestaria",
        "que es limite de deuda": "techo de deuda",
        "que es debt ceiling": "techo de deuda",
        "que es techo de la deuda": "techo de deuda",
        "que es reestructuracion de deuda": "reestructuración de deuda",
        "que es reestructuracion": "reestructuración de deuda",
        "que es reestructurar deuda": "reestructuración de deuda",
        "que es renegociacion de deuda": "reestructuración de deuda",
        "que es quita": "quita de deuda",
        "que es quitas": "quita de deuda",
        "que es quitaje": "quita de deuda",
        "que es quitaje de deuda": "quita de deuda",
        "que es condonacion de deuda": "quita de deuda",
        "que es fondos buitre": "fondo buitre",
        "que es vulture fund": "fondo buitre",
        "que es vulture funds": "fondo buitre",
        "que es flujos de fondos": "flujo de fondos",
        "que es fund flows": "flujo de fondos",
        "que es entradas y salidas de fondos": "flujo de fondos",
        "que es capital golondrina": "hot money",
        "que es dinero caliente": "hot money",
        "que es capitales golondrina": "hot money",
        "que es fuga de capital": "fuga de capitales",
        "que es salida de capitales": "fuga de capitales",
        "que es capital flight": "fuga de capitales",
        "que es control de capitales": "controles de capital",
        "que es corralito": "controles de capital",
        "que es dolarizacion": "dolarización",
        "que es dolarizar": "dolarización",
        "que es economia dolarizada": "dolarización",
        "que es caja de conversion": "currency board",
        "que es caja de conversion monetaria": "currency board",
        "que es tipo de cambio fijo": "paridad fija",
        "que es cambio fijo": "paridad fija",
        "que es peg cambiario": "paridad fija",
        "que es la serpiente monetaria": "serpiente monetaria",
        "que es monedas fuertes": "moneda fuerte",
        "que es moneda debil": "moneda fuerte",
        "que es divisa fuerte": "moneda fuerte",
        "que es divisa debil": "moneda fuerte",
        "que es patrimonio neto de un fondo": "valor liquidativo",
        "que es patrimonio del fondo": "valor liquidativo",
        "que es spread de un cfd": "spread",
        "que es spread del cfd": "spread",
        "que es fiscalidad de los dividendos": "retención de dividendos",
        "que es impuesto de los dividendos": "retención de dividendos",
        "que es plusvalia latente": "plusvalía",
        "que es plusvalia latente no realizada": "plusvalía",
        "que es ganancia latente": "plusvalía",
        "que es interes compuesto a largo plazo": "interés compuesto",
        "que es efecto bola de nieve": "interés compuesto",
        "que es bola de nieve": "interés compuesto",
        "que es cubrir con opciones": "cobertura",
        "que es cobertura con opciones": "cobertura",
        "que es big mac index": "paridad de poder adquisitivo",
        "que es indice big mac": "paridad de poder adquisitivo",
        "que es default tecnico": "default",
        "que es impago tecnico": "default",
        "que es drawdown maximo": "drawdown",
        "que es deposito a plazo fijo": "depósito a plazo",
        "que es plazo fijo": "depósito a plazo",
        "que es capitalizacion de mercado": "capitalización bursátil",
        "que es horario de negociacion": "horario de mercado",
    }
    for question, concept in esperado.items():
        assert local_definition(question) == DEFINITIONS[concept], question


def test_oleada_10_contenido_clave_de_las_definiciones():
    assert "por debajo de su ritmo potencial" in DEFINITIONS["ley de Okun"]
    assert "tras la fase semilla" in DEFINITIONS["serie A"]
    assert "apalancamiento" in DEFINITIONS["trading con margen"]
    assert "vencimiento" in DEFINITIONS["fondo garantizado"]
    assert "50 sesiones cruza al alza a la de 200" in DEFINITIONS["cruce dorado"]
    assert "prima" in DEFINITIONS["protective put"]
    assert "M1" in DEFINITIONS["oferta monetaria"]
    assert "EPA" in DEFINITIONS["tasa de paro"]
    assert "no un indicador de solvencia" in DEFINITIONS["techo de deuda"]


def test_acronimos_oleada_10_en_lista_de_siglas():
    # Pin directo: estas siglas están en _ACRONYMS para que, incluso con un
    # contexto de empresa («precio de ULC»), no caigan a «ticker desconocido».
    from app.services.chat_unknown_ticker import _ACRONYMS

    for sigla in ("ULC", "CLU", "M1", "M2", "M3", "TAE"):
        assert sigla in _ACRONYMS, sigla


def test_oleada_9_copy_de_las_definiciones_pineado():
    # Endurecimiento sugerido por el auditor: el suite pineaba alias->concepto
    # pero no el copy; un mutante de texto sobrevivía. Pin startswith de muestra.
    muestra = {
        "análisis técnico": "El análisis técnico estudia los gráficos de precio y volumen",
        "RSI": "El RSI (índice de fuerza relativa) es un oscilador del análisis técnico",
        "CFD": "Un CFD (contrato por diferencias) es un derivado que replica",
        "trailing stop": "Un trailing stop es una orden stop que sigue al precio",
        "sesgo de anclaje": "El sesgo de anclaje es la tendencia a apoyarse demasiado en el primer dato",
        "modelo de Gordon": "El modelo de Gordon valora una acción como el dividendo del próximo año",
        "earnings yield": "El earnings yield es el beneficio por acción dividido entre el precio",
        "test ácido": "El test ácido (acid test) divide el activo corriente sin existencias",
        "FOMO": "El FOMO (fear of missing out) es el miedo a perderse una subida",
        "BCE": "El BCE (Banco Central Europeo) es el banco central de la zona euro",
        "curva de tipos invertida": "Una curva de tipos invertida es aquella en la que los bonos a corto plazo",
        "SICAV": "Una SICAV es una sociedad de inversión de capital variable",
    }
    for concepto, inicio in muestra.items():
        assert DEFINITIONS[concepto].startswith(inicio), concepto



def test_oleada_10_m3_apunta_a_oferta_monetaria():
    assert local_definition("que es el M3") == DEFINITIONS["oferta monetaria"]
    assert local_definition("que es el agregado M1") == DEFINITIONS["oferta monetaria"]
    assert local_definition("que es el agregado M2") == DEFINITIONS["oferta monetaria"]
