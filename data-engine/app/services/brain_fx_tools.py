"""Herramienta de divisas del Cerebro: tipo de cambio oficial del BCE, con cita.

Responde preguntas de tipo de cambio («¿a cómo está el euro-dólar?»,
«cuántos euros son 100 dólares», «GBP/EUR», «exchange rate dollar euro»...)
con el tipo oficial diario del BCE (eurofxref, sin clave), pedido EN VIVO en
el momento de la pregunta. Composición DETERMINISTA (sin LLM): el tipo con
su fecha y su fuente; nunca una cifra sin fecha. Si el BCE no responde, el
respaldo es el último tipo oficial guardado del tenant (misma fuente BCE,
fecha declarada y aviso de posible desfase): avisar en vez de ocultar.

Fail-closed: si la pregunta no es de divisas, o el BCE no responde y no hay
tipo guardado del par, devuelve ``None`` y la pregunta sigue a la ruta de
datos guardados, con el aviso de fallo en vivo (``LIVE_FAILURES``) ya
cableado en ``chat_service.answer``.

Las preguntas de conversión de la cartera (qué tipo se usó en una compra,
valoración, aportaciones, IRPF) NO son de esta herramienta: las responden
las rutas de cuenta con el tipo guardado de cada operación.
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.i18n import current_language_is_english as _english
from app.schemas import ChatResponse
from app.services.brain_live_tools import LIVE_FAILURES, _live_calls_allowed
from app.services.connectors.ecb import ECBClient
from app.services.portfolio_fx_service import MAX_FX_AGE_DAYS, PortfolioFXService

logger = logging.getLogger(__name__)

_FX_TIMEOUT_SECONDS = 8.0

#: URL pública del tipo oficial diario del BCE (la misma que usa el refresco).
_ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"

#: Nombres de la fuente para citar. El refresco guarda source="ECB" (y el
#: conector de tipos no-BCE guarda nombres propios para GEL/TWD).
_ECB_NAME = "BCE (Banco Central Europeo), tipo oficial diario"
_ECB_NAME_EN = "ECB (European Central Bank), daily reference rate"

# Divisas que la herramienta reconoce por nombre o código. El BCE publica
# todas contra el euro; pares cruzados se calculan a través del euro.
# Códigos que son palabras corrientes (TRY, CAD, AUD, RON, ISK) van SIN
# (?i): solo casan en mayúsculas, para que «try the...» no enrute a liras.
_CURRENCIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:euros?|eur)\b"), "EUR"),
    (re.compile(r"(?i)\b(?:d[oó]lar(?:es)?|dollar(?:s)?|usd|bucks?)\b"), "USD"),
    (re.compile(r"(?i)\b(?:libras?(?:\s+esterlinas?)?|pounds?|gbp)\b"), "GBP"),
    (re.compile(r"(?i)\b(?:yen(?:es)?|jpy)\b"), "JPY"),
    (re.compile(r"(?i)\b(?:francos?(?:\s+suizos?)?|swiss\s+francs?|chf)\b"), "CHF"),
    (re.compile(r"(?i)\b(?:yuan(?:es)?|renminbi)\b"), "CNY"),
    (re.compile(r"(?i)\b(?:d[oó]lar(?:es)?\s+canadienses?|canadian\s+dollars?)\b"), "CAD"),
    (re.compile(r"(?i)\b(?:d[oó]lar(?:es)?\s+australianos?|australian\s+dollars?)\b"), "AUD"),
    (re.compile(r"(?i)\b(?:coronas?\s+suecas?|swedish\s+kron\w*)\b"), "SEK"),
    (re.compile(r"(?i)\b(?:coronas?\s+noruegas?|norwegian\s+kron\w*)\b"), "NOK"),
    (re.compile(r"(?i)\b(?:coronas?\s+danesas?|danish\s+kron\w*)\b"), "DKK"),
    (re.compile(r"(?i)\b(?:real(?:es)?\s+brasile[ñn]os?|brazilian\s+real)\b"), "BRL"),
    (re.compile(r"(?i)\b(?:pesos?\s+mexicanos?|mexican\s+pesos?)\b"), "MXN"),
    (re.compile(r"(?i)\b(?:liras?\s+turcas?|turkish\s+liras?)\b"), "TRY"),
    (re.compile(r"(?i)\b(?:rupias?(?:\s+indias?)?|indian\s+rupees?)\b"), "INR"),
    (re.compile(r"(?i)\b(?:rands?|south\s+african\s+rands?)\b"), "ZAR"),
    # «won» suelto NO casa: en inglés es un verbo corriente («we won the
    # exchange rate dispute») y enrutaría a wones coreanos. Con calificador,
    # plural o código ISO sí.
    (re.compile(r"(?i)\b(?:wons|wones|won\s+(?:sur)?coreanos?|south\s+korean\s+wons?)\b"), "KRW"),
    # Códigos ISO de las divisas sin nombre arriba: SOLO mayúsculas. (?i) en
    # Python es global al patrón, no por rama: un código en la misma regex
    # que un nombre casaría también en minúscula («try the...» → TRY).
    (
        re.compile(
            r"\b(?:CNY|CAD|AUD|SEK|NOK|DKK|BRL|MXN|TRY|INR|ZAR|KRW|"
            r"BGN|CZK|HUF|PLN|RON|ISK|HKD|IDR|ILS|MYR|NZD|PHP|SGD|THB)\b"
        ),
        "",
    ),
)

#: Intención de tipo de cambio: par explícito, «tipo de cambio», o una
#: pregunta de valor/cantidad sobre una divisa (sin empresa que cotizar).
#: Palabras de divisa con intención de tipo (nombres, no códigos sueltos).
#: Palabras de divisa con intención de tipo (nombres, no códigos sueltos).
#: Plurales incluidos: «wones», «dólares», «libras»...
_FX_WORD = (
    r"(?:d[oó]lar(?:es)?|euros?|libras?|yen(?:es)?|francos?|coronas?|yuan(?:es)?|"
    r"real(?:es)?|pesos?|liras?|rupias?|rands?|wons?)"
)
_FX_CODE = (
    r"(?:eur|usd|gbp|jpy|chf|cny|cad|aud|sek|nok|dkk|brl|mxn|inr|zar|krw|"
    r"bgn|czk|huf|pln|isk|hkd|idr|ils|myr|nzd|php|sgd|thb)"
)
# TRY y RON van fuera de _FX_CODE: «try»/«ron» en minúscula son palabras
# corrientes; sus pares se piden con el nombre («lira turca») o en
# mayúsculas por la puerta de _CURRENCIES + «tipo de cambio».
_FX_ASK_RE = re.compile(
    r"(?i)\b(?:tipo\s+de\s+cambio|exchange\s+rate|" + _FX_CODE + r"\s*[/=-]\s*" + _FX_CODE + r"|"
    r"euro\s*-?\s*d[oó]lar|eurod[oó]lar|"
    # «a cómo está el dólar / la libra», «cómo va el euro», «how is the
    # dollar doing», «cuánto vale un dólar / el euro», «how much is a euro».
    # Plurales incluidos: «¿a cómo están LOS wons surcoreanos?».
    r"a\s+c[oó]mo\s+(?:est[aá]n?|estaba\w*|estuvo)\s+(?:el|la|los|las)\s+(?:\w+\s+){0,2}" + _FX_WORD + r"|"
    r"what\s+was\s+the\s+\w+\s*(?:to|-)\s*\w+\s+(?:rate|exchange)|"
    + r"c[oó]mo\s+va\s+(?:el|la|los|las)\s+(?:\w+\s+){0,2}"
    + _FX_WORD
    + r"|"
    r"how\s+(?:is|does)\s+the\s+(?:dollar|euro|pound|yen|franc|kron\w*|yuan|peso|lira|rupee|rand|won)|"
    + r"cu[aá]nto\s+vale\w*\s+(?:un|una|el|la)\s+(?:\w+\s+){0,2}"
    + _FX_WORD
    + r"|"
    r"how\s+much\s+is\s+(?:a|one|the)\s+(?:dollar|euro|pound|yen|franc|kron\w*|yuan|peso|lira|rupee|rand|won)|"
    # Conversión de cantidad: «cuántos euros son 100 dólares», «100 usd a
    # euros», «convert 50 pounds to euros».
    r"cu[aá]ntos?\s+\w+\s+son|"
    r"\b\d+(?:[.,]\d+)?\s*(?:d[oó]lar(?:es)?|euros?|libras?|yen(?:es)?|francos?|usd|eur|gbp|jpy|chf)\s+"
    r"(?:a|en|to|in|son)\b|"
    r"convert\s+\d+(?:[.,]\d+)?\s*\w*\s*(?:to|into)\b)\b"
)

#: Divisa en otra divisa sin cantidad («a canadian dollar in euros», «un
#: dólar canadiense en euros», «pounds to dollars»). SOLO nombres que
#: _CURRENCIES resuelve de forma inequívoca: «won», «real» o «peso» sueltos
#: no son divisas soportadas y convertían frases ajenas («we won the game
#: in dollars», «the real estate market in euros») en un par inventado.
#: Además esta puerta exige el par completo resuelto (ver answer_fx_question).
_FX_PAIR_WORD = (
    r"d[oó]lar(?:es)?(?:\s+(?:canadienses?|australianos?))?|euros?|"
    r"libras?(?:\s+esterlinas?)?|yen(?:es)?|francos?(?:\s+suizos?)?|yuan(?:es)?|"
    r"pesos?\s+mexicanos?|liras?\s+turcas?|rupias?(?:\s+indias?)?|"
    r"real(?:es)?\s+brasile[ñn]os?|coronas?\s+(?:suecas?|noruegas?|danesas?)|"
    r"won(?:es)?\s+(?:sur)?coreanos?|rands?|"
    r"dollars?|pounds?|swiss\s+francs?|canadian\s+dollars?|australian\s+dollars?|"
    r"mexican\s+pesos?|turkish\s+liras?|indian\s+rupees?|brazilian\s+real|"
    r"swedish\s+kron\w*|norwegian\s+kron\w*|danish\s+kron\w*|south\s+korean\s+wons?"
)
_FX_PAIR_ASK_RE = re.compile(
    r"(?i)\b(?:" + _FX_PAIR_WORD + r")\s+(?:\w+\s+){0,2}"
    r"(?:a|en|in|to)\s+(?:\w+\s+){0,2}(?:" + _FX_PAIR_WORD + r")\b"
)

#: Lo que NO es una consulta de tipo de cambio sino de la cuenta: el tipo
#: aplicado a operaciones o valoraciones del tenant. Esas preguntas las
#: responden las rutas de cuenta con el tipo guardado de cada fecha.
_FX_EXCLUDE_RE = re.compile(
    r"(?i)\b(?:cartera|portfolio|posici[oó]n|holdings?|"
    # Operaciones del tenant en cualquier número, tiempo e idioma:
    # compra/compras/compré/comprado/comprar, purchase/purchases/bought...
    r"compr\w*|vend\w*|buy|bought|sell|sold|purchas\w*|"
    r"aport\w*|plan|irpf|modelo\s+720|declaraci[oó]n|tax|"
    r"coste|cost\s+basis|valoraci[oó]n|valuaci[oó]n|"
    # «qué tipo me usaste / aplicaste / aplicó»: pregunta de cuenta.
    r"usad\w*|usaste|usaron|used|aplic\w*|appl\w*)\b"
)

#: Cantidad opcional delante de una divisa: «100 dólares», «1.000,50 eur».
_AMOUNT_RE = re.compile(
    r"(?i)(?P<amount>\d+(?:[.,]\d+)?)\s*"
    r"(?P<currency>d[oó]lar(?:es)?|euros?|libras?(?:\s+esterlinas?)?|yen(?:es)?|francos?(?:\s+suizos?)?|"
    r"usd|eur|gbp|jpy|chf)\b"
)

_RATE_PLACES = Decimal("0.0001")
_AMOUNT_PLACES = Decimal("0.01")


def _currencies_in(text: str) -> list[str]:
    """Divisas mencionadas, sin duplicados y en orden de aparición.

    Un nombre largo («dólares canadienses») contiene al genérico («dólares»):
    la divisa es una, no dos, y el match interno se descarta; si no,
    «cuántos dólares canadienses son 100 euros» saldría como par (CAD, USD).
    """
    spans: list[tuple[int, int, str]] = []
    for pattern, code in _CURRENCIES:
        match = pattern.search(text)
        if match is None:
            continue
        resolved = code or match.group(0).upper()
        spans.append((match.start(), match.end(), resolved))
    hits: list[tuple[int, str]] = []
    for start, end, resolved in sorted(spans):
        contained = any(
            other_start <= start and end <= other_end and (other_start, other_end) != (start, end)
            for other_start, other_end, _ in spans
        )
        if not contained and all(resolved != seen for _, seen in hits):
            hits.append((start, resolved))
    return [code for _, code in hits]


def _pair(text: str) -> tuple[str, str] | None:
    """Par (desde, hacia) de la pregunta, o None si no hay divisa.

    Con dos divisas mencionadas se respeta el orden de aparición; con una
    sola divisa distinta del euro el par es divisa → EUR (pregunta típica:
    «¿a cómo está el dólar?»); con solo «euro» el par de referencia es
    EUR → USD, el cruce que mira un inversor europeo.
    """
    currencies = _currencies_in(text)
    if not currencies:
        return None
    if len(currencies) == 1:
        if currencies[0] == "EUR":
            return ("EUR", "USD")
        return (currencies[0], "EUR")
    return (currencies[0], currencies[1])


_MONTHS: dict[str, int] = {
    "enero": 1,
    "febrero": 2,
    "marzo": 3,
    "abril": 4,
    "mayo": 5,
    "junio": 6,
    "julio": 7,
    "agosto": 8,
    "septiembre": 9,
    "setiembre": 9,
    "octubre": 10,
    "noviembre": 11,
    "diciembre": 12,
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}
_EXPLICIT_DATE_RE = re.compile(
    # El año final admite «de 2026» y «2026» a secas («el 3 de enero 2026»).
    r"(?i)\b(?:el\s+)?(?P<day>\d{1,2})\s+de\s+(?P<month>[a-záéíóú]+)(?:\s+(?:de\s+)?(?P<year>\d{4}))?\b|"
    r"\b(?P<month2>[a-z]+)\s+(?P<day2>\d{1,2})(?:,?\s+(?P<year2>\d{4}))?\b"
)
_YESTERDAY_RE = re.compile(r"(?i)\b(?:ayer|yesterday)\b")

#: Pasado marcado por el verbo o por «ayer»: con él, una fecha sin año ya
#: pasada es la de ESTE año («¿a cómo estaba el euro el 1 de noviembre?»).
_PAST_TENSE_RE = re.compile(r"(?i)\b(?:estaba\w*|estuvo|was|were|ayer|yesterday|val[ií]a|ten[ií]a)\b")

#: Referencia temporal que esta herramienta NO resuelve: día de la semana,
#: «la semana pasada», año o mes a secas, «hace N días». Con ella presente
#: y sin fecha explícita, responder el tipo de HOY sería inventar la fecha.
_UNRESOLVED_DATE_RE = re.compile(
    r"(?i)\b(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday|"
    r"pasad[ao]s?|last\s+(?:week|month|year)|pr[oó]xim\w*|next|"
    r"hace\s+\d+|\d+\s+(?:days?|weeks?|months?|years?)\s+ago|"
    r"en\s+(?:el\s+)?(?:19|20)\d{2}|in\s+(?:19|20)\d{2}|"
    r"en\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|"
    r"octubre|noviembre|diciembre)|"
    r"in\s+(?:january|february|march|april|may|june|july|august|september|october|"
    r"november|december))\b"
)


def _asked_date(text: str, *, today: date) -> date | None:
    """Fecha pedida en la pregunta («ayer», «el 1 de enero»), o None.

    Una fecha explícita sin año que ya pasó se entiende del año que viene,
    salvo que el pasado esté marcado («estaba», «was», «ayer»): «¿a cómo
    estaba el euro el 1 de noviembre?» en diciembre es el 1-nov de este
    año; «¿a cómo está el dólar el 3 de enero?» es el próximo 3 de enero.
    """
    if _YESTERDAY_RE.search(text):
        return today - timedelta(days=1)
    match = _EXPLICIT_DATE_RE.search(text)
    if match is None:
        return None
    month = _MONTHS.get((match.group("month") or match.group("month2") or "").lower())
    if month is None:
        return None
    raw_year = match.group("year") or match.group("year2")
    try:
        candidate = date(
            int(raw_year) if raw_year else today.year,
            month,
            int(match.group("day") or match.group("day2")),
        )
    except ValueError:
        return None
    if raw_year is None and candidate < today and _PAST_TENSE_RE.search(text) is None:
        candidate = date(candidate.year + 1, candidate.month, candidate.day)
    return candidate


def _amount_in(text: str) -> tuple[Decimal, str] | None:
    """Cantidad + divisa si la pregunta pide convertir una cifra concreta."""
    match = _AMOUNT_RE.search(text)
    if match is None:
        return None
    raw = match.group("amount").replace(",", ".")
    try:
        amount = Decimal(raw)
    except ArithmeticError:
        return None
    if amount <= 0:
        return None
    for pattern, code in _CURRENCIES:
        if pattern.fullmatch(match.group("currency")):
            return (amount, code)
    return None


def _fmt_rate(value: Decimal) -> str:
    """Tipo con 4 decimales, sin ceros de relleno a la derecha."""
    quantized = value.quantize(_RATE_PLACES, rounding=ROUND_HALF_UP)
    return format(quantized.normalize(), "f")


def _fmt_amount(value: Decimal) -> str:
    return format(value.quantize(_AMOUNT_PLACES, rounding=ROUND_HALF_UP), "f")


async def _fetch_live(quote_currencies: set[str]) -> tuple[dict[str, Decimal], date] | None:
    """Tipos del BCE pedidos ahora, o None si la fuente no responde.

    ``rates`` es «euros por 1 unidad» de cada divisa (base EUR), como los
    entrega el conector oficial del refresco.
    """
    try:
        snapshot = await asyncio.wait_for(
            ECBClient().conversion_rates(base_currency="EUR", quote_currencies=quote_currencies),
            timeout=_FX_TIMEOUT_SECONDS,
        )
    except Exception:  # noqa: BLE001 - una fuente caída no rompe el chat
        logger.warning("fx tool: BCE no responde", exc_info=True)
        return None
    return (snapshot.rates, snapshot.rate_date)


def _cross_rate(rates: dict[str, Decimal], from_currency: str, to_currency: str) -> Decimal | None:
    """Unidades de ``to_currency`` por 1 unidad de ``from_currency``.

    ``rates`` trae euros por unidad de cada divisa: el cruce es
    ``rates[from] / rates[to]``; el euro mismo vale ``rates[EUR] = 1``.
    """
    from_rate = rates.get(from_currency)
    to_rate = rates.get(to_currency)
    if from_rate is None or to_rate is None or to_rate == 0:
        return None
    return from_rate / to_rate


def _answer_with_rate(
    *,
    from_currency: str,
    to_currency: str,
    rate: Decimal,
    rate_date: date,
    source: str,
    source_url: str | None,
    amount: tuple[Decimal, str] | None,
    english: bool,
    live: bool,
    historical: bool = False,
) -> ChatResponse:
    """Compone la respuesta: tipo en ambos sentidos, fecha, fuente y aviso."""
    inverse = Decimal("1") / rate
    age = (date.today() - rate_date).days
    # El respaldo guardado llega aquí capado a MAX_FX_AGE_DAYS (fail-closed
    # en la consulta), pero el tipo VIVO no valida edad: si el XML oficial
    # llega atrasado, el desfase se declara en vez de ocultarse. En una
    # consulta histórica el tipo viejo es lo pedido, no un aviso.
    stale = not historical and age > MAX_FX_AGE_DAYS
    parts: list[str] = []
    if english:
        parts.append(
            f"1 {from_currency} = {_fmt_rate(rate)} {to_currency} "
            f"(1 {to_currency} = {_fmt_rate(inverse)} {from_currency}), official rate of {rate_date.isoformat()}."
        )
    else:
        parts.append(
            f"1 {from_currency} = {_fmt_rate(rate)} {to_currency} "
            f"(1 {to_currency} = {_fmt_rate(inverse)} {from_currency}), tipo oficial del {rate_date.isoformat()}."
        )
    if amount is not None and amount[1] in {from_currency, to_currency}:
        value, amount_currency = amount
        converted = value * rate if amount_currency == from_currency else value / rate
        target = to_currency if amount_currency == from_currency else from_currency
        parts.append(f"{_fmt_amount(value)} {amount_currency} = {_fmt_amount(converted)} {target}.")
    if english:
        origin = (
            "live from the source"
            if live
            else "latest official rate published on or before that date"
            if historical
            else "latest stored official rate"
        )
        parts.append(f"Source: {source} ({origin}).")
    else:
        origin = (
            "pedido ahora a la fuente"
            if live
            else "último tipo oficial publicado en o antes de esa fecha"
            if historical
            else "último tipo oficial guardado"
        )
        parts.append(f"Fuente: {source} ({origin}).")
    if stale:
        if english:
            parts.append(
                f"Heads-up: the stored rate is {age} days old (the ECB does not publish on "
                "weekends or TARGET holidays); check the source before using it for an operation."
            )
        else:
            parts.append(
                f"Ojo: el tipo guardado tiene {age} días (el BCE no publica en fin de semana ni "
                "festivos TARGET); conviene mirar la fuente antes de usarlo para una operación."
            )
    citations: list[dict] = []
    if source_url:
        citations.append(
            {
                "type": "fx_source",
                "id": f"ecb:{from_currency}{to_currency}",
                "title": f"{source}: {from_currency}/{to_currency}",
                "url": source_url,
            }
        )
    return ChatResponse(
        answer="\n".join(parts),
        sources=citations,
        model="deterministic",
        prompt_version="brain-fx-v1",
        confidence=0,
        llm_trace={"path": "fx_live" if live else "fx_saved", "provider_calls": 0, "generated": False},
    )


async def answer_fx_question(db: Session, question: str) -> ChatResponse | None:
    """Tipo de cambio oficial con fuente y fecha, o None si no procede.

    ``None`` significa «esta herramienta no se hace cargo»: la pregunta no
    es de divisas, es de la cuenta, o no hay tipo (ni en vivo ni guardado);
    la ruta normal responde después.
    """
    text = (question or "").strip()
    if not text or _FX_EXCLUDE_RE.search(text):
        return None
    pair = _pair(text)
    if pair is None:
        return None
    # La puerta divisa-en-divisa sin cantidad (_FX_PAIR_ASK_RE) solo
    # contiene nombres que _CURRENCIES resuelve, así que si casa, el par ya
    # resuelto arriba es el pedido; sin ella hace falta intención o cifra.
    if (
        _FX_PAIR_ASK_RE.search(text) is None
        and not _FX_ASK_RE.search(text)
        and _AMOUNT_RE.search(text) is None
    ):
        return None
    from_currency, to_currency = pair
    amount = _amount_in(text)
    english = _english()
    today = date.today()
    asked = _asked_date(text, today=today)
    if asked is not None and asked > today:
        # Fecha futura: el tipo oficial de ese día no existe todavía; nunca
        # se responde con el de hoy con aspecto de oficial.
        return None
    if asked is None and _UNRESOLVED_DATE_RE.search(text):
        # «el viernes pasado», «la semana pasada», «en 2024»: referencia no
        # resuelta. Fail-closed antes que dar el tipo de hoy por ella.
        return None
    historical = asked is not None and asked < today

    try:
        if _live_calls_allowed() and not historical:
            wanted = {from_currency, to_currency} - {"EUR"}
            live = await _fetch_live(wanted)
            if live is not None:
                rates, rate_date = live
                # Con base EUR el conector devuelve euros por unidad; el euro
                # mismo vale 1 y entra aquí para pares EUR→divisa.
                rates = {**rates, "EUR": Decimal("1")}
                rate = _cross_rate(rates, from_currency, to_currency)
                if rate is not None:
                    return _answer_with_rate(
                        from_currency=from_currency,
                        to_currency=to_currency,
                        rate=rate,
                        rate_date=rate_date,
                        source=_ECB_NAME_EN if english else _ECB_NAME,
                        source_url=_ECB_URL,
                        amount=amount,
                        english=english,
                        live=True,
                    )
        # Respaldo (o consulta histórica): último tipo oficial guardado del
        # tenant (misma fuente). La fecha y la fuente viajan en la respuesta:
        # avisar en vez de ocultar. En histórica, el último tipo a esa fecha.
        found = PortfolioFXService().rate_with_provenance(
            db,
            quote_currency=from_currency,
            base_currency=to_currency,
            as_of=asked if (historical and asked is not None) else today,
            # Historica: el ultimo tipo a esa fecha, declarado. Actual: la
            # misma ventana fresca que Cartera/Mercados, nunca un tipo viejo.
            max_age_days=None if historical else MAX_FX_AGE_DAYS,
        )
        if found is None:
            sink = LIVE_FAILURES.get()
            if sink is not None and _live_calls_allowed() and not historical:
                sink.append("the ECB reference rates" if english else "los tipos de referencia del BCE")
            return None
        if found.get("source") == "ECB":
            source = _ECB_NAME_EN if english else _ECB_NAME
            source_url: str | None = _ECB_URL
        else:
            source = str(found.get("source") or "?")
            source_url = None
        return _answer_with_rate(
            from_currency=from_currency,
            to_currency=to_currency,
            rate=found["rate"],
            rate_date=found["rate_date"],
            source=source,
            source_url=source_url,
            amount=amount,
            english=english,
            live=False,
            historical=historical,
        )
    except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
        logger.warning("fx tool failed", exc_info=True)
        db.rollback()
        return None
