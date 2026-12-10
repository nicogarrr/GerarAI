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
from datetime import date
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
_CURRENCIES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:euros?|eur)\b"), "EUR"),
    (re.compile(r"(?i)\b(?:d[oó]lar(?:es)?|dollar(?:s)?|usd|bucks?)\b"), "USD"),
    (re.compile(r"(?i)\b(?:libras?(?:\s+esterlinas?)?|pounds?|gbp)\b"), "GBP"),
    (re.compile(r"(?i)\b(?:yen(?:es)?|jpy)\b"), "JPY"),
    (re.compile(r"(?i)\b(?:francos?(?:\s+suizos?)?|swiss\s+francs?|chf)\b"), "CHF"),
)

#: Intención de tipo de cambio: par explícito, «tipo de cambio», o una
#: pregunta de valor/cantidad sobre una divisa (sin empresa que cotizar).
_FX_ASK_RE = re.compile(
    r"(?i)\b(?:tipo\s+de\s+cambio|exchange\s+rate|"
    r"(?:eur|usd|gbp|jpy|chf)\s*[/=-]\s*(?:eur|usd|gbp|jpy|chf)|"
    r"euro\s*-?\s*d[oó]lar|eurod[oó]lar|"
    # «a cómo está el dólar / la libra», «cómo va el euro», «how is the
    # dollar doing», «cuánto vale un dólar / el euro», «how much is a euro».
    r"a\s+c[oó]mo\s+est[aá]n?\s+(?:el|la)\s+(?:d[oó]lar|euro|libra|yen|franco)|"
    r"c[oó]mo\s+va\s+(?:el|la)\s+(?:d[oó]lar|euro|libra|yen|franco)|"
    r"how\s+(?:is|does)\s+the\s+(?:dollar|euro|pound|yen|franc)|"
    r"cu[aá]nto\s+vale\w*\s+(?:un|una|el|la)\s+(?:d[oó]lar|euro|libra|yen|franco)|"
    r"how\s+much\s+is\s+(?:a|one|the)\s+(?:dollar|euro|pound|yen|franc)|"
    # Conversión de cantidad: «cuántos euros son 100 dólares», «100 usd a
    # euros», «convert 50 pounds to euros».
    r"cu[aá]ntos?\s+\w+\s+son|"
    r"\b\d+(?:[.,]\d+)?\s*(?:d[oó]lar(?:es)?|euros?|libras?|yen(?:es)?|francos?|usd|eur|gbp|jpy|chf)\s+"
    r"(?:a|en|to|in|son)\b|"
    r"convert\s+\d+(?:[.,]\d+)?\s*\w*\s*(?:to|into)\b)\b"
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
    """Divisas mencionadas, sin duplicados y en orden de aparición."""
    hits: list[tuple[int, str]] = []
    for pattern, code in _CURRENCIES:
        match = pattern.search(text)
        if match is not None and all(code != seen for _, seen in hits):
            hits.append((match.start(), code))
    return [code for _, code in sorted(hits)]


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
) -> ChatResponse:
    """Compone la respuesta: tipo en ambos sentidos, fecha, fuente y aviso."""
    inverse = Decimal("1") / rate
    age = (date.today() - rate_date).days
    stale = age > MAX_FX_AGE_DAYS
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
        origin = "live from the source" if live else "latest stored official rate"
        parts.append(f"Source: {source} ({origin}).")
    else:
        origin = "pedido ahora a la fuente" if live else "último tipo oficial guardado"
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
        confidence=0.9,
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
    if not _FX_ASK_RE.search(text) and _AMOUNT_RE.search(text) is None:
        return None
    from_currency, to_currency = pair
    amount = _amount_in(text)
    english = _english()

    try:
        if _live_calls_allowed():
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
        # Respaldo: último tipo oficial guardado del tenant (misma fuente).
        # La fecha y la fuente viajan en la respuesta: avisar en vez de ocultar.
        found = PortfolioFXService().rate_with_provenance(
            db,
            quote_currency=from_currency,
            base_currency=to_currency,
            as_of=date.today(),
        )
        if found is None:
            sink = LIVE_FAILURES.get()
            if sink is not None and _live_calls_allowed():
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
        )
    except Exception:  # noqa: BLE001 - una herramienta rota no rompe el chat
        logger.warning("fx tool failed", exc_info=True)
        db.rollback()
        return None
