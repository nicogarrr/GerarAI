"""Cortesías que no son saludos canónicos no deben disparar recuperación de empresa.

Medido 2026-12-07: con un ticker en el contexto (ficha o pantalla de empresa),
«hola gerar», «perfecto, gracias» o «good morning» no casaban con SMALL_TALK_RE,
entraban en la ruta de empresa y respondían «Todavía no tengo hechos financieros
fiables almacenados para ASTS…». Un saludo no pregunta nada: respuesta fija en
castellano, sin LLM, sin fuentes y sin buscar tesis ni hechos.
"""

import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.llm import LLMResponse, Message, Usage
from app.models import Company
from app.models.entities import Base
from app.services.brain_service import SMALL_TALK_RE, small_talk_answer
from app.services.chat_service import ChatService

PURE = [
    "holaa",
    "hola gerar",
    "hola Cerebro!",
    "buen día",
    "buen dia, gracias",
    "saludos",
    "perfecto",
    "perfecto, gracias",
    "genial",
    "muchas gracias, genial",
    "thanks",
    "thank you",
    "good morning",
    "good evening!",
    "chao",
    "ciao",
    "hasta mañana",
    "de nada",
    "jaja",
    "hola 👋",
    "👍",
    "✅",
    "➿",
]
QUESTIONS = [
    "hola, ¿cómo va ASTS?",
    "perfecto, ¿y el PER?",
    "gracias, dime el precio de ASTS",
    "genial pero qué es el ROIC",
    "good morning, what is ASTS revenue?",
    "saludos de parte de Nico, ¿qué tesis tengo?",
    "buen día, ¿cuánto vale mi cartera?",
    "de nada, quiero comprar ASTS",
    "jaja ¿y la deuda?",
    "👍 ¿cuánto cuesta ASTS?",
]


class _Provider:
    name = "stub"

    def __init__(self):
        self.requests = []

    async def complete(self, request):
        self.requests.append(request)
        return LLMResponse(
            message=Message("assistant", "LLM"),
            usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2),
            model="stub-model",
            provider="stub",
            request_id="r",
        )


def _db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = Session(engine)
    session.info["tenant_id"] = 1
    session.add(
        Company(
            ticker="ASTS", name="AST SpaceMobile", currency="USD", exchange="NASDAQ",
            company_type="operating", valuation_model="unassigned",
        )
    )
    session.commit()
    return session


@pytest.mark.parametrize("text", PURE)
def test_cortesia_pura_es_small_talk(text):
    assert SMALL_TALK_RE.match(text), text


@pytest.mark.parametrize("text", QUESTIONS)
def test_cortesia_con_pregunta_no_es_small_talk(text):
    assert not SMALL_TALK_RE.match(text), text


@pytest.mark.parametrize("text", ["hola gerar", "perfecto, gracias", "good morning", "thanks"])
def test_con_ticker_en_contexto_no_recupera_empresa_ni_llama_al_llm(text):
    provider = _Provider()
    response = asyncio.run(ChatService(provider).answer(_db(), text, "company", "ASTS"))
    assert response.model == "small-talk"
    assert response.sources == []
    assert provider.requests == []
    assert "ASTS" not in response.answer and "ingiere" not in response.answer
    assert response.answer == small_talk_answer(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("gracias", "De nada."),
        ("perfecto, gracias", "De nada."),
        ("thanks", "De nada."),
        ("thank you", "De nada."),
        ("chao", "Hasta luego."),
        ("ciao", "Hasta luego."),
        ("hasta mañana", "Hasta luego."),
        ("adiós", "Hasta luego."),
        ("perfecto", "De acuerdo."),
        ("genial", "De acuerdo."),
        ("vale", "De acuerdo."),
    ],
)
def test_respuesta_fija_segun_el_tipo_de_cortesia(text, expected):
    assert small_talk_answer(text) == expected


