"""Cerebro único de GerarAI: piezas comunes de los tres endpoints de consulta.

Comparten este servicio ``/api/chat``, ``/api/knowledge/chat`` y
``/api/research/assistant``:

- Contexto de página explícito (la pastilla "Viendo X" del cliente): el
  ticker viaja como texto y la Company se resuelve EN SERVIDOR contra el catálogo global; las consultas
  de contenido privado posteriores van acotadas por ``tenant_id``. El
  cliente nunca manda IDs de base de datos.
- Marca y voz: saludos y rutas degradadas en castellano natural, siempre
  con la marca GerarAI.
- Solo lectura: el cerebro no escribe memoria ni estado desde el chat
  (``maybe_write_from_chat`` quedó retirado del camino de consulta).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import Company
from app.services.company_resolver import resolve_company

BRAND_NAME = "GerarAI"

_GREETING_TOKEN = (
    r"hola|holi|(?:muy\s+)?buenas|buenos d[ií]as|buenas tardes|buenas noches|"
    r"hey|hi|hello|"
    r"qu[eé]\s+tal|c[oó]mo\s+est[aá]s|est[aá]s|"
    r"gracias(?:\s+de\s+antemano)?|muchas\s+gracias(?:\s+de\s+antemano)?|much[ií]simas\s+gracias|"
    r"mil\s+gracias|te\s+lo\s+agradezco|oka*|vale+|"
    r"adi[oó]s|hasta\s+luego"
)
# Cortesías que no son el saludo canónico: sin pregunta, no hay nada que buscar.
_COURTESY_TOKEN = (
    r"buen\s+d[ií]a|saludos|un\s+saludo|ey|perfecto|genial|estupendo|fenomenal|guay|"
    r"entendido|recibido|de\s+acuerdo|de\s+nada|thanks|thank\s+you|thx|"
    r"good\s+(?:morning|afternoon|evening|night)|bye|chao|ciao|"
    r"hasta\s+(?:ma[ñn]ana|pronto)|nos\s+vemos(?:\s+luego)?|"
    r"buen\s+provecho|que\s+pases\s+buen\s+d[ií]a|igualmente|"
    r"bueno|ah|venga|pues|exacto|correcto|claro(?:\s+que\s+s[ií])?|eso\s+es|"
    r"ya\s+est[aá]|listo|lo\s+siento(?:\s+much(?:o|[ií]simo))?|perd[oó]na?|disculpa|nada|"
    r"de\s+verdad|crack|m[aá]quina|t[ií]o|igual|te\s+doy\s+las\s+gracias|agradecido|"
    r"te\s+pasaste|eres\s+(?:un\s+|una\s+)?(?:crack|m[aá]quina|grande|el\s+mejor|la\s+mejor)|"
    r"buen\s+trabajo|bien\s+hecho|me\s+encanta|me\s+gusta|me\s+sirve|"
    r"me\s+has\s+ayudado(?:\s+mucho)?|(?:muy|qu[eé])\s+amable|"
    r"un\s+(?:fuerte\s+)?abrazo|besos|me\s+voy(?:\s+a\s+dormir)?|"
    r"que\s+est[eé]s\s+bien|cu[ií]date|(?:buena\s+)?suerte|descansa|a\s+dormir|"
    r"(?:ja|je|ji){2,}|x+d+|gerar(?:ai)?|cerebro|"
    r"eso\s+(?:es|era)\s+todo|nada\s+m[aá]s|(?:solo\s+era|era\s+solo)\s+eso|"
    r"por\s+supuesto|sin\s+problema|no\s+hay\s+problema|no\s+pasa\s+nada|tranquil[oa]|"
    r"un\s+placer|encantad[oa]|lo\s+mismo\s+(?:digo|te\s+deseo)|igual\s+para\s+ti|"
    r"gracias\s+a\s+ti|hasta\s+la\s+pr[oó]xima|chau|hola\s+(?:de\s+nuevo|otra\s+vez)|"
    r"perd[oó]na?\s+(?:la\s+tardanza|el\s+retraso)|disculpa\s+las\s+molestias|"
    r"(?:mil\s+|muchas\s+)?gracias\s+por\s+(?:todo|tu\s+paciencia|tu\s+ayuda|la\s+ayuda|responder|contestar|tu\s+respuesta)|"
    r"gracias\s+de\s+coraz[oó]n|muy\s+agradecid[oa]|te\s+lo\s+agradezco\s+mucho|thanks\s+a\s+lot|perfect|"
    r"muy\s+bien|de\s+lujo|brutal|espectacular|incre[ií]ble|qu[eé]\s+bien|qu[eé]\s+bueno|"
    r"me\s+parece\s+(?:bien|perfecto|genial)|todo\s+claro|queda\s+claro|clar[ií]simo|"
    r"ya\s+(?:lo\s+)?veo|(?:ya\s+)?lo\s+entiendo|ya\s+entiendo|comprendo|ya\s+lo\s+tengo|"
    r"anotado|apuntado|sounds\s+good|got\s+it|cool|nice|great|"
    r"que\s+descanses|dulces\s+sue[ñn]os|cu[ií]date\s+mucho|que\s+tengas\s+(?:un\s+)?buen\s+d[ií]a|"
    r"(?:nos\s+)?hablamos|see\s+you|"
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF]+"
)
# Los tokens son excluyentes entre sí (ningún texto casa con dos): si no, el grupo repetido
# de SMALL_TALK_RE explora 2^n repartos (ReDoS). «hola+» sustituye a «hola», no se suma.
_SMALL_TALK_TOKEN = rf"{_GREETING_TOKEN.replace('hola|', 'hola+|', 1)}|{_COURTESY_TOKEN}"
# Saludos compuestos: "hola, buenos dias", "hola que tal", "buenas!", "perfecto, gracias".
# Las marcas de apertura pueden venir dobladas ("¿¿hola??", "¡¡buenas!!") o
# ausentes: «*» las admite todas; [¿¡] y \s son disjuntos, sin ambigüedad.
SMALL_TALK_RE = re.compile(
    rf"^\s*(?:[¿¡]\s*)*(?:{_SMALL_TALK_TOKEN})(?:[\s!.,¡¿?]+(?:{_SMALL_TALK_TOKEN}))*"
    r"[\s!.,¡¿?]*$",
    re.IGNORECASE,
)
# Saludo inicial seguido de una pregunta real: se retira para que el resto
# del enrutado (capacidades, cartera, empresa) vea la pregunta.
LEADING_GREETING_RE = re.compile(
    rf"^\s*(?:[¿¡]\s*)?(?:(?:{_GREETING_TOKEN})[\s!.,¡¿?]+)+",
    re.IGNORECASE,
)

_SMALL_TALK_ANSWER = (
    f"¡Hola! Soy el Cerebro de {BRAND_NAME}. Puedo responder a cualquier "
    "tema y, además, tengo acceso a tu cartera, tus tesis, tu research y tus "
    "documentos. Pregúntame lo que quieras."
)
_SMALL_TALK_ANSWER_EN = (
    f"Hi! I'm {BRAND_NAME}'s Brain. I can answer any topic and I also have "
    "access to your portfolio, your theses, your research and your documents. "
    "Ask me anything."
)


_THANKS_RE = re.compile(
    r"\b(?:gracias(?:\s+de\s+antemano)?|muchisimas\s+gracias|mil\s+gracias|"
    r"te\s+lo\s+agradezco|te\s+doy\s+las\s+gracias|agradecido|thanks|thank you|"
    r"gracias\s+de\s+corazon|muy\s+agradecid[oa]|"
    r"thx|de nada)\b"
)
_BYE_RE = re.compile(
    r"\b(?:adios|hasta (?:luego|manana|pronto)|hasta\s+la\s+proxima|chau|nos\s+vemos|(?:nos\s+)?hablamos|see\s+you|un\s+saludo|"
    r"un\s+(?:fuerte\s+)?abrazo|besos|me\s+voy|bye|chao|ciao)\b"
)
_ACK_RE = re.compile(
    r"\b(?:oka*|vale+|perfecto|genial|estupendo|fenomenal|guay|entendido|recibido|"
    r"de acuerdo|bueno|ah|venga|pues|exacto|correcto|claro(?:\s+que\s+si)?|"
    r"eso\s+es|ya\s+esta|listo|nada|por\s+supuesto|sin\s+problema|no\s+hay\s+problema|"
    r"eso\s+era\s+todo|solo\s+era\s+eso|era\s+solo\s+eso|tranquil[oa]|muy\s+bien|de\s+lujo|brutal|"
    r"espectacular|increible|que\s+(?:bien|bueno)|me\s+parece\s+(?:bien|perfecto|genial)|"
    r"todo\s+claro|queda\s+claro|clarisimo|ya\s+(?:lo\s+)?veo|(?:ya\s+)?lo\s+entiendo|"
    r"ya\s+entiendo|comprendo|ya\s+lo\s+tengo|anotado|apuntado|sounds\s+good|got\s+it|"
    r"cool|nice|great|perfect)\b"
)
# Buenos deseos («buen provecho», «que pases buen día», «igualmente»): la
# cortesía breve los devuelve; no hay nada que buscar ni que presentar.
_WISH_RE = re.compile(
    r"\b(?:buen\s+provecho|que\s+pases\s+buen\s+dia|igualmente|"
    r"que\s+estes\s+bien|cuidate|(?:buena\s+)?suerte|descansa|a\s+dormir|"
    r"un\s+placer|encantad[oa]|lo\s+mismo\s+(?:digo|te\s+deseo)|igual\s+para\s+ti|que\s+descanses|dulces\s+suenos|"
    r"cuidate\s+mucho|que\s+tengas\s+(?:un\s+)?buen\s+dia)\b"
)
# Disculpa sola («lo siento», «perdona», «disculpa»): cortesía breve que
# quita hierro; como prefijo de una pregunta no casa la regex completa.
_APOLOGY_RE = re.compile(
    r"\b(?:lo\s+siento(?:\s+much(?:o|isimo))?|perdona?|disculpa)\b"
)
# Elogio directo al asistente («buen trabajo», «eres un crack», «me encanta»):
# se agradece breve, igual que «De nada.».
_PRAISE_RE = re.compile(
    r"\b(?:te\s+pasaste|eres\s+(?:un\s+|una\s+)?(?:crack|maquina|grande|"
    r"el\s+mejor|la\s+mejor)|buen\s+trabajo|bien\s+hecho|me\s+encanta|"
    r"me\s+gusta|me\s+sirve|me\s+has\s+ayudado(?:\s+mucho)?|"
    r"(?:muy|que)\s+amable)\b"
)
# Risa sola («jajaja», «jeje») y mensaje solo de emojis: la presentación
# completa del Cerebro queda fuera de lugar a mitad de conversación; se
# responde con una cortesía breve, tan mínima como «De nada.».
_LAUGH_ONLY_RE = re.compile(r"^(?:(?:ja|je|ji){2,}|x+d+)$")
_EMOJI_CHAR_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
# Emojis de valencia negativa: un «👍» ante un «😡» o un «😭» es un tono
# equivocado; la cortesía breve es empática, tan mínima como el resto.
_NEGATIVE_EMOJI_RE = re.compile(
    "[\U0001F621\U0001F620\U0001F92C\U0001F624\U0001F622\U0001F62D"
    "\U0001F61E\U0001F614\U0001F61F\U0001F629\U0001F62B\U0001F494"
    "\U0001F625\U0001F630\U0001F628\U0001F631\U0001F44E\U0001F97A"
    "\u2639\u2641]"
)


def small_talk_answer(question: str) -> str:
    """Respuesta fija de cortesía, con la marca GerarAI.

    Idioma: el de la petición (``app.core.i18n.current_language``). Con el
    flag i18n apagado siempre es español, byte a byte como antes; con locale
    EN la cortesía fija ya no llega en español a una UI en inglés.
    """
    from app.core.i18n import current_language

    en = current_language() == "en"
    normalized = "".join(
        char for char in unicodedata.normalize("NFD", question.lower())
        if unicodedata.category(char) != "Mn"
    ).strip(" \t\n!.,¡¿?")
    if _LAUGH_ONLY_RE.fullmatch(normalized.replace(" ", "")):
        return "😄"
    if normalized and not re.search(r"[0-9a-z]", normalized) and _EMOJI_CHAR_RE.search(normalized):
        if _NEGATIVE_EMOJI_RE.search(normalized):
            return "Sorry. What happened?" if en else "Lo siento. ¿Qué ha pasado?"
        return "👍"
    if _THANKS_RE.search(normalized):
        return "You're welcome." if en else "De nada."
    if _BYE_RE.search(normalized):
        return "See you later." if en else "Hasta luego."
    if _WISH_RE.search(normalized):
        return "Thanks, you too!" if en else "¡Gracias, igualmente!"
    if _PRAISE_RE.search(normalized):
        return "Thanks!" if en else "¡Gracias!"
    if _APOLOGY_RE.search(normalized):
        return "No worries." if en else "No pasa nada."
    if _ACK_RE.search(normalized) and not re.search(
        r"\bhola+\b|\bbuenas\b|\bbuenos\b|\bbuen\b", normalized
    ):
        return "Got it." if en else "De acuerdo."
    return _SMALL_TALK_ANSWER_EN if en else _SMALL_TALK_ANSWER


@dataclass(frozen=True)
class ResolvedPageContext:
    """Contexto de página ya resuelto en servidor.

    ``company`` es None cuando el ticker de la página no existe en el master
    global: el eco al cliente lo dice (la pastilla muestra la etiqueta,
    no una empresa inventada).
    """

    path: str
    label: str
    ticker: str | None
    company: Company | None

    def echo(self) -> dict:
        return {
            "path": self.path,
            "label": self.label,
            "ticker": self.ticker,
            "company_name": self.company.name if self.company else None,
            "company_resolved": self.company is not None,
        }


def resolve_page_context(db: Session, page) -> ResolvedPageContext | None:
    """Resuelve el contexto de página de la petición contra el master.

    ``page`` es el esquema ``ChatPageContext`` (o None). La resolución del
    ticker usa ``resolve_company`` contra el catálogo global Company. Esto
    no concede acceso a contenido privado: tesis, posiciones y memorias
    se consultan después con la sesión tenant-scoped. Un ticker inexistente
    no crea una empresa ni autoriza datos.
    """
    if page is None:
        return None
    ticker = (page.ticker or "").strip().upper() or None
    company = resolve_company(db, ticker) if ticker else None
    label = (page.label or "").strip() or (company.name if company else None) or ticker or page.path
    return ResolvedPageContext(
        path=page.path,
        label=label,
        ticker=company.ticker if company else ticker,
        company=company,
    )
