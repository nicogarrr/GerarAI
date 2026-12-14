"""ESMA FIRDS: testigo de identidad ISIN/MIC/venue de listados UE.

Hueco que tapa (informe APIs gratuitas 2026-12-12, equipos precios/macro):
la identidad ticker↔ISIN↔LEI de los mapas revisados (cnmv_mapping,
esef_issuer_mapping) no tenía fuente de contraste de listados; un alias
europeo erróneo o un ADR tomado por ordinaria solo se detectaba a mano.
FIRDS es el registro MiFIR de ESMA: un registro por instrumento y venue
(ISIN, MIC, LEI del emisor, CFI, fechas de admisión/terminación). No da
precios ni fundamentales: es identidad, no mercado.

Formato y tamaño (evidencia 2026-12-12): ficheros públicos sin clave;
full semanal (FULINS_<letra CFI>_<fecha>_<n>of<m>.zip, sábado) y delta
diario (DLTINS_<fecha>_<n>of<m>.zip), XML ISO 20022 auth.017/auth.036
dentro de ZIP, índice de ficheros Solr con MD5 por ZIP. Solo se baja la
letra E (equities): el snapshot C+D+E rondaba 69 MB en ZIP / ~2,5 GB de
XML (medido 2026-10-31 en la documentación pública del registro); el
XML se parsea en streaming y solo se conservan los ISIN pedidos, así
que la memoria no crece con el fichero. Instrucciones ESMA65-8-5014
rev.3 (2022-02-09).

Licencia [aviso legal de los registros ESMA, leído 2026-12-12]:
reproducción autorizada reconociendo la fuente, declarando las
transformaciones y sin implicar respaldo de ESMA. Cada snapshot lleva
la atribución en el propio objeto.

Diseño, fail-closed y tras flag apagado por defecto:
- Sin ``GERARAI_ESMA_FIRDS_ENABLED=1`` el cliente NO toca la red y
  levanta ``FirdsDisabled``. Nada en producción cambia hasta activarlo.
- Nunca en el camino de una petición de usuario: esto es un trabajo de
  fondo semanal (full) + diario (delta) sobre caché local. Esta PR no
  cablea scheduler ni ruta; la activación es un paso posterior.
- Caché local por nombre de fichero con MD5 del índice: si el ZIP ya
  está y su MD5 coincide, no se descarga. MD5 distinto, enlace fuera
  del host fijo de ESMA, nombre no conforme, set full incompleto o XML
  con DOCTYPE = error explícito, nunca un testigo a medias.
- Los registros devueltos son solo de los ISIN pedidos y validados
  (formato + dígito de control). Un ISIN ausente no se inventa: su
  ausencia es el dato que el testigo marca «en revisión».
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import urllib.request
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

REGISTRY_KEY = "esma_firds"
FLAG_ENV = "GERARAI_ESMA_FIRDS_ENABLED"
CACHE_DIR_ENV = "GERARAI_ESMA_FIRDS_CACHE_DIR"
INDEX_URL = (
    "https://registers.esma.europa.eu/solr/esma_registers_firds_files/select"
    "?q=*&wt=json&rows=500&sort=publication_date%20desc"
)
FILE_BASE_URL = "https://firds.esma.europa.eu/firds"
ATTRIBUTION = (
    "Fuente: ESMA, Financial Instruments Reference Data System (FIRDS), "
    "registers.esma.europa.eu. Elaborado con material descargado de la web "
    "de ESMA; ESMA no respalda esta publicación."
)
_HEADERS = {"User-Agent": "GerarAI-identidad/1.0", "Accept": "application/json"}
_TRUE = {"1", "true", "yes", "on"}
# Techo declarado (no medido): la parte mayor vista de FULINS_E rondaba
# 8 MB; un delta diario con todas las letras puede ser mayor. 256 MB
# deja holgura amplia y corta una descarga desbocada.
MAX_FILE_BYTES = 256 * 1024 * 1024
_FILE_RE = re.compile(r"^(FULINS_([A-Z])|DLTINS|FULCAN)_(\d{8})_(\d+)of(\d+)\.zip$")
_ISIN_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_MIC_RE = re.compile(r"^[A-Z0-9]{4}$")
_LEI_RE = re.compile(r"^[A-Z0-9]{20}$")
_CFI_RE = re.compile(r"^[A-Z]{6}$")
_MD5_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_RECORD_KINDS = {
    "RefData": "full",
    "NewRcrd": "new",
    "ModfdRcrd": "modified",
    "TermntdRcrd": "terminated",
    "CancRcrd": "cancelled",
}


class FirdsError(Exception):
    """Fichero o índice FIRDS inutilizable (formato, MD5, set incompleto)."""


class FirdsDisabled(FirdsError):
    """Flag apagado: el conector no debe tocar la red."""


def firds_enabled(env: dict[str, str] | None = None) -> bool:
    """Flag apagado por defecto; solo valores explícitos lo encienden."""
    source = os.environ if env is None else env
    return str(source.get(FLAG_ENV, "")).strip().lower() in _TRUE


def valid_isin(isin: str) -> bool:
    """Formato ISIN + dígito de control (Luhn sobre letras expandidas)."""
    if not _ISIN_RE.match(isin):
        return False
    digits = "".join(str(int(c, 36)) for c in isin)
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass(frozen=True)
class FirdsFile:
    file_name: str
    file_type: str  # FULINS | DLTINS | FULCAN
    cfi_letter: str | None  # solo FULINS
    file_date: date  # fecha en el nombre del fichero
    part: int
    parts: int
    publication_date: str
    download_link: str
    checksum_md5: str


@dataclass(frozen=True)
class FirdsRecord:
    isin: str
    mic: str
    kind: str  # full | new | modified | terminated | cancelled
    lei: str | None
    cfi: str | None
    full_name: str | None
    short_name: str | None
    currency: str | None
    relevant_venue_mic: str | None
    first_trade_date: str | None
    termination_date: str | None


@dataclass(frozen=True)
class FirdsSnapshot:
    records: tuple[FirdsRecord, ...]
    as_of: str | None  # fecha del informe full (RptHdr/RptgPrd/Dt)
    files: tuple[str, ...]  # ficheros aplicados, en orden
    attribution: str = ATTRIBUTION
    source: str = "ESMA FIRDS"


def parse_file_index(payload: Any) -> tuple[FirdsFile, ...]:
    """Índice Solr de ficheros FIRDS; filas vacías fuera, resto validado."""
    try:
        docs = payload["response"]["docs"]
    except (KeyError, TypeError) as exc:
        raise FirdsError("índice FIRDS: formato Solr inesperado") from exc
    if not isinstance(docs, list):
        raise FirdsError("índice FIRDS: docs no es una lista")
    files: list[FirdsFile] = []
    for doc in docs:
        if not isinstance(doc, dict):
            raise FirdsError("índice FIRDS: fila no válida")
        name = str(doc.get("file_name") or "").strip()
        if not name:
            continue  # el índice devuelve filas con file_name vacío
        m = _FILE_RE.match(name)
        if not m:
            raise FirdsError(f"índice FIRDS: nombre de fichero no conforme: {name!r}")
        link = str(doc.get("download_link") or "")
        if link != f"{FILE_BASE_URL}/{name}":
            raise FirdsError(f"índice FIRDS: enlace fuera del host fijo para {name}")
        checksum = str(doc.get("checksum") or "")
        if not _MD5_RE.match(checksum):
            raise FirdsError(f"índice FIRDS: checksum MD5 no válido para {name}")
        raw_date = m.group(3)
        try:
            file_date = date(int(raw_date[:4]), int(raw_date[4:6]), int(raw_date[6:8]))
        except ValueError as exc:
            raise FirdsError(f"índice FIRDS: fecha no válida en {name}") from exc
        files.append(
            FirdsFile(
                file_name=name,
                file_type="FULINS" if m.group(2) else name.split("_", 1)[0],
                cfi_letter=m.group(2),
                file_date=file_date,
                part=int(m.group(4)),
                parts=int(m.group(5)),
                publication_date=str(doc.get("publication_date") or ""),
                download_link=link,
                checksum_md5=checksum.lower(),
            )
        )
    return tuple(files)


def select_files(
    files: Iterable[FirdsFile], *, cfi_letter: str = "E"
) -> tuple[FirdsFile, ...]:
    """Set full completo más reciente de la letra + deltas posteriores.

    Un delta de la misma fecha que el full ya está dentro del snapshot y
    se salta. Sin set completo no hay testigo: error, no medio snapshot.
    """
    files = list(files)
    full_dates = sorted(
        {f.file_date for f in files if f.file_type == "FULINS" and f.cfi_letter == cfi_letter},
        reverse=True,
    )
    chosen: list[FirdsFile] | None = None
    for day in full_dates:
        parts = sorted(
            (f for f in files if f.file_type == "FULINS" and f.cfi_letter == cfi_letter and f.file_date == day),
            key=lambda f: f.part,
        )
        if parts and [f.part for f in parts] == list(range(1, parts[0].parts + 1)) and all(
            f.parts == parts[0].parts for f in parts
        ):
            chosen = parts
            break
    if not chosen:
        raise FirdsError(f"FIRDS: sin set FULINS_{cfi_letter} completo en el índice")
    full_date = chosen[0].file_date
    deltas = sorted(
        (f for f in files if f.file_type == "DLTINS" and f.file_date > full_date),
        key=lambda f: (f.file_date, f.part),
    )
    # Cada día de delta debe venir completo; un día a medias invalida el
    # testigo (podría esconder justo la cancelación que importa).
    by_day: dict[date, list[FirdsFile]] = {}
    for f in deltas:
        by_day.setdefault(f.file_date, []).append(f)
    for day, parts in by_day.items():
        if [f.part for f in parts] != list(range(1, parts[0].parts + 1)):
            raise FirdsError(f"FIRDS: delta {day.isoformat()} incompleto en el índice")
    return tuple(chosen + deltas)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child_text(elem: ElementTree.Element, *path: str) -> str | None:
    current: ElementTree.Element | None = elem
    for step in path:
        if current is None:
            return None
        current = next((c for c in current if _local(c.tag) == step), None)
    if current is None or current.text is None:
        return None
    text = current.text.strip()
    return text or None


def _record_from(elem: ElementTree.Element, kind: str) -> FirdsRecord | None:
    isin = _child_text(elem, "FinInstrmGnlAttrbts", "Id")
    if isin is None:
        return None
    mic = _child_text(elem, "TradgVnRltdAttrbts", "Id")
    if mic is None or not _MIC_RE.match(mic):
        raise FirdsError(f"FIRDS: registro de {isin} sin MIC válido")
    lei = _child_text(elem, "Issr")
    if lei is not None and not _LEI_RE.match(lei):
        raise FirdsError(f"FIRDS: LEI no válido para {isin}: {lei!r}")
    cfi = _child_text(elem, "FinInstrmGnlAttrbts", "ClssfctnTp")
    if cfi is not None and not _CFI_RE.match(cfi):
        raise FirdsError(f"FIRDS: CFI no válido para {isin}: {cfi!r}")
    return FirdsRecord(
        isin=isin,
        mic=mic,
        kind=kind,
        lei=lei,
        cfi=cfi,
        full_name=_child_text(elem, "FinInstrmGnlAttrbts", "FullNm"),
        short_name=_child_text(elem, "FinInstrmGnlAttrbts", "ShrtNm"),
        currency=_child_text(elem, "FinInstrmGnlAttrbts", "NtnlCcy"),
        relevant_venue_mic=_child_text(elem, "TechAttrbts", "RlvntTradgVn"),
        first_trade_date=_child_text(elem, "TradgVnRltdAttrbts", "FrstTradDt"),
        termination_date=_child_text(elem, "TradgVnRltdAttrbts", "TermntnDt"),
    )


def parse_firds_zip(data: bytes, *, wanted_isins: frozenset[str]) -> tuple[tuple[FirdsRecord, ...], str | None]:
    """Parsea en streaming el XML de un ZIP FIRDS, solo ISIN pedidos.

    Devuelve (registros, fecha del informe). XML malformado, ZIP sin XML
    o DOCTYPE (entidades) = error: nunca un testigo parcial en silencio.
    """
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise FirdsError("FIRDS: el fichero descargado no es un ZIP válido") from exc
    xml_names = [n for n in archive.namelist() if n.lower().endswith(".xml")]
    if len(xml_names) != 1:
        raise FirdsError(f"FIRDS: se esperaba un XML por ZIP, llegaron {len(xml_names)}")
    records: list[FirdsRecord] = []
    as_of: str | None = None
    with archive.open(xml_names[0]) as stream:
        head = stream.read(8192)
        if b"<!DOCTYPE" in head:
            raise FirdsError("FIRDS: XML con DOCTYPE rechazado")
        chained = _ChainedReader(head, stream)
        try:
            for _event, elem in ElementTree.iterparse(chained, events=("end",)):
                name = _local(elem.tag)
                if name == "RptgPrd":
                    as_of = _child_text(elem, "Dt") or as_of
                    elem.clear()
                elif name in _RECORD_KINDS:
                    record = _record_from(elem, _RECORD_KINDS[name])
                    if record is not None and record.isin in wanted_isins:
                        records.append(record)
                    elem.clear()
        except ElementTree.ParseError as exc:
            raise FirdsError("FIRDS: XML malformado en el fichero") from exc
    return tuple(records), as_of


class _ChainedReader(io.RawIOBase):
    """Antepone los bytes ya leídos (inspección DOCTYPE) al stream del ZIP."""

    def __init__(self, head: bytes, rest: Any) -> None:
        self._buffer = io.BytesIO(head)
        self._rest = rest

    def readable(self) -> bool:
        return True

    def readinto(self, b: Any) -> int:
        chunk = self._buffer.read(len(b))
        if not chunk:
            chunk = self._rest.read(len(b))
        b[: len(chunk)] = chunk
        return len(chunk)


class FirdsClient:
    """Descarga full+delta a caché local; ``opener`` inyectable sin red.

    Pensado para un trabajo de fondo (semanal/diario), jamás para una
    petición de usuario: el full de equities son decenas de MB en ZIP.
    """

    def __init__(
        self,
        opener: Callable[[str], bytes] | None = None,
        *,
        timeout: float = 120.0,
    ) -> None:
        self._opener = opener
        self._timeout = timeout

    def _fetch(self, url: str) -> bytes:
        if self._opener is not None:
            data = self._opener(url)
        else:
            request = urllib.request.Request(url, headers=_HEADERS)
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310 - hosts fijos ESMA
                data = response.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise FirdsError(f"FIRDS: fichero por encima del techo de {MAX_FILE_BYTES} bytes")
        return data

    def _cached_or_download(self, firds_file: FirdsFile, cache_dir: Path) -> bytes:
        path = cache_dir / firds_file.file_name
        # El índice ESMA publica el MD5 del ZIP. Tiene que seguir siendo MD5:
        # comprueba la descarga, no es frontera criptográfica.
        if path.is_file():
            data = path.read_bytes()
            if hashlib.md5(data, usedforsecurity=False).hexdigest() == firds_file.checksum_md5:
                return data
        data = self._fetch(firds_file.download_link)
        if hashlib.md5(data, usedforsecurity=False).hexdigest() != firds_file.checksum_md5:
            raise FirdsError(f"FIRDS: MD5 no coincide para {firds_file.file_name}")
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".zip.part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return data

    def sync(
        self,
        wanted_isins: Iterable[str],
        *,
        cache_dir: Path | None = None,
    ) -> FirdsSnapshot:
        if not firds_enabled():
            raise FirdsDisabled(f"ESMA FIRDS apagado: activa {FLAG_ENV}=1 para usarlo")
        wanted = frozenset(w.strip().upper() for w in wanted_isins)
        invalid = sorted(w for w in wanted if not valid_isin(w))
        if invalid:
            raise FirdsError(f"FIRDS: ISIN no válidos en la petición: {invalid}")
        if cache_dir is None:
            configured = os.environ.get(CACHE_DIR_ENV, "").strip()
            if not configured:
                raise FirdsError(f"FIRDS: falta caché local ({CACHE_DIR_ENV})")
            cache_dir = Path(configured)
        try:
            index_payload = json.loads(self._fetch(INDEX_URL).decode("utf-8"))
        except FirdsError:
            raise
        except Exception as exc:  # red o JSON: fail-closed, sin testigo
            raise FirdsError(f"FIRDS: índice no disponible ({type(exc).__name__})") from exc
        selected = select_files(parse_file_index(index_payload))
        records: list[FirdsRecord] = []
        as_of: str | None = None
        for firds_file in selected:
            data = self._cached_or_download(firds_file, cache_dir)
            file_records, file_as_of = parse_firds_zip(data, wanted_isins=wanted)
            records.extend(file_records)
            if firds_file.file_type == "FULINS":
                as_of = file_as_of or as_of
            elif file_as_of:
                as_of = max(as_of or file_as_of, file_as_of)
        return FirdsSnapshot(
            records=tuple(records),
            as_of=as_of,
            files=tuple(f.file_name for f in selected),
        )