@pytest.mark.parametrize("text", ["hola", "holaa", "hola gerar", "good morning", "buen día", "saludos", "hola, perfecto", "buen día, genial"])
def test_saludos_responden_con_la_presentacion_en_castellano(text):
    answer = small_talk_answer(text)
    assert answer.startswith("¡Hola! Soy el Cerebro de GerarAI")
    assert "Hello" not in answer


# Un ejemplo por token: repetido muchas veces y cerrado con una letra suelta, la regex
# tiene que fallar rápido (ReDoS: dos tokens que casan con el mismo texto explotan 2^n).
TOKEN_SAMPLES = [
    "hola", "holaaa", "buenas", "buenos días", "buenas tardes", "buenas noches", "hey", "hi",
    "hello", "qué tal", "cómo estás", "estás", "gracias", "muchas gracias", "ok", "vale",
    "adiós", "hasta luego", "buen día", "saludos", "ey", "perfecto", "genial", "estupendo",
    "fenomenal", "guay", "entendido", "de acuerdo", "de nada", "thanks", "thank you", "thx",
    "good morning", "good night", "bye", "chao", "ciao", "hasta mañana", "hasta pronto",
    "jaja", "jejeje", "gerar", "gerarai", "cerebro", "👍", "✅",
]


@pytest.mark.parametrize("sample", TOKEN_SAMPLES)
def test_sin_redos_con_cada_token_repetido(sample):
    import time

    assert SMALL_TALK_RE.match(" ".join([sample] * 40))
    # 24 repeticiones primero: con un solapamiento ya son segundos y el test falla en vez de colgarse.
    for text in (" ".join([sample] * 24) + " x", (sample + " ") * 5000 + "x"):
        started = time.perf_counter()
        assert SMALL_TALK_RE.match(text) is None
        assert time.perf_counter() - started < 0.5, sample


def test_saludo_con_marcas_dobles():
    assert SMALL_TALK_RE.match("¿¿hola??")
    assert SMALL_TALK_RE.match("¡¡buenas!!")
    assert SMALL_TALK_RE.match("¿ ¿ hola ?")


def test_nos_vemos_es_despedida():
    assert SMALL_TALK_RE.match("nos vemos")
    assert small_talk_answer("nos vemos") == "Hasta luego."


def test_risa_sola_no_presenta_el_cerebro():
    assert small_talk_answer("jajaja") == "😄"
    assert small_talk_answer("jejeje") == "😄"


def test_emoji_solo_no_presenta_el_cerebro():
    assert small_talk_answer("👍") == "👍"


def test_risa_ji_es_small_talk():
    # _LAUGH_ONLY_RE aceptaba "ji" pero SMALL_TALK_RE no casaba "jijiji":
    # rama muerta (auditor PR #7351). Ahora casa y responde risa.
    assert SMALL_TALK_RE.match("jijiji")
    assert small_talk_answer("jijiji") == "😄"


def test_emoji_negativo_no_recibe_pulgar():
    assert small_talk_answer("😡") == "Lo siento. ¿Qué ha pasado?"
    assert small_talk_answer("😭") == "Lo siento. ¿Qué ha pasado?"
    assert small_talk_answer("👎") == "Lo siento. ¿Qué ha pasado?"
    assert small_talk_answer("👍") == "👍"


def test_cortesias_naturales_son_small_talk():
    # Cobertura de cortesias habituales que caian al LLM (benchmark: 12
    # llamadas indebidas). Todas casan y responden cortesia fija, sin LLM.
    saludos = ("holi", "muy buenas")
    gracias = ("gracias de antemano", "muchísimas gracias", "mil gracias", "te lo agradezco")
    despedidas = ("nos vemos luego", "un saludo")
    deseos = ("buen provecho", "que pases buen dia", "igualmente")
    for question in saludos + gracias + despedidas + deseos + ("recibido",):
        assert SMALL_TALK_RE.match(question), question
    for question in gracias:
        assert small_talk_answer(question) == "De nada.", question
    for question in despedidas:
        assert small_talk_answer(question) == "Hasta luego.", question
    for question in deseos:
        assert small_talk_answer(question) == "¡Gracias, igualmente!", question
    assert small_talk_answer("recibido") == "De acuerdo."


