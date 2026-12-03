"""Catalizadores de contratos publicos gratuitos (USAspending, TED y UK Contracts Finder).

La fuente es oficial y se lee sin claves. Nada de este modulo inventa una relacion
empresa-contrato: un registro solo entra si el nombre del receptor/adjudicatario
coincide de forma clara con el nombre de la empresa y si la fecha de fin (o el
cierre de la licitacion) es **estrictamente futura**.

Criterio de nombre (``company_match_basis``):

- Se comparan las palabras nucleares que ya usa el producto
  (``company_names.core_name``): minusculas, sin acentos y sin la forma juridica
  final (Inc, Corp, Ltd, plc, ...).
- Coincidencia ``exact``: mismas palabras nucleares.
- Coincidencia ``prefix``: el candidato empieza por TODAS las palabras nucleares
  de la empresa y solo anade hasta dos palabras (filial, pais o forma juridica
  local: "Palantir Technologies UK Ltd", "Palantir Technologies Lithuania,
  UAB"). Solo se aplica si el nombre de la empresa tiene dos o mas palabras.
- Un nombre de una sola palabra exige coincidencia exacta. Asi "Apple Inc" no
  captura "Apple Hospitality REIT" ni "Acme Robotics" captura "Acme Logistics".
- No hay fuzzy matching, siglas sueltas ni busqueda por ticker. Si la respuesta
  trae nombres ambiguos se descartan: es preferible no mostrar nada a atribuir
  un contrato a la empresa equivocada.

Uso desde el script de datos ``scripts/enrich_contract_catalysts.py``. Las
funciones ``parse_*`` son puras; solo ``fetch_*`` toca la red. El conector TED
queda apagado por defecto (``PUBLIC_CONTRACTS_TED_ENABLED=1`` lo activa): sus
adjudicaciones no traen de forma fiable una fecha de fin y las oportunidades
abiertas no identifican al proveedor, asi que no se escribe nada dudoso.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from app.services.company_names import core_name
from app.services.text_clip import clip_words

USER_AGENT = "GerarAI public-contracts/1.0 (research; contact@gerarai.local)"
DEFAULT_TIMEOUT_SECONDS = 20.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
SOURCES = ("usaspending", "ted", "contracts_finder")
PUBLIC_CONTRACT_SOURCES = frozenset(SOURCES)
MAX_NEW_PER_THESIS = 3
#: TED no publica de forma fiable el fin de contrato de una adjudicacion y las
#: oportunidades abiertas no nombran al proveedor. El parser queda listo, pero
#: el conector de red no se usa hasta que el dueno lo active a proposito.
TED_ENABLED_ENV = "PUBLIC_CONTRACTS_TED_ENABLED"

USASPENDING_URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
TED_URL = "https://api.ted.europa.eu/v3/notices/search"
CONTRACTS_FINDER_URL = "https://www.contractsfinder.service.gov.uk/api/rest/2/search_notices/json"
CONTRACTS_FINDER_NOTICE_URL = "https://www.contractsfinder.service.gov.uk/Notice/"

_USASPENDING_FIELDS = (
    "Award ID",
    "Recipient Name",
    "Start Date",
    "End Date",
    "Award Amount",
    "Description",
    "Awarding Agency",
    "Awarding Sub Agency",
    "generated_internal_id",
    "Period of Performance Current End Date",
    "Period of Performance Potential End Date",
)
_TED_FIELDS = (
    "publication-number",
    "publication-date",
    "notice-title",
    "buyer-name",
    "winner-name",
    "contract-duration-end-date-lot",
    "notice-type",
    "links",
)
_ISO_DATE = re.compile(r"(?<!\d)(20\d{2}-\d{2}-\d{2})(?!\d)")
_TED_LANGS = ("eng", "spa", "en", "es")


class PublicContractsError(RuntimeError):
    """Respuesta ausente, error HTTP o esquema inesperado: no se escribe nada."""


def ted_enabled() -> bool:
    """El conector TED solo se activa con una variable explicita del dueno."""
    return os.environ.get(TED_ENABLED_ENV, "").strip() == "1"


@dataclass(frozen=True)
class PublicContract:
    """Un contrato/aviso ya verificado contra el nombre de la empresa."""

    source: str
    external_id: str
    matched_name: str
    counterparty: str
    title: str
    event_date: date
    event_kind: str
    url: str
    match_basis: str

    @property
    def catalyst_id(self) -> str:
        return f"{self.source}:{self.external_id}"

    def as_catalyst(self) -> dict[str, Any]:
        if self.event_kind == "tender_deadline":
            prefix = "Cierre de licitación pública"
        else:
            prefix = "Fin de contrato público (posible renovación)"
        title = clip_words(self.title or self.counterparty or self.external_id, 80)
        label = prefix
        if title:
            label = f"{prefix}: {title}"
        if self.counterparty and self.counterparty.casefold() not in title.casefold():
            label = f"{label} ({clip_words(self.counterparty, 40)})"
        return {
            "label": clip_words(label, 140),
            "source": self.source,
            "date": self.event_date.isoformat(),
            "url": self.url,
            "public_contract_id": self.catalyst_id,
            "contract_end": self.event_date.isoformat(),
            "event_kind": self.event_kind,
            "matched_name": self.matched_name,
            "counterparty": self.counterparty,
            "provenance": "OFICIAL",
        }


def company_match_basis(company_name: str, candidate: str) -> str | None:
    """``exact``, ``prefix`` o ``None`` segun el criterio documentado arriba."""
    target = core_name(company_name or "")
    got = core_name(candidate or "")
    if not target or not got:
        return None
    if got == target:
        return "exact"
    if (
        len(target) >= 2
        and len(got) > len(target)
        and got[: len(target)] == target
        and len(got) - len(target) <= 2
    ):
        return "prefix"
    return None


def parse_iso_date(value: Any) -> date | None:
    """Fecha ISO o fecha-hora ISO; cualquier otra cosa devuelve ``None``."""
    if not isinstance(value, str):
        return None
    match = _ISO_DATE.search(value)
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:
        return None


def _first_future_date(values: Iterable[Any], today: date) -> date | None:
    dates = {
        parsed
        for value in values
        for text in _flatten_text(value)
        for parsed in (parse_iso_date(text),)
        if parsed is not None and parsed > today
    }
    return min(dates) if dates else None


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _field(row: Mapping[str, Any], *names: str) -> Any:
    normalized = {
        re.sub(r"[^a-z0-9]+", "", str(key).casefold()): value
        for key, value in row.items()
    }
    for name in names:
        key = re.sub(r"[^a-z0-9]+", "", name.casefold())
        if key in normalized:
            return normalized[key]
    return None


def _flatten_text(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, Mapping):
        out: list[str] = []
        for item in value.values():
            out.extend(_flatten_text(item))
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for item in value:
            out.extend(_flatten_text(item))
        return out
    return []


def _localized_text(value: Any, preferred: Sequence[str] = _TED_LANGS) -> str:
    if isinstance(value, str):
        return value.strip()
    if not isinstance(value, Mapping):
        return ""
    by_lang = {str(key).casefold(): item for key, item in value.items()}
    for lang in preferred:
        text = _flatten_text(by_lang.get(lang))
        if text:
            return text[0]
    text = _flatten_text(value)
    return text[0] if text else ""


def _dedupe(contracts: Iterable[PublicContract]) -> list[PublicContract]:
    out: list[PublicContract] = []
    seen: set[str] = set()
    for item in contracts:
        if item.catalyst_id in seen:
            continue
        seen.add(item.catalyst_id)
        out.append(item)
    return out


def parse_usaspending(
    payload: Mapping[str, Any], *, company_name: str, today: date
) -> list[PublicContract]:
    """Adjudicaciones federales de EE. UU. con fin de performance futuro."""
    results = payload.get("results")
    if not isinstance(results, list):
        raise PublicContractsError("USAspending: falta la lista results")
    out: list[PublicContract] = []
    for row in results:
        if not isinstance(row, Mapping):
            raise PublicContractsError("USAspending: fila con forma inesperada")
        recipient = _text(_field(row, "Recipient Name", "recipient_name"))
        basis = company_match_basis(company_name, recipient)
        if basis is None:
            continue
        event_date = _first_future_date(
            (
                _field(row, "Period of Performance Current End Date"),
                _field(row, "Period of Performance Potential End Date"),
                _field(row, "End Date"),
            ),
            today,
        )
        if event_date is None:
            continue
        external_id = _text(_field(row, "generated_internal_id", "Award ID", "award_id"))
        if not external_id:
            continue
        agency = " / ".join(
            part
            for part in (
                _text(_field(row, "Awarding Agency")),
                _text(_field(row, "Awarding Sub Agency")),
            )
            if part
        )
        out.append(
            PublicContract(
                source="usaspending",
                external_id=external_id,
                matched_name=recipient,
                counterparty=agency,
                title=_text(_field(row, "Description")) or _text(_field(row, "Award ID")),
                event_date=event_date,
                event_kind="contract_end",
                url=f"https://www.usaspending.gov/award/{quote(external_id, safe='')}",
                match_basis=basis,
            )
        )
    return _dedupe(out)


def _ted_detail_url(notice: Mapping[str, Any], publication_number: str) -> str:
    links = notice.get("links")
    if isinstance(links, Mapping):
        for section in ("htmlDirect", "html", "xml"):
            value = links.get(section)
            if isinstance(value, Mapping):
                preferred = ("eng", "ENG", "MUL", "spa", "SPA")
                by_lang = {str(key).casefold(): item for key, item in value.items()}
                for lang in preferred:
                    text = _flatten_text(by_lang.get(lang.casefold()))
                    if text:
                        return text[0]
            text = _localized_text(value)
            if text:
                return text
    return f"https://ted.europa.eu/en/notice/{quote(publication_number, safe='')}"


def parse_ted(payload: Mapping[str, Any], *, company_name: str, today: date) -> list[PublicContract]:
    """Adjudicaciones TED con un ganador identificado y fecha futura.

    Las oportunidades abiertas no se usan: antes de la adjudicacion el aviso no
    nombra a un proveedor, asi que atribuirselas a una empresa seria inventar.
    """
    notices = payload.get("notices")
    if not isinstance(notices, list):
        raise PublicContractsError("TED: falta la lista notices")
    out: list[PublicContract] = []
    for notice in notices:
        if not isinstance(notice, Mapping):
            raise PublicContractsError("TED: aviso con forma inesperada")
        winners = _flatten_text(notice.get("winner-name"))
        matched: tuple[str, str] | None = None
        for winner in winners:
            basis = company_match_basis(company_name, winner)
            if basis is not None:
                matched = (winner, basis)
                break
        if matched is None:
            continue
        event_date = _first_future_date(
            (notice.get("contract-duration-end-date-lot"),),
            today,
        )
        if event_date is None:
            continue
        publication_number = _text(notice.get("publication-number"))
        if not publication_number:
            continue
        buyer = _localized_text(notice.get("buyer-name"))
        out.append(
            PublicContract(
                source="ted",
                external_id=publication_number,
                matched_name=matched[0],
                counterparty=buyer,
                title=_localized_text(notice.get("notice-title")),
                event_date=event_date,
                event_kind="contract_end",
                url=_ted_detail_url(notice, publication_number),
                match_basis=matched[1],
            )
        )
    return _dedupe(out)


def parse_contracts_finder(
    payload: Mapping[str, Any], *, company_name: str, today: date
) -> list[PublicContract]:
    """Adjudicaciones de UK Contracts Finder con fin de contrato futuro."""
    notice_list = payload.get("noticeList")
    if not isinstance(notice_list, list):
        raise PublicContractsError("Contracts Finder: falta la lista noticeList")
    out: list[PublicContract] = []
    for hit in notice_list:
        if not isinstance(hit, Mapping):
            raise PublicContractsError("Contracts Finder: resultado con forma inesperada")
        item = hit.get("item")
        if not isinstance(item, Mapping):
            continue
        supplier = _text(item.get("awardedSupplier"))
        basis = company_match_basis(company_name, supplier)
        if basis is None:
            continue
        event_date = _first_future_date((item.get("end"),), today)
        if event_date is None:
            continue
        notice_id = _text(item.get("id"))
        external_id = _text(item.get("noticeIdentifier")) or notice_id
        if not external_id or not notice_id:
            continue
        out.append(
            PublicContract(
                source="contracts_finder",
                external_id=external_id,
                matched_name=supplier,
                counterparty=_text(item.get("organisationName")),
                title=_text(item.get("title")) or _text(item.get("description")),
                event_date=event_date,
                event_kind="contract_end",
                url=f"{CONTRACTS_FINDER_NOTICE_URL}{quote(notice_id, safe='')}",
                match_basis=basis,
            )
        )
    return _dedupe(out)


@contextmanager
def _http_client(client: httpx.Client | None) -> Iterator[httpx.Client]:
    if client is not None:
        yield client
        return
    # nosemgrep: gerarai-direct-http-client -- hosts fijos (usaspending.gov, ted.europa.eu, contractsfinder.service.gov.uk) como constantes, follow_redirects=False, sin URLs de usuario
    with httpx.Client(
        # nosemgrep: gerarai-direct-http-client -- hosts fijos (usaspending.gov, ted.europa.eu, contractsfinder.service.gov.uk) como constantes, follow_redirects=False, sin URLs de usuario
        timeout=httpx.Timeout(DEFAULT_TIMEOUT_SECONDS, connect=10.0),
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
        follow_redirects=False,
    ) as owned:
        yield owned


RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
RETRY_BACKOFF_SECONDS = 1.0
MAX_RETRY_AFTER_SECONDS = 10.0


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """Retry-After del servidor si es razonable; si no, backoff lineal acotado."""
    raw = response.headers.get("Retry-After", "").strip()
    if raw:
        try:
            return max(0.0, min(float(raw), MAX_RETRY_AFTER_SECONDS))
        except ValueError:
            pass
    return min(RETRY_BACKOFF_SECONDS * attempt, MAX_RETRY_AFTER_SECONDS)


def _request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    source: str,
    body: Mapping[str, Any] | None = None,
) -> Mapping[str, Any]:
    last_status: int | None = None
    for attempt in (1, 2):
        try:
            response = client.request(method, url, json=body)
        except httpx.HTTPError as exc:
            raise PublicContractsError(f"{source}: error de red: {exc}") from exc
        if response.status_code == 200:
            break
        last_status = response.status_code
        if response.status_code not in RETRYABLE_STATUS_CODES or attempt == 2:
            raise PublicContractsError(f"{source}: HTTP {response.status_code}")
        time.sleep(_retry_delay(response, attempt))
    else:  # pragma: no cover - el bucle siempre rompe o lanza
        raise PublicContractsError(f"{source}: HTTP {last_status}")
    if len(response.content) > MAX_RESPONSE_BYTES:
        raise PublicContractsError(f"{source}: respuesta demasiado grande")
    try:
        payload = response.json()
    except (json.JSONDecodeError, ValueError) as exc:
        raise PublicContractsError(f"{source}: JSON invalido") from exc
    if not isinstance(payload, Mapping):
        raise PublicContractsError(f"{source}: respuesta JSON inesperada")
    return payload


def fetch_usaspending(
    company_name: str,
    *,
    today: date,
    client: httpx.Client | None = None,
    max_pages: int = 3,
) -> list[PublicContract]:
    term = " ".join(core_name(company_name))
    if not term or max_pages < 1:
        return []
    contracts: list[PublicContract] = []
    with _http_client(client) as http:
        for page in range(1, max_pages + 1):
            payload = _request_json(
                http,
                "POST",
                USASPENDING_URL,
                source="usaspending",
                body={
                    "filters": {
                        "recipient_search_text": [term],
                        "award_type_codes": ["A", "B", "C", "D"],
                        "time_period": [
                            {
                                "start_date": (today - timedelta(days=365 * 10)).isoformat(),
                                "end_date": today.isoformat(),
                            }
                        ],
                    },
                    "fields": list(_USASPENDING_FIELDS),
                    "page": page,
                    "limit": 100,
                    "sort": "Award Amount",
                    "order": "desc",
                },
            )
            contracts.extend(parse_usaspending(payload, company_name=company_name, today=today))
            metadata = payload.get("page_metadata")
            if not isinstance(metadata, Mapping) or not metadata.get("hasNext"):
                break
    return _dedupe(contracts)


def fetch_ted(
    company_name: str, *, today: date, client: httpx.Client | None = None
) -> list[PublicContract]:
    if not ted_enabled():
        raise PublicContractsError(
            f"ted: conector apagado; define {TED_ENABLED_ENV}=1 para activarlo"
        )
    term = " ".join(core_name(company_name))
    if not term:
        return []
    query = f'winner-name ~ "{term}" AND publication-date >= {(today - timedelta(days=365 * 10)):%Y%m%d}'
    with _http_client(client) as http:
        payload = _request_json(
            http,
            "POST",
            TED_URL,
            source="ted",
            body={
                "query": query,
                "fields": list(_TED_FIELDS),
                "page": 1,
                "limit": 50,
                "scope": "ALL",
                "paginationMode": "PAGE_NUMBER",
            },
        )
    return parse_ted(payload, company_name=company_name, today=today)


def fetch_contracts_finder(
    company_name: str, *, today: date, client: httpx.Client | None = None
) -> list[PublicContract]:
    term = " ".join(core_name(company_name))
    if not term:
        return []
    with _http_client(client) as http:
        payload = _request_json(
            http,
            "POST",
            CONTRACTS_FINDER_URL,
            source="contracts_finder",
            body={
                "searchCriteria": {
                    "keyword": term,
                    "types": ["Contract"],
                    "statuses": ["Awarded"],
                    "publishedFrom": (today - timedelta(days=365 * 10)).isoformat(),
                    "publishedTo": today.isoformat(),
                },
                "size": 100,
            },
        )
    return parse_contracts_finder(payload, company_name=company_name, today=today)


def fetch_contracts(
    source: str, company_name: str, *, today: date, client: httpx.Client | None = None
) -> list[PublicContract]:
    """Lee una fuente gratuita y devuelve solo eventos futuros y claros."""
    if source == "usaspending":
        return fetch_usaspending(company_name, today=today, client=client)
    if source == "ted":
        return fetch_ted(company_name, today=today, client=client)
    if source == "contracts_finder":
        return fetch_contracts_finder(company_name, today=today, client=client)
    raise ValueError(f"fuente de contratos publicos desconocida: {source}")


def _catalyst_keys(item: Mapping[str, Any]) -> set[str]:
    keys: set[str] = set()
    contract_id = _text(item.get("public_contract_id"))
    if contract_id:
        keys.add(f"id:{contract_id}")
    raw = "|".join(
        _text(item.get(key)) for key in ("date", "label", "url")
    )
    if raw.strip("|"):
        keys.add(f"raw:{raw}")
    return keys


def merge_contract_catalysts(
    existing: Sequence[Any] | None,
    contracts: Sequence[PublicContract],
    *,
    today: date,
    max_new: int = MAX_NEW_PER_THESIS,
) -> tuple[list[Any], list[PublicContract]]:
    """Conserva lo que ya habia, elimina eventos caducados propios y deduplica.

    Solo toca entradas con ``source`` de este modulo. Los catalizadores de otras
    fuentes se conservan tal cual. Devuelve ``(lista_final, eventos_anadidos)``.
    """
    merged: list[Any] = []
    seen: set[str] = set()
    for raw_item in existing or []:
        if not isinstance(raw_item, Mapping):
            merged.append(raw_item)
            continue
        item = dict(raw_item)
        if item.get("source") in PUBLIC_CONTRACT_SOURCES:
            event_date = parse_iso_date(item.get("date"))
            if event_date is None or event_date <= today:
                continue
        keys = _catalyst_keys(item)
        if keys & seen:
            continue
        seen.update(keys)
        merged.append(item)

    added: list[PublicContract] = []
    for contract in sorted(contracts, key=lambda item: (item.event_date, item.catalyst_id)):
        if contract.event_date <= today or len(added) >= max_new:
            continue
        candidate = contract.as_catalyst()
        keys = _catalyst_keys(candidate)
        if keys & seen:
            continue
        seen.update(keys)
        merged.append(candidate)
        added.append(contract)
    return merged, added

