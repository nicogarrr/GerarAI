"""Mercado cripto: ranking por volumen de Kraken, con Coinbase como contraste.

Regla de veracidad: cada cifra lleva fuente, procedencia y hora de lectura.
Sin dato de Kraken, o con dato mas viejo de 2 intervalos, no hay cifra: se
avisa. Sin CoinGecko (decision de Nico, spec cripto seccion 5).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from app.core.config import get_settings
from app.services.connectors.base import UpstreamRateLimited
from app.services.connectors.cripto_spot import (
    UNIVERSE,
    CriptoSpotClient,
    CriptoSpotError,
    KrakenQuote,
)
from app.services.consensus_snapshots import PERSONAL_USE_TENANT_ID

FUENTE = "Kraken"
FUENTE_URL = "https://www.kraken.com/prices"
CONTRASTE = "Coinbase Exchange"
CONTRASTE_URL = "https://exchange.coinbase.com/markets"
LICENCIA = (
    "Uso propio únicamente [leído 2026-12-10, docs/cripto-terminos.md]: Coinbase "
    "(coinbase.com/legal/market_data, §2-3) limita el uso a fines personales o de "
    "investigación y prohíbe mostrar el dato a terceros ajenos a la organización; "
    "Kraken (kraken.com/legal/eea-terms, §11.1) permite su contenido, incluidos los "
    "datos de precios, solo para fines aprobados y en beneficio propio. Abrirlo a "
    "otros usuarios exige permiso escrito o fuentes con licencia de redistribución; "
    "mientras tanto solo lo sirve el tenant personal de Nico."
)
REGISTRY_ID = "kraken_market"
# Intervalo de refresco DECLARADO (no medido): 60 s, cache incluida. Un dato
# con mas de 2 intervalos se marca desfasado y no se muestra la cifra.
CACHE_TTL_SECONDS = 60
MAX_AGE_SECONDS = 2 * CACHE_TTL_SECONDS
# Si el ultimo de Coinbase se aleja mas de este % del de Kraken, se avisa.
DIVERGENCIA_AVISO_PCT = 1.0

# Cache negativa DECLARADA (no medida): tras un fallo de Kraken se espera 15 s antes
# de volver a intentarlo, para no martillear una fuente caida (cada intento ya
# lleva sus reintentos con backoff en get_with_retry).
NEGATIVE_TTL_SECONDS = 15
# Plazo de espera del refresco en la peticion: Kraken (timeout 8 s) + Coinbase
# en paralelo caben de sobra; si la fuente se cuelga, no se deja la pagina
# esperando al timeout del conector (antes 30 s por llamada y Coinbase en
# serie: la seccion entera tardaba mas que el presupuesto del cliente y
# salia vacia). Pasado el plazo se sirve la copia fechada si aun es valida
# (actualizando=True) o un unavailable honesto; el refresco sigue en vuelo
# (shield) y llena la cache para el reintento.
REFRESH_WAIT_SECONDS = 6.0

_cache: dict[str, tuple[datetime, dict[str, KrakenQuote], dict[str, float] | None]] = {}
_failed_at: datetime | None = None
_inflight: asyncio.Future[None] | None = None


def market_allowed(tenant_id: int | None) -> bool:
    """True si el tenant puede ver el mercado cripto (cerrado por defecto)."""
    if get_settings().cripto_market_open_to_all:
        return True  # solo tras permiso escrito o fuentes con licencia (decision de Nico)
    return tenant_id == PERSONAL_USE_TENANT_ID


def restricted() -> dict[str, Any]:
    out = _unavailable(
        "El mercado cripto está limitado a uso personal por los términos de sus fuentes. "
        "No se muestra ninguna cifra."
    )
    out["status"] = "restricted"
    return out


def clear_cache() -> None:
    global _failed_at, _inflight
    _cache.clear()
    _failed_at = None
    _inflight = None


def _unavailable(aviso: str) -> dict[str, Any]:
    return {
        "status": "unavailable",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "contraste": CONTRASTE,
        "contraste_url": CONTRASTE_URL,
        "leido": None,
        "fuente_caida": False,
        "actualizando": False,
        "aviso": aviso,
        "items": [],
    }


def build_items(
    quotes: dict[str, KrakenQuote], contraste: dict[str, float] | None
) -> list[dict[str, Any]]:
    """Ranking por volumen USD 24 h (mayor primero); sin dato de Kraken va al final."""
    con_dato = []
    sin_dato = []
    for coin in UNIVERSE:
        quote = quotes.get(coin.simbolo)
        base: dict[str, Any] = {
            "simbolo": coin.simbolo,
            "nombre": coin.nombre,
            "rank": None,
            "precio_usd": None,
            "precio_procedencia": "SIN_DATOS",
            "volumen_usd_24h": None,
            "volumen_procedencia": "SIN_DATOS",
            "precio_contraste_usd": None,
            "divergencia_pct": None,
            "variacion_pct": None,
            "variacion_procedencia": "SIN_DATOS",
            "estado": "sin_datos",
            "aviso": f"Kraken no devuelve {coin.simbolo}. No se muestra ninguna cifra.",
        }
        if quote is None:
            sin_dato.append(base)
            continue
        base.update(
            precio_usd=quote.precio,
            precio_procedencia="OFICIAL",
            volumen_usd_24h=quote.volumen_usd_24h,
            volumen_procedencia="INFERIDO",
            estado="ok",
            aviso=None,
        )
        # Variacion de hoy: ultimo precio frente a la apertura de hoy de
        # Kraken (campo "o"). INFERIDO: la calcula GerarAI, no la publica
        # Kraken como porcentaje. Sin apertura, queda sin cifra.
        if quote.apertura:
            base["variacion_pct"] = round(
                (quote.precio - quote.apertura) / quote.apertura * 100, 3
            )
            base["variacion_procedencia"] = "INFERIDO"
        other = contraste.get(coin.simbolo) if contraste else None
        if other is not None:
            div = (other - quote.precio) / quote.precio * 100
            base["precio_contraste_usd"] = other
            base["divergencia_pct"] = round(div, 3)
            if abs(div) > DIVERGENCIA_AVISO_PCT:
                base["aviso"] = (
                    f"Kraken y Coinbase difieren un {abs(div):.2f} % en {coin.simbolo}."
                )
        con_dato.append(base)
    con_dato.sort(key=lambda r: r["volumen_usd_24h"], reverse=True)
    for i, row in enumerate(con_dato, start=1):
        row["rank"] = i
    return con_dato + sin_dato


async def _refresh(client: CriptoSpotClient, now: Callable[[], datetime]) -> None:
    """Una lectura real de Kraken (+ Coinbase); actualiza la cache o anota el fallo."""
    global _failed_at
    try:
        quotes, leido = await client.kraken()
    except (CriptoSpotError, UpstreamRateLimited):
        _failed_at = now()
        return
    try:
        contraste = await client.coinbase()
    except (CriptoSpotError, UpstreamRateLimited):
        contraste = None
    _failed_at = None
    _cache["spot"] = (leido, quotes, contraste)


async def get_market(
    client: CriptoSpotClient | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict[str, Any]:
    global _inflight
    client = client or CriptoSpotClient()
    hit = _cache.get("spot")
    caducada = hit is None or (now() - hit[0]).total_seconds() >= CACHE_TTL_SECONDS
    # Cache negativa: tras un fallo de Kraken no se reintenta durante NEGATIVE_TTL_SECONDS.
    en_castigo = _failed_at is not None and 0 <= (now() - _failed_at).total_seconds() < NEGATIVE_TTL_SECONDS
    actualizando = False
    if caducada and not en_castigo:
        # Anti-estampida: las peticiones concurrentes comparten UNA lectura en vuelo.
        if _inflight is None or _inflight.done():
            _inflight = asyncio.ensure_future(_refresh(client, now))
        try:
            await asyncio.wait_for(asyncio.shield(_inflight), REFRESH_WAIT_SECONDS)
        except TimeoutError:
            # La fuente no contesta dentro del plazo: se declara y se sirve
            # lo que haya fechado (abajo), sin colgar la pagina.
            actualizando = True
        hit = _cache.get("spot")
    if hit is None:
        out = _unavailable(
            "Kraken no responde dentro del plazo ahora mismo. "
            "No se muestra ninguna cifra; reintenta en unos segundos."
            if actualizando
            else "Kraken no responde ahora mismo. No se muestra ninguna cifra."
        )
        out["fuente_caida"] = True
        out["actualizando"] = actualizando
        return out
    leido, quotes, contraste = hit
    kraken_caido = caducada and (_failed_at is not None)
    if (now() - leido).total_seconds() > MAX_AGE_SECONDS:
        out = _unavailable(
            f"Dato desfasado: la última lectura de Kraken es de las {leido.strftime('%H:%M')} UTC "
            "y no se muestra ninguna cifra."
        )
        out["status"] = "partial"
        out["leido"] = leido.isoformat()
        out["fuente_caida"] = kraken_caido
        out["actualizando"] = actualizando
        return out
    items = build_items(quotes, contraste)
    avisos = []
    if kraken_caido:
        avisos.append(
            f"Kraken no responde: se muestra la última lectura de las {leido.strftime('%H:%M:%S')} UTC."
        )
    sin_contraste = [
        i["simbolo"] for i in items if i["estado"] == "ok" and i["precio_contraste_usd"] is None
    ]
    if contraste is None:
        avisos.append("Coinbase no responde: sin precio de contraste.")
    elif sin_contraste:
        # Coinbase devolvio solo algunas monedas: aviso global y status partial,
        # nunca "ok" con filas sin contraste en silencio (avisar en vez de ocultar).
        avisos.append(
            "Coinbase no devuelve contraste para " + ", ".join(sin_contraste)
            + ": esas filas van sin precio de contraste."
        )
    if actualizando:
        avisos.append(
            f"Kraken tarda en responder: se muestra la lectura de las "
            f"{leido.strftime('%H:%M:%S')} UTC mientras se actualiza."
        )
    ok = all(i["estado"] == "ok" for i in items)
    return {
        "status": "ok" if ok and contraste is not None and not sin_contraste and not kraken_caido and not actualizando else "partial",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "contraste": CONTRASTE,
        "contraste_url": CONTRASTE_URL,
        "leido": leido.isoformat(),
        "fuente_caida": kraken_caido,
        "actualizando": actualizando,
        "aviso": " ".join(avisos) or None,
        "items": items,
    }


def source_row(result: dict[str, Any]) -> dict[str, Any]:
    """Fila lista para el registro unico de fuentes (macro_source_registry)."""
    return {
        "id": REGISTRY_ID,
        "nombre": "Kraken (precio y volumen spot cripto)",
        "fuente": FUENTE,
        "fuente_url": FUENTE_URL,
        "licencia": LICENCIA,
        "periodo": result["leido"],
        "actualizado": result["leido"],
        "estado": result["status"],
    }