def test_cortesias_naturales_segunda_oleada():
    # Segunda oleada (benchmark: 20 llamadas indebidas mas): muletillas de
    # reconocimiento, disculpas solas y risa "xd" son small talk sin LLM.
    acks = ("bueno", "bueno vale", "ah vale", "ah ok", "venga", "exacto",
            "correcto", "claro", "claro que si", "eso es", "ya esta", "listo")
    gracias = ("muchas gracias de antemano", "pues gracias", "venga gracias")
    disculpas = ("lo siento", "perdona", "perdón", "disculpa")
    for question in acks + gracias + disculpas + ("xd", "XD"):
        assert SMALL_TALK_RE.match(question), question
    for question in acks:
        assert small_talk_answer(question) == "De acuerdo.", question
    for question in gracias:
        assert small_talk_answer(question) == "De nada.", question
    for question in disculpas:
        assert small_talk_answer(question) == "No pasa nada.", question
    assert small_talk_answer("xd") == "😄"
    assert small_talk_answer("XD") == "😄"


def test_bueno_es_ack_no_saludo():
    # «bueno» es muletilla de reconocimiento; «buenas» sigue siendo saludo.
    assert small_talk_answer("bueno") == "De acuerdo."
    assert small_talk_answer("buenas").startswith("¡Hola!")


def test_cortesias_naturales_tercera_oleada():
    # Tercera oleada: intensificador de disculpa, cierre de tema "nada" y
    # acks alargados (oka, okaa, valee) son small talk sin LLM.
    disculpas = ("lo siento mucho", "lo siento muchísimo")
    cierres = ("pues nada", "nada", "nada nada", "vale pues nada", "bueno pues nada")
    acks = ("oka", "okaa", "valee")
    for question in disculpas + cierres + acks + ("pues nada gracias",):
        assert SMALL_TALK_RE.match(question), question
    for question in disculpas:
        assert small_talk_answer(question) == "No pasa nada.", question
    for question in cierres + acks:
        assert small_talk_answer(question) == "De acuerdo.", question
    assert small_talk_answer("pues nada gracias") == "De nada."
    # «de nada» sigue siendo agradecimiento, no el cierre «nada».
    assert small_talk_answer("de nada") == "De nada."


def test_cortesias_naturales_cuarta_oleada():
    # Cuarta oleada: intensificadores de gracias, elogios al asistente y
    # cierres afectuosos. Las festividades (feliz navidad, buen finde)
    # siguen con el modelo: diseño casual auditado, no se toca.
    gracias = ("gracias de verdad", "mil gracias de verdad", "gracias crack",
               "gracias maquina", "gracias tio", "te doy las gracias",
               "agradecido", "gracias igual")
    elogios = ("te pasaste", "eres grande", "eres el mejor", "buen trabajo",
               "bien hecho", "me encanta", "me gusta", "me sirve",
               "me has ayudado mucho", "muy amable", "que amable",
               "eres un crack", "eres una maquina")
    despedidas = ("un abrazo", "un fuerte abrazo", "besos", "me voy",
                  "me voy a dormir")
    deseos = ("cuidate", "que estes bien", "suerte", "buena suerte",
              "descansa", "a dormir")
    for question in gracias + elogios + despedidas + deseos:
        assert SMALL_TALK_RE.match(question), question
    for question in gracias:
        assert small_talk_answer(question) == "De nada.", question
    for question in elogios:
        assert small_talk_answer(question) == "¡Gracias!", question
    for question in despedidas:
        assert small_talk_answer(question) == "Hasta luego.", question
    for question in deseos:
        assert small_talk_answer(question) == "¡Gracias, igualmente!", question


