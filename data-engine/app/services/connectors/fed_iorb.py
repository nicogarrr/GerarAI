"""Official Board of Governors IORB daily history, PRATES SDMX release ZIP."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from io import BytesIO
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring

from app.services.data_source_health import get_data_source_registry
from app.services.public_fetch import fetch_public_url_async

REGISTRY_KEY = "fed_iorb"

URL = "https://www.federalreserve.gov/releases/prates/data/FRB_prates_xml.zip"
SOURCE_URL = "https://www.federalreserve.gov/monetarypolicy/reserve-balances.htm"
MAX_ZIP = 512 * 1024
MAX_XML = 2 * 1024 * 1024
NS_SERIES = "{http://www.federalreserve.gov/structure/compact/PRATES_PRATES_POLICY_RATES}Series"
NS_OBS = "{http://www.federalreserve.gov/structure/compact/common}Obs"


class IorbError(Exception):
    """Official IORB series could not be confirmed."""


def parse_iorb_zip(raw: bytes, requested_date: date) -> Decimal | None:
    if len(raw) > MAX_ZIP:
        raise IorbError("paquete mayor que el límite")
    try:
        with ZipFile(BytesIO(raw)) as package:
            members = [m for m in package.infolist() if m.filename == "PRATES_data.xml"]
            if len(members) != 1 or members[0].file_size > MAX_XML:
                raise IorbError("XML de PRATES ausente, duplicado o demasiado grande")
            with package.open(members[0]) as document:
                xml = document.read(MAX_XML + 1)
            if len(xml) > MAX_XML:
                raise IorbError("XML de PRATES demasiado grande")
        root = fromstring(xml)
    except (BadZipFile, OSError, ParseError, DefusedXmlException, RuntimeError) as exc:
        raise IorbError("paquete PRATES ilegible") from exc
    series = [node for node in root.iter(NS_SERIES) if node.get("SERIES_NAME") == "RESBM_N.D"]
    if len(series) != 1 or any(series[0].get(k) != v for k, v in {
        "UNIT": "Percent", "UNIT_MULT": "1", "FREQ": "8", "INT_RATES_PAID": "IOR",
    }.items()):
        raise IorbError("serie diaria de IORB ausente o unidad inesperada")
    matched = [node for node in series[0].iter(NS_OBS) if node.get("TIME_PERIOD") == requested_date.isoformat()]
    if not matched:
        return None
    if len(matched) != 1 or matched[0].get("OBS_STATUS") != "A":
        raise IorbError("observación IORB duplicada o no marcada como disponible")
    try:
        rate = Decimal(matched[0].get("OBS_VALUE", ""))
    except InvalidOperation as exc:
        raise IorbError("IORB no numérico") from exc
    if not rate.is_finite():
        raise IorbError("IORB no finito")
    return rate


class IorbClient:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self.client = client

    async def _download(self, client: httpx.AsyncClient) -> bytes:
        # Stream and bound the response even if the Content-Length is absent.
        async with client.stream("GET", URL) as response:
            response.raise_for_status()
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > MAX_ZIP:
                    raise IorbError("paquete mayor que el límite")
            return bytes(buffer)

    async def for_date(self, requested_date: date) -> Decimal | None:
        # Fail closed on a download error; do not use an unverified stale pair.
        try:
            if self.client is not None:
                raw = await self._download(self.client)
            else:
                raw, content_type, final_url = await fetch_public_url_async(URL, timeout=15, max_bytes=MAX_ZIP)
                if final_url != URL or content_type not in ("application/zip", "application/x-zip-compressed"):
                    raise ValueError("fuente final o tipo de contenido de PRATES inesperado")
        except (httpx.HTTPError, ValueError) as exc:
            get_data_source_registry().record_failure(
                REGISTRY_KEY, f"descarga PRATES: {type(exc).__name__}"
            )
            raise IorbError("descarga PRATES no disponible") from exc
        get_data_source_registry().record_success(REGISTRY_KEY)
        return parse_iorb_zip(raw, requested_date)
