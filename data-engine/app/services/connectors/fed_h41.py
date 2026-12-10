"""Balance semanal de la Reserva Federal (H.4.1) del Board of Governors.

Fuente OFICIAL sin clave: https://www.federalreserve.gov/releases/h41/current/
(HTML publico; se publica los jueves ~16:30 ET con datos del miercoles).
Licencia [leida 2026-12-10, https://www.federalreserve.gov/disclaimer.htm]:
"Unless otherwise indicated, information on Board's website is in the public
domain and may be copied and distributed without permission. Please cite to
the Board as the source of the information."

El H.4.1 no tiene API JSON: se lee el texto de la pagina. Para no inventar
nada el parseo es ESTRICTO: cada cifra sale de un patron exacto de fila y se
valida contra otra fila de la misma publicacion (el TGA aparece en dos
tablas y el total de reverse repos = oficiales extranjeros + otros). Si algo
no casa, el resultado es ``None`` (sin dato), nunca una cifra aproximada.
Cifras en millones de USD [medido 2026-12-10, release del 3-dic-2026].
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser

import httpx

from app.services.connectors.base import UpstreamRateLimited, get_with_retry
from app.services.data_source_health import get_data_source_registry
from app.services.public_fetch import fetch_public_url_async

REGISTRY_KEY = "fed_h41"
URL = "https://www.federalreserve.gov/releases/h41/current/h41.htm"
_HEADERS = {"User-Agent": "GerarAI-macro/1.0", "Accept": "text/html"}

_N = r"((?:\d{1,3}(?:,\d{3})+|\d+))"
_CHG = r"(?:[+\-] \d[\d,]*|0)"
# Rangos de plausibilidad en millones de USD: un parseo que se sale de aqui es
# un cambio de formato, no un dato.
_LIMITS = {"total_assets": (1_000_000, 20_000_000), "tga": (0, 3_000_000), "rrp_others": (0, 5_000_000)}


class H41Error(Exception):
    """H.4.1 inutilizable (HTTP, red o formato que no casa)."""


@dataclass(frozen=True)
class H41Snapshot:
    release_date: date
    wednesday: date
    total_assets: int  # millones USD, nivel del miercoles (consolidado, = WALCL)
    tga: int  # millones USD, cuenta general del Tesoro, nivel del miercoles
    rrp_others: int  # millones USD, reverse repos con contrapartes distintas de oficiales extranjeros
    rrp_foreign_official: int  # millones USD, informativo (no entra en la liquidez neta)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\s+", " ", " ".join(parser.parts).replace("\xa0", " ")).strip()


def _int(raw: str) -> int:
    return int(raw.replace(",", ""))


def _in_range(name: str, value: int) -> int:
    low, high = _LIMITS[name]
    if not low <= value <= high:
        raise H41Error(f"{name} fuera de rango plausible: {value}")
    return value


def parse_h41(text: str) -> H41Snapshot:
    """Texto plano del H.4.1 -> snapshot validado; ``H41Error`` si algo no casa."""
    release = re.search(r"Release Date: ([A-Z][a-z]+ \d{1,2}, \d{4})", text)
    wed = re.search(r"Wednesday ([A-Z][a-z]{2} \d{1,2}, \d{4})", text)
    if not release or not wed:
        raise H41Error("faltan fecha de publicacion o del miercoles")
    try:
        release_date = datetime.strptime(release.group(1), "%B %d, %Y").date()
        wednesday = datetime.strptime(wed.group(1), "%b %d, %Y").date()
    except ValueError as exc:
        raise H41Error("fecha ilegible") from exc
    if wednesday.weekday() != 2 or not 0 <= (release_date - wednesday).days <= 14:
        raise H41Error("el miercoles del dato no cuadra con la publicacion")

    # Table 1 has averages and Wednesday levels; table 5 is Wednesday only.
    _, sep, after_t1 = text.partition("1. Factors Affecting Reserve Balances of Depository Institutions")
    t1, sep2, _ = after_t1.partition("2. Maturity Distribution")
    _, sep3, after_t5 = text.partition("5. Consolidated Statement of Condition of All Federal Reserve Banks")
    t5, sep4, _ = after_t5.partition("6. Statement of Condition of Each Federal Reserve Bank")
    t1_header = f"Averages of daily figures Wednesday {wed.group(1)}"
    t5_header = f"Wednesday {wed.group(1)} Change since Wednesday"
    if not all((sep, sep2, sep3, sep4)) or t1_header not in t1 or t5.count(t5_header) != 2:
        raise H41Error("el formato o fecha de las tablas 1 y 5 del H.4.1 no casa")
    # Both sections of each table must independently declare the same scale.
    for table, heading in ((t1, "Factors Affecting Reserve Balances of Depository Institutions"),
                           (t5, "Consolidated Statement of Condition of All Federal Reserve Banks")):
        if not table.startswith(" Millions of dollars ") or f"{heading} (continued) Millions of dollars " not in table:
            raise H41Error("unidades del H.4.1 distintas de millones de USD o ausentes")
    tga4 = re.search(rf"U\.S\. Treasury, General Account {_N} {_CHG} {_CHG} {_N} Foreign official", t1)
    tga3 = re.search(rf"U\.S\. Treasury, General Account {_N} {_CHG} {_CHG} Foreign official", t5)
    assets = re.search(rf"Total assets(?: \(0\))? {_N} {_CHG} {_CHG} Note:", t5)
    rrp = re.search(
        rf"Reverse repurchase agreements (?:\d+ )?{_N} {_CHG} {_CHG} {_N} "
        rf"Foreign official and international accounts {_N} {_CHG} {_CHG} {_N} "
        rf"Others {_N} {_CHG} {_CHG} {_N} Treasury cash holdings",
        t1,
    )
    if not (tga4 and tga3 and assets and rrp):
        raise H41Error("el formato de filas del H.4.1 no casa")
    tga = _int(tga4.group(2))
    if tga != _int(tga3.group(1)):
        raise H41Error("el TGA no coincide entre las dos tablas")
    total_wed, foreign_wed, others_wed = _int(rrp.group(2)), _int(rrp.group(4)), _int(rrp.group(6))
    # Integer millions are rounded independently in H.4.1.
    if abs(total_wed - foreign_wed - others_wed) > 1:
        raise H41Error("los reverse repos no suman (oficiales extranjeros + otros)")
    return H41Snapshot(
        release_date=release_date,
        wednesday=wednesday,
        total_assets=_in_range("total_assets", _int(assets.group(1))),
        tga=_in_range("tga", tga),
        rrp_others=_in_range("rrp_others", others_wed),
        rrp_foreign_official=foreign_wed,
    )


class FedH41Client:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def latest(self) -> H41Snapshot:
        registry = get_data_source_registry()
        started = time.perf_counter()
        try:
            if self.client is not None:
                response = await get_with_retry(lambda: self.client.get(URL, headers=_HEADERS))
                if response.status_code != 200:
                    raise H41Error(f"HTTP {response.status_code}")
                text = html_to_text(response.text)
            else:
                body, content_type, final_url = await fetch_public_url_async(
                    URL, timeout=15, max_bytes=2_000_000, headers=_HEADERS,
                )
                if final_url != URL or not (content_type or "").startswith("text/html"):
                    raise ValueError("fuente final o tipo de contenido H.4.1 inesperado")
                text = html_to_text(body.decode("utf-8"))
        except UpstreamRateLimited:
            registry.record_failure(REGISTRY_KEY, "HTTP 429: rate limit agotado")
            raise
        except httpx.HTTPStatusError as exc:
            registry.record_failure(REGISTRY_KEY, f"HTTP {exc.response.status_code}")
            raise H41Error(f"HTTP {exc.response.status_code}") from exc
        except httpx.TransportError as exc:
            registry.record_failure(REGISTRY_KEY, f"error de red: {type(exc).__name__}")
            raise H41Error("error de red") from exc
        except (ValueError, H41Error) as exc:
            registry.record_failure(REGISTRY_KEY, f"respuesta H.4.1 no verificable: {exc}")
            raise H41Error("respuesta H.4.1 no verificable") from exc
        try:
            snapshot = parse_h41(text)
        except H41Error as exc:
            registry.record_failure(REGISTRY_KEY, f"formato: {exc}")
            raise
        registry.record_success(REGISTRY_KEY, (time.perf_counter() - started) * 1000)
        return snapshot