def test_cortesias_naturales_quinta_oleada():
    # Quinta oleada: cierres, disculpas por tardanza, reciprocidad y
    # reencuentros. Cada grupo fija su respuesta; «a ti por ayudarme» y
    # «ya volví» siguen con el modelo (ambiguos), igual que las festividades.
    cierres = ("eso es todo", "eso era todo", "nada mas", "solo era eso",
               "era solo eso", "por supuesto", "sin problema",
               "no hay problema", "tranquilo", "tranquila")
    gracias = ("gracias a ti", "gracias por todo", "mil gracias por todo",
               "gracias por tu paciencia", "muchas gracias por tu ayuda")
    despedidas = ("hasta la proxima", "hasta la próxima", "chau")
    deseos = ("un placer", "encantado", "encantada", "lo mismo digo",
              "lo mismo te deseo", "igual para ti")
    disculpas = ("perdona la tardanza", "perdona el retraso",
                 "disculpa las molestias")
    reencuentros = ("hola de nuevo", "hola otra vez")
    for question in (cierres + gracias + despedidas + deseos + disculpas
                     + reencuentros):
        assert SMALL_TALK_RE.match(question), question
    for question in cierres:
        assert small_talk_answer(question) == "De acuerdo.", question
    for question in gracias:
        assert small_talk_answer(question) == "De nada.", question
    for question in despedidas:
        assert small_talk_answer(question) == "Hasta luego.", question
    for question in deseos:
        assert small_talk_answer(question) == "¡Gracias, igualmente!", question
    for question in disculpas:
        assert small_talk_answer(question) == "No pasa nada.", question
    for question in reencuentros:
        assert "Cerebro de GerarAI" in small_talk_answer(question), question
    # Ambiguas: no son cortesía fija.
    for question in ("a ti por ayudarme", "ya volvi", "estoy de vuelta"):
        assert not SMALL_TALK_RE.match(question), question
    # Con pregunta real detrás no es small talk.
    for question in ("sin problema, que es el PER", "por supuesto cuanto vale AAPL",
                     "un placer, resume mi cartera"):
        assert not SMALL_TALK_RE.match(question), question


def test_cortesias_naturales_sexta_oleada():
    # Sexta oleada: acuses de comprensión, aprobaciones, agradecimientos largos,
    # deseos de descanso y despedidas con «hablamos». Las festividades («feliz
    # lunes», «buena semana») y las dudosas («vaya», «todo bien», «hecho») siguen
    # con el modelo.
    gracias = ("gracias por responder", "gracias por contestar", "te lo agradezco mucho",
               "muy agradecido", "muy agradecida", "gracias de corazon", "muy bien gracias",
               "perfect thanks", "thanks a lot", "gracias por tu respuesta")
    acks = ("muy bien", "de lujo", "brutal", "espectacular", "increible", "que bien",
            "que bueno", "me parece bien", "me parece perfecto", "me parece genial",
            "todo claro", "queda claro", "clarisimo", "ya veo", "ya lo veo",
            "ya entiendo", "lo entiendo", "comprendo", "ya lo tengo", "anotado",
            "apuntado", "sounds good", "got it", "cool", "nice", "great", "perfect")
    deseos = ("que descanses", "dulces sueños", "cuidate mucho", "que tengas buen dia",
              "que tengas un buen dia")
    despedidas = ("nos hablamos", "hablamos", "see you")
    for question in gracias + acks + deseos + despedidas:
        assert SMALL_TALK_RE.match(question), question
    for question in gracias:
        assert small_talk_answer(question) == "De nada.", question
    for question in acks:
        assert small_talk_answer(question) == "De acuerdo.", question
    for question in deseos:
        assert small_talk_answer(question) == "¡Gracias, igualmente!", question
    for question in despedidas:
        assert small_talk_answer(question) == "Hasta luego.", question
    for question in ("vaya", "todo bien", "hecho", "feliz lunes", "buena semana",
                     "feliz dia", "que bien suena"):
        assert not SMALL_TALK_RE.match(question), question
    for question in ("muy bien, que es el PER", "cool cuanto vale AAPL",
                     "hablamos de mi cartera", "ya veo mis posiciones",
                     "queda claro que es un ETF?"):
        assert not SMALL_TALK_RE.match(question), question
