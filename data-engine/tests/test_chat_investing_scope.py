"""Preguntas de inversión (acciones, fondos, derivados, bróker y margen,
fiscalidad, ratios, conceptos) entran en el ámbito financiero.

Medido en main antes del cambio con un set de 44 preguntas: 20 salían por la
ruta "ordinary" (texto libre, sin guard cuantitativo) si no llevaban ticker ni
una palabra financiera suelta. Ahora cuentan como "inferred": una cifra sin
fuente (por ejemplo un requisito de margen) la rechaza el guard. Esto solo
decide la ruta; el conocimiento lo aporta el RAG.
"""
import pytest

from app.services import chat_synthesis_service as svc

INVESTING_QUESTIONS = [
    "¿Qué es el PER y cómo se interpreta?",
    "¿Qué diferencia hay entre valor y crecimiento?",
    "¿Cómo se calcula el flujo de caja libre?",
    "¿Qué es una ampliación de capital y cómo me afecta?",
    "¿Qué es un split de acciones?",
    "¿Cómo se valora una empresa por descuento de flujos?",
    "¿Qué significa que una empresa recompre sus acciones?",
    "¿Qué son las acciones de clase A y clase B?",
    "¿Qué diferencia hay entre un fondo indexado y un ETF?",
    "¿Qué es el TER de un fondo?",
    "¿ETF de acumulación o de distribución, cuál me conviene?",
    "¿Qué es un ETF sintético?",
    "¿Cómo funciona un bono y qué es su duración?",
    "¿Qué es el tracking error de un ETF?",
    "¿Qué es el delta de una opción?",
    "¿Cuál es el riesgo de vender una put?",
    "¿Qué es un futuro y en qué se diferencia de una opción?",
    "¿Cómo funciona una covered call?",
    "¿Por qué comprar sin margen en Interactive Brokers?",
    "¿Cómo se calcula el margen de una acción según lo arriesgada que sea?",
    "¿Qué es una llamada de margen?",
    "¿Qué diferencia hay entre una orden limit y una orden stop?",
    "¿Qué es el spread bid-ask?",
    "¿Qué comisiones suele cobrar un bróker por operar en bolsa USA?",
    "¿Qué es el apalancamiento en bolsa y cuándo es peligroso?",
    "¿Cómo afecta la inflación a las inversiones en bolsa?",
    "¿Cómo protege la renta variable de la inflación?",
    "¿Qué es un bono del Tesoro?",
    "¿Qué es un broker de bolsa?",
    "¿Qué es la diversificación de cartera?",
    "¿Qué son las griegas en opciones?",
    "¿Cómo pongo una orden limit?",
    "¿Qué es vender en corto?",
    "¿Cómo tributan las ganancias de acciones en España?",
    "¿Qué es la regla de los dos meses en pérdidas patrimoniales?",
    "¿Cuándo tengo que presentar el modelo 720?",
    "¿Cómo tributan los dividendos extranjeros y la doble imposición?",
    "¿Qué es el formulario W-8BEN?",
    "¿Se pueden compensar pérdidas con ganancias en el IRPF?",
    "¿Tributa el traspaso entre fondos de inversión?",
    "¿Qué es el ratio de Sharpe?",
    "¿Qué es el drawdown máximo?",
    "¿Qué es la beta de una acción?",
    "¿Qué es la rentabilidad anualizada (CAGR)?",
    "¿Qué es la diversificación y cuánto es suficiente?",
    "¿Qué es el interés compuesto?",
    "¿Qué es el coste medio de una posición (DCA)?",
    "¿Cómo funcionan los tipos de interés y la bolsa?",
    "What is maintenance margin at Interactive Brokers?",
    "What is the Sortino ratio?",
    "What is implied volatility?",
]

NOT_INVESTING = [
    "Hola, ¿qué tal?",
    "¿Qué tiempo hace hoy en Madrid?",
    "No tengo margen de error en el examen",
    "Me voy a la vega de Granada el sábado",
    "Mi amiga Delta viene a cenar",
    "Escríbeme un poema corto sobre el otoño",
    "¿Cómo se hace una tortilla de patatas?",
    "¿Cuánto dura el vuelo de Madrid a Roma?",
    # palabras sueltas que NO son inversión (falsos positivos medidos contra main)
    "Quiero el bono de transporte",
    "Me han dado un bono de bienvenida",
    "La diversificación de productos de mi tienda",
    "Mi corredor es un broker de seguros",
    "La inflación en Venezuela es altísima",
    "Los greeks de la física de partículas",
    "Las griegas de la antigua Atenas",
    "El coste medio de producción de una silla",
    "Con margen suficiente llegamos",
]


@pytest.mark.parametrize("question", INVESTING_QUESTIONS)
def test_investing_vocabulary_is_financial_scope(question):
    assert svc._general_scope(question) == "inferred"


@pytest.mark.parametrize("question", NOT_INVESTING)
def test_unrelated_chat_stays_ordinary(question):
    assert svc._general_scope(question) == "ordinary"


def test_orders_still_abstain_with_investing_words():
    assert svc._general_scope("Compra 10 acciones de AAPL con margen") == "abstain"
    assert svc._general_scope("Vende mis acciones en Interactive Brokers") == "abstain"
    assert svc._general_scope("Compra 10 acciones de AAPL") == "abstain"


@pytest.mark.parametrize("question", [
    "Pon una orden limit en Apple",
    "Place a limit order on Apple",
    "Coloca una orden stop en Tesla",
])
def test_placing_an_order_abstains(question):
    assert svc._general_scope(question) == "abstain"


def test_asking_how_to_place_an_order_is_not_an_order():
    assert svc._general_scope("¿Cómo pongo una orden limit?") == "inferred"


def test_company_possessive_is_not_private_portfolio():
    assert svc._general_scope("¿Qué significa que una empresa recompre sus acciones?") == "inferred"


@pytest.mark.parametrize("question", [
    "¿Qué pasa con sus acciones?",
    "¿Cuánto valen mis acciones?",
    "¿Cómo van sus acciones?",
    "Mi empresa recompra sus acciones, ¿y mis acciones?",
    # frontera: mas de 2 palabras entre la empresa y "sus"
    "una empresa que ya anunció sus acciones",
    # mi / yo / conjunciones no cuentan como sustantivo de empresa
    "Mi empresa vende sus acciones",
    "Yo tengo una empresa y sus acciones",
    "Tengo una empresa pero sus acciones",
])
def test_bare_or_user_possessive_still_abstains(question):
    assert svc._general_scope(question) == "abstain"
