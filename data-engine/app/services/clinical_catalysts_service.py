"""Catálisis clínicas reales y evidencia regulatoria fechada, solo con fuentes gratuitas.

Fuentes y contrato de cada una:

1. **ClinicalTrials.gov API v2** (``/api/v2/studies``). Se buscan ensayos por
   ``query.spons`` y solo se aceptan los que cumplen TODAS estas condiciones:
   - ``overallStatus`` es uno de los estados activos (reclutando, activo sin
     reclutar, inscripción por invitación o pendiente de reclutar);
   - el ``leadSponsor.name`` normalizado coincide EXACTAMENTE con el nombre de
     la compañía normalizado (sufijos societarios fuera, sin búsqueda difusa ni
     coincidencia por colaborador);
   - ``primaryCompletionDateStruct.date`` es una fecha ISO FUTURA y no supera
     ``MAX_FUTURE_DAYS`` desde hoy.
   El parser no inventa fechas: si falta la fecha o no parsea, el ensayo se
   descarta. Las fechas con tipo ``ESTIMATED`` se marcan ``estimated: True``.

2. **openFDA Drugs@FDA** (``/drug/drugsfda.json``). Se busca por
   ``sponsor_name`` y solo se aceptan envíos con ``submission_status == "AP"``,
   fecha real de aprobación y patrocinador normalizado EXACTAMENTE igual al de
   la compañía. Son eventos PASADOS: se devuelven como evidencia fechada
   (``past: True``/``future: False``), nunca como próximo catalizador.

3. **SEC EDGAR submissions** (``data.sec.gov/submissions/CIK##########.json``).
   Se leen los 8-K/8-K/A recientes y se clasifican los items 1.01, 2.01, 2.02 y
   5.02 con la fecha real del filing. Son eventos PASADOS: igual que openFDA,
   se devuelven como evidencia (``past: True``/``future: False``). El parser no
   los convierte en catalizadores futuros.

Criterio de nombres (deliberadamente conservador): se pliegan mayúsculas y
acentos, se descartan sufijos societarios (``Inc``, ``Corp``, ``plc``, ``Ltd``,
``LLC``, ``Holdings``, ``Group``...) y se exige igualdad exacta del nombre
resultante. Una filial, un colaborador o un nombre parecido NO cuenta. Es
preferible no encontrar un ensayo a atribuírselo a otra compañía.

La red vive solo en las funciones ``fetch_*`` y ``collect_company_catalysts``;
los parsers son puros y reciben el payload ya descargado. Cualquier fallo de
transporte, HTTP o esquema se convierte en ``ClinicalCatalystsSourceError`` y,
en el colector, en un estado ``error`` para esa fuente: no se devuelven filas
inventadas ni se borran datos previos por un fallo de red.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any, cast

import httpx

from app.services.connectors.base import sec_throttle
from app.core.errors import redact_secrets
from app.services.connectors.edgar_common import resolve_user_agent

SOURCE_CLINICALTRIALS = "clinicaltrials_gov"
SOURCE_OPENFDA = "openfda_drugsfda"
SOURCE_SEC_8K = "sec_8k_item"

CLINICALTRIALS_URL = "https://clinicaltrials.gov/api/v2/studies"
OPENFDA_DRUGSFDA_URL = "https://api.fda.gov/drug/drugsfda.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_ARCHIVES_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

#: UA identificable y con contacto para ClinicalTrials.gov y openFDA. La SEC
#: usa su propio UA de navegador con contacto (``resolve_user_agent``): bloquea
#: los UA de producto aunque lleven email.
USER_AGENT = "GerarAI/0.1 (clinical catalysts; +mailto:contact@example.com)"
# nosemgrep: gerarai-direct-http-client -- hosts fijos (clinicaltrials.gov, api.fda.gov, data.sec.gov, www.sec.gov) como constantes del modulo, sin follow_redirects, sin URLs de usuario
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
DEFAULT_RECENT_DAYS = 365
MAX_FUTURE_DAYS = 1095  # 3 años; un fin primario más lejano no es accionable.
MAX_CLINICAL_TRIALS = 3
MAX_OPENFDA_EVENTS = 8
MAX_SEC_EVENTS = 20
PAGE_SIZE = 100
MAX_PAGES = 3

ACTIVE_TRIAL_STATUSES = frozenset(
    {
        "RECRUITING",
        "ACTIVE_NOT_RECRUITING",
        "ENROLLING_BY_INVITATION",
        "NOT_YET_RECRUITING",
    }
)
TRIAL_STATUS_LABELS = {
    "RECRUITING": "reclutando",
    "ACTIVE_NOT_RECRUITING": "activo, sin reclutar",
    "ENROLLING_BY_INVITATION": "inscripción por invitación",
    "NOT_YET_RECRUITING": "pendiente de reclutar",
}
PHASE_LABELS = {
    "EARLY_PHASE1": "fase 1 temprana",
    "PHASE1": "fase 1",
    "PHASE2": "fase 2",
    "PHASE3": "fase 3",
    "PHASE4": "fase 4",
    "NA": "sin fase declarada",
}
SEC_8K_ITEM_LABELS = {
    "1.01": "acuerdo material definitivo",
    "2.01": "adquisición o venta de activos completada",
    "2.02": "resultados de operaciones y situación financiera",
    "5.02": "cambio de directivos o consejeros",
}
TARGET_SEC_8K_ITEMS = frozenset(SEC_8K_ITEM_LABELS)

_LEGAL_TOKENS = frozenset(
    {
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "company",
        "ltd",
        "limited",
        "plc",
        "llc",
        "lp",
        "llp",
        "holdings",
        "holding",
        "group",
        "the",
        "and",
    }
)
_HEALTHCARE_SECTORS = frozenset({"health care", "healthcare", "salud", "health"})
_HEALTHCARE_INDUSTRY_TERMS = (
    "biotech",
    "pharma",
    "drug",
    "medical",
    "clinical",
    "diagnostic",
    "therapeutic",
    "life science",
    "health",
)
_WHITESPACE = re.compile(r"\s+")


class ClinicalCatalystsError(RuntimeError):
    """Error de esquema o de datos de las fuentes de catálisis clínica."""


class ClinicalCatalystsSourceError(ClinicalCatalystsError):
    """Una fuente concreta falló (red, HTTP o esquema); no hay filas fiables."""

    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def normalize_company_name(name: str | None) -> str:
    """Nombre comparable: sin acentos, mayúsculas, puntuación ni sufijo societario.

    ``"Pfizer Inc."`` y ``"PFIZER"`` -> ``"pfizer"``. ``"Johnson & Johnson"`` ->
    ``"johnson johnson"``. Si al quitar sufijos no queda nada, se conservan los
    tokens originales para no comparar cadenas vacías.
    """
    tokens = re.findall(r"[a-z0-9]+", _fold(str(name or "")))
    kept = [token for token in tokens if token not in _LEGAL_TOKENS]
    return " ".join(kept or tokens)


def sponsor_matches(company_name: str | None, sponsor_name: str | None) -> bool:
    """Igualdad exacta de nombres normalizados; nunca coincidencia parcial."""
    expected = normalize_company_name(company_name)
    return bool(expected) and expected == normalize_company_name(sponsor_name)


def is_healthcare(sector: str | None, industry: str | None) -> bool:
    """Sector/industria sanitaria (GICS/SIC en inglés o etiqueta en español)."""
    sector_text = _fold(str(sector or "")).strip()
    industry_text = _fold(str(industry or "")).strip()
    if sector_text in _HEALTHCARE_SECTORS:
        return True
    return any(term in industry_text for term in _HEALTHCARE_INDUSTRY_TERMS)


def _clean_text(value: Any, limit: int | None = None) -> str:
    text = _WHITESPACE.sub(" ", str(value or "")).strip()
    return text[:limit] if limit else text


def _parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _parse_openfda_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    for fmt in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw[:10] if fmt == "%Y-%m-%d" else raw, fmt).date()
        except ValueError:
            continue
    return None


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_sequence(value: Any) -> Sequence[Any]:
    return value if isinstance(value, list | tuple) else ()


def _cik_digits(cik: str | int | None) -> str | None:
    digits = str(cik or "").strip()
    if not digits.isascii() or not digits.isdigit() or len(digits) > 10:
        return None
    return digits.zfill(10)


def _request_json(
    client: httpx.Client,
    url: str,
    *,
    source: str,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str],
    not_found_is_empty: bool = False,
) -> dict[str, Any]:
    try:
        response = client.get(url, params=params, headers=dict(headers))
    except httpx.HTTPError as exc:
        raise ClinicalCatalystsSourceError(source, f"error de red: {type(exc).__name__}") from exc
    if not_found_is_empty and response.status_code == 404:
        return {}
    try:
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise ClinicalCatalystsSourceError(source, f"HTTP {response.status_code}") from exc
    try:
        payload = response.json()
    except ValueError as exc:
        raise ClinicalCatalystsSourceError(source, "respuesta no JSON") from exc
    if not isinstance(payload, dict):
        raise ClinicalCatalystsSourceError(source, "respuesta JSON sin objeto raíz")
    return payload


# ---------------------------------------------------------------------------
# ClinicalTrials.gov
# ---------------------------------------------------------------------------


def parse_clinical_trials(
    payload: Mapping[str, Any],
    company_name: str,
    *,
    today: date,
    max_future_days: int = MAX_FUTURE_DAYS,
) -> list[dict[str, Any]]:
    """Ensayos activos con fin primario futuro y patrocinador exacto.

    Descarta ensayos sin fecha, con fecha pasada, fuera de la ventana o con un
    ``leadSponsor`` que no coincide. No usa el nombre del colaborador.
    """
    studies = payload.get("studies")
    if not isinstance(studies, list):
        raise ClinicalCatalystsSourceError(SOURCE_CLINICALTRIALS, "falta la lista studies")

    found: dict[str, dict[str, Any]] = {}
    for raw_study in studies:
        study = _as_mapping(raw_study)
        protocol = _as_mapping(study.get("protocolSection"))
        identification = _as_mapping(protocol.get("identificationModule"))
        status_module = _as_mapping(protocol.get("statusModule"))
        sponsors = _as_mapping(protocol.get("sponsorCollaboratorsModule"))
        design = _as_mapping(protocol.get("designModule"))
        conditions_module = _as_mapping(protocol.get("conditionsModule"))

        status = _clean_text(status_module.get("overallStatus")).upper()
        if status not in ACTIVE_TRIAL_STATUSES:
            continue
        lead_sponsor = _as_mapping(sponsors.get("leadSponsor"))
        if not sponsor_matches(company_name, lead_sponsor.get("name")):
            continue

        completion = _as_mapping(status_module.get("primaryCompletionDateStruct"))
        completion_date = _parse_iso_date(completion.get("date"))
        if completion_date is None:
            continue
        days_ahead = (completion_date - today).days
        if days_ahead <= 0 or days_ahead > max_future_days:
            continue

        nct_id = _clean_text(identification.get("nctId")).upper()
        if not nct_id.startswith("NCT"):
            continue
        title = _clean_text(identification.get("briefTitle")) or "ensayo sin título público"
        phases = [
            PHASE_LABELS.get(str(phase).upper(), _clean_text(phase).lower())
            for phase in _as_sequence(design.get("phases"))
            if _clean_text(phase)
        ]
        phase_label = ", ".join(phases) if phases else PHASE_LABELS["NA"]
        date_type = _clean_text(completion.get("type")).upper() or "ESTIMATED"
        label = f"Fin primario de ensayo clínico {phase_label}: {title}"
        found[nct_id] = {
            "source": SOURCE_CLINICALTRIALS,
            "external_id": nct_id,
            "kind": "clinical_trial_primary_completion",
            "label": _clean_text(label, 180),
            "title": _clean_text(title, 200),
            "date": completion_date.isoformat(),
            "date_type": date_type,
            "estimated": date_type != "ACTUAL",
            "status": status,
            "status_label": TRIAL_STATUS_LABELS.get(status, status.lower()),
            "phases": phases,
            "conditions": [
                _clean_text(condition, 80)
                for condition in _as_sequence(conditions_module.get("conditions"))[:5]
                if _clean_text(condition)
            ],
            "url": f"https://clinicaltrials.gov/study/{nct_id}",
            "past": False,
            "future": True,
        }
    return sorted(found.values(), key=lambda item: (str(item["date"]), str(item["external_id"])))


def fetch_clinical_trials(
    company_name: str,
    *,
    client: httpx.Client | None = None,
    today: date | None = None,
    max_future_days: int = MAX_FUTURE_DAYS,
    page_size: int = PAGE_SIZE,
    max_pages: int = MAX_PAGES,
) -> list[dict[str, Any]]:
    """Descarga hasta ``max_pages`` páginas y parsea los ensayos válidos."""
    today = today or date.today()
    owned = client is None
    # nosemgrep: gerarai-direct-http-client -- hosts fijos (clinicaltrials.gov, api.fda.gov, data.sec.gov, www.sec.gov) como constantes del modulo, sin follow_redirects, sin URLs de usuario
    active_client = client if client is not None else httpx.Client(timeout=TIMEOUT)
    params: dict[str, Any] = {
        "query.spons": company_name,
        "filter.overallStatus": "|".join(sorted(ACTIVE_TRIAL_STATUSES)),
        "pageSize": max(1, min(page_size, 1000)),
        "fields": (
            "NCTId,BriefTitle,OverallStatus,LeadSponsorName,PrimaryCompletionDate,"
            "PrimaryCompletionDateType,Phase,Condition"
        ),
    }
    collected: dict[str, dict[str, Any]] = {}
    try:
        for _ in range(max(1, max_pages)):
            payload = _request_json(
                active_client,
                CLINICALTRIALS_URL,
                source=SOURCE_CLINICALTRIALS,
                params=params,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )
            for item in parse_clinical_trials(
                payload, company_name, today=today, max_future_days=max_future_days
            ):
                collected[str(item["external_id"])] = item
            token = payload.get("nextPageToken")
            if not isinstance(token, str) or not token:
                break
            params = {**params, "pageToken": token}
    finally:
        if owned:
            active_client.close()
    return sorted(collected.values(), key=lambda item: (str(item["date"]), str(item["external_id"])))


# ---------------------------------------------------------------------------
# openFDA Drugs@FDA
# ---------------------------------------------------------------------------


def _openfda_query_name(company_name: str) -> str:
    """Nombre para ``sponsor_name:`` sin caracteres con significado en la API."""
    tokens = re.findall(r"[A-Za-z0-9]+", _fold(company_name).upper())
    core = [token for token in tokens if token.lower() not in _LEGAL_TOKENS]
    return " ".join(core or tokens)


def _openfda_url(application_number: str, submission: Mapping[str, Any]) -> str:
    """Carta de aprobación DE ESTE envío; si no la hay, ficha oficial de la FDA."""
    for raw_doc in _as_sequence(submission.get("application_docs")):
        doc = _as_mapping(raw_doc)
        url = _clean_text(doc.get("url"))
        if url.startswith("https://") and _clean_text(doc.get("type")).lower() == "letter":
            return url
    digits = re.sub(r"\D", "", application_number)
    if digits:
        return (
            "https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm"
            f"?event=overview.process&ApplNo={digits}"
        )
    return "https://www.accessdata.fda.gov/scripts/cder/daf/"


def parse_openfda_approvals(
    payload: Mapping[str, Any],
    company_name: str,
    *,
    today: date,
    recent_days: int = DEFAULT_RECENT_DAYS,
) -> list[dict[str, Any]]:
    """Aprobaciones FDA con ``submission_status == "AP"`` y fecha real reciente."""
    if not payload or ("results" not in payload and isinstance(payload.get("error"), Mapping)):
        return []
    results = payload.get("results")
    if not isinstance(results, list):
        raise ClinicalCatalystsSourceError(SOURCE_OPENFDA, "falta la lista results")

    cutoff = today - timedelta(days=max(0, recent_days))
    found: dict[str, dict[str, Any]] = {}
    for raw_result in results:
        result = _as_mapping(raw_result)
        if not sponsor_matches(company_name, result.get("sponsor_name")):
            continue
        application_number = _clean_text(result.get("application_number")).upper()
        if not application_number:
            continue
        products = _as_sequence(result.get("products"))
        brand = ""
        for raw_product in products:
            brand = _clean_text(_as_mapping(raw_product).get("brand_name"))
            if brand:
                break
        submissions = _as_sequence(result.get("submissions"))
        for raw_submission in submissions:
            submission = _as_mapping(raw_submission)
            if _clean_text(submission.get("submission_status")).upper() != "AP":
                continue
            approved_on = _parse_openfda_date(submission.get("submission_status_date"))
            if approved_on is None or approved_on < cutoff or approved_on > today:
                continue
            submission_type = _clean_text(submission.get("submission_type")).upper()
            submission_number = _clean_text(submission.get("submission_number"))
            class_description = _clean_text(
                submission.get("submission_class_code_description")
            )
            event_key = f"{application_number}:{submission_type}:{submission_number}"
            description = class_description or "aprobación"
            label = (
                f"Aprobación FDA ({description}): {brand or application_number} "
                f"({application_number})"
            )
            found[event_key] = {
                "source": SOURCE_OPENFDA,
                "external_id": event_key,
                "kind": "fda_approval",
                "label": _clean_text(label, 200),
                "title": _clean_text(brand, 120) or application_number,
                "date": approved_on.isoformat(),
                "application_number": application_number,
                "submission_type": submission_type,
                "submission_number": submission_number,
                "submission_class": _clean_text(submission.get("submission_class_code")),
                "submission_class_description": class_description,
                "review_priority": _clean_text(submission.get("review_priority")),
                "url": _openfda_url(application_number, submission),
                "past": True,
                "future": False,
            }
    return sorted(found.values(), key=lambda item: (str(item["date"]), str(item["external_id"])), reverse=True)


def fetch_openfda_approvals(
    company_name: str,
    *,
    client: httpx.Client | None = None,
    today: date | None = None,
    recent_days: int = DEFAULT_RECENT_DAYS,
) -> list[dict[str, Any]]:
    """Consulta Drugs@FDA por patrocinador y filtra localmente por nombre exacto."""
    today = today or date.today()
    query_name = _openfda_query_name(company_name)
    if not query_name:
        return []
    owned = client is None
    # nosemgrep: gerarai-direct-http-client -- hosts fijos (clinicaltrials.gov, api.fda.gov, data.sec.gov, www.sec.gov) como constantes del modulo, sin follow_redirects, sin URLs de usuario
    active_client = client if client is not None else httpx.Client(timeout=TIMEOUT)
    try:
        payload = _request_json(
            active_client,
            OPENFDA_DRUGSFDA_URL,
            source=SOURCE_OPENFDA,
            params={"search": f"sponsor_name:{query_name}", "limit": 100},
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
            not_found_is_empty=True,
        )
    finally:
        if owned:
            active_client.close()
    events = parse_openfda_approvals(
        payload, company_name, today=today, recent_days=recent_days
    )
    return events[:MAX_OPENFDA_EVENTS]


# ---------------------------------------------------------------------------
# SEC EDGAR 8-K
# ---------------------------------------------------------------------------


def _sec_item_codes(raw_items: Any) -> list[str]:
    return [
        code.strip()
        for code in str(raw_items or "").split(",")
        if code.strip() in TARGET_SEC_8K_ITEMS
    ]


def _sec_filing_url(cik: str, accession: str, primary_document: str) -> str:
    accession_clean = accession.replace("-", "")
    if not accession_clean:
        return f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={int(cik)}"
    if primary_document:
        return SEC_ARCHIVES_URL.format(
            cik=int(cik), accession=accession_clean, document=primary_document
        )
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession_clean}/"


def parse_sec_8k_events(
    payload: Mapping[str, Any],
    cik: str | int,
    *,
    today: date,
    recent_days: int = DEFAULT_RECENT_DAYS,
) -> list[dict[str, Any]]:
    """Items 1.01/2.01/2.02/5.02 de 8-K recientes, siempre como evento pasado."""
    cik_digits = _cik_digits(cik)
    if cik_digits is None:
        raise ClinicalCatalystsSourceError(SOURCE_SEC_8K, "CIK no válido")
    filings = _as_mapping(payload.get("filings"))
    recent = _as_mapping(filings.get("recent"))
    if not recent:
        raise ClinicalCatalystsSourceError(SOURCE_SEC_8K, "faltan filings.recent")
    forms = recent.get("form")
    filing_dates = recent.get("filingDate")
    items = recent.get("items")
    accessions = recent.get("accessionNumber")
    primary_documents = recent.get("primaryDocument")
    report_dates = recent.get("reportDate")
    for name, values in (
        ("form", forms),
        ("filingDate", filing_dates),
        ("items", items),
        ("accessionNumber", accessions),
        ("primaryDocument", primary_documents),
    ):
        if not isinstance(values, list):
            raise ClinicalCatalystsSourceError(SOURCE_SEC_8K, f"falta filings.recent.{name}")

    form_rows = cast(list[Any], forms)
    filing_date_rows = cast(list[Any], filing_dates)
    item_rows = cast(list[Any], items)
    accession_rows = cast(list[Any], accessions)
    document_rows = cast(list[Any], primary_documents)
    report_date_rows = cast(list[Any], report_dates) if isinstance(report_dates, list) else []

    cutoff = today - timedelta(days=max(0, recent_days))
    found: dict[str, dict[str, Any]] = {}
    for index, form in enumerate(form_rows):
        form_text = _clean_text(form).upper()
        if not form_text.startswith("8-K"):
            continue
        filed_on = _parse_iso_date(
            filing_date_rows[index] if index < len(filing_date_rows) else None
        )
        if filed_on is None or filed_on < cutoff or filed_on > today:
            continue
        accession = _clean_text(accession_rows[index] if index < len(accession_rows) else "")
        primary_document = _clean_text(
            document_rows[index] if index < len(document_rows) else ""
        )
        report_date = _parse_iso_date(
            report_date_rows[index] if index < len(report_date_rows) else None
        )
        url = _sec_filing_url(cik_digits, accession, primary_document)
        for item_code in _sec_item_codes(item_rows[index] if index < len(item_rows) else ""):
            item_label = SEC_8K_ITEM_LABELS[item_code]
            event_key = f"{accession or filed_on.isoformat()}:{item_code}"
            found[event_key] = {
                "source": SOURCE_SEC_8K,
                "external_id": event_key,
                "kind": "sec_8k_item",
                "item": item_code,
                "item_label": item_label,
                "label": f"8-K {item_code} ({item_label}), presentado el {filed_on.isoformat()}",
                "title": f"8-K {item_code}: {item_label}",
                "date": filed_on.isoformat(),
                "filing_date": filed_on.isoformat(),
                "report_date": report_date.isoformat() if report_date else None,
                "form": form_text,
                "accession": accession,
                "url": url,
                "past": True,
                "future": False,
            }
    return sorted(
        found.values(),
        key=lambda item: (str(item["date"]), str(item["external_id"])),
        reverse=True,
    )[:MAX_SEC_EVENTS]


def fetch_sec_8k_events(
    cik: str | int | None,
    *,
    client: httpx.Client | None = None,
    today: date | None = None,
    recent_days: int = DEFAULT_RECENT_DAYS,
    throttle: Callable[[], None] = sec_throttle,
) -> list[dict[str, Any]]:
    """Descarga submissions de la SEC con UA de contacto y ritmo compartido."""
    cik_digits = _cik_digits(cik)
    if cik_digits is None:
        raise ClinicalCatalystsSourceError(SOURCE_SEC_8K, "sin CIK")
    today = today or date.today()
    owned = client is None
    # nosemgrep: gerarai-direct-http-client -- hosts fijos (clinicaltrials.gov, api.fda.gov, data.sec.gov, www.sec.gov) como constantes del modulo, sin follow_redirects, sin URLs de usuario
    active_client = client if client is not None else httpx.Client(timeout=TIMEOUT)
    try:
        throttle()
        payload = _request_json(
            active_client,
            SEC_SUBMISSIONS_URL.format(cik=cik_digits),
            source=SOURCE_SEC_8K,
            headers={
                "User-Agent": resolve_user_agent(),
                "Accept": "application/json",
            },
        )
    finally:
        if owned:
            active_client.close()
    return parse_sec_8k_events(payload, cik_digits, today=today, recent_days=recent_days)


# ---------------------------------------------------------------------------
# Colector y mezcla con la tesis
# ---------------------------------------------------------------------------


def collect_company_catalysts(
    company_name: str,
    *,
    cik: str | int | None = None,
    client: httpx.Client | None = None,
    today: date | None = None,
    recent_days: int = DEFAULT_RECENT_DAYS,
    throttle: Callable[[], None] = sec_throttle,
) -> dict[str, Any]:
    """Recoge las tres fuentes por separado; un fallo no invalida las demás.

    Devuelve ``future_catalysts`` (solo ClinicalTrials.gov, fechas futuras),
    ``past_events`` (openFDA y 8-K, siempre ``past: True``) y el estado de cada
    fuente. Si una fuente falla, su lista queda vacía y ``sources`` lo marca
    como ``error``; nunca se rellena con datos de otra fuente.
    """
    today = today or date.today()
    owned = client is None
    # nosemgrep: gerarai-direct-http-client -- hosts fijos (clinicaltrials.gov, api.fda.gov, data.sec.gov, www.sec.gov) como constantes del modulo, sin follow_redirects, sin URLs de usuario
    active_client = client if client is not None else httpx.Client(timeout=TIMEOUT)
    future: list[dict[str, Any]] = []
    past_events: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    sources: dict[str, str] = {}
    try:
        try:
            future.extend(
                fetch_clinical_trials(
                    company_name,
                    client=active_client,
                    today=today,
                )[:MAX_CLINICAL_TRIALS]
            )
            sources[SOURCE_CLINICALTRIALS] = "ok"
        except ClinicalCatalystsError as exc:
            sources[SOURCE_CLINICALTRIALS] = "error"
            errors.append({"source": SOURCE_CLINICALTRIALS, "error": redact_secrets(f"{type(exc).__name__}: {exc}")[:200]})

        try:
            past_events.extend(
                fetch_openfda_approvals(
                    company_name,
                    client=active_client,
                    today=today,
                    recent_days=recent_days,
                )
            )
            sources[SOURCE_OPENFDA] = "ok"
        except ClinicalCatalystsError as exc:
            sources[SOURCE_OPENFDA] = "error"
            errors.append({"source": SOURCE_OPENFDA, "error": redact_secrets(f"{type(exc).__name__}: {exc}")[:200]})

        if cik is None or not str(cik).strip():
            sources[SOURCE_SEC_8K] = "skipped"
        else:
            try:
                past_events.extend(
                    fetch_sec_8k_events(
                        cik,
                        client=active_client,
                        today=today,
                        recent_days=recent_days,
                        throttle=throttle,
                    )
                )
                sources[SOURCE_SEC_8K] = "ok"
            except ClinicalCatalystsError as exc:
                sources[SOURCE_SEC_8K] = "error"
                errors.append({"source": SOURCE_SEC_8K, "error": redact_secrets(f"{type(exc).__name__}: {exc}")[:200]})
    finally:
        if owned:
            active_client.close()

    return {
        "as_of": today.isoformat(),
        "future_catalysts": future[:MAX_CLINICAL_TRIALS],
        "past_events": past_events,
        "sources": sources,
        "errors": errors,
    }


def _catalyst_key(item: Mapping[str, Any]) -> str:
    external_id = _clean_text(item.get("external_id"))
    if external_id:
        return f"{item.get('source')}:{external_id}"
    return f"{item.get('source')}:{item.get('label')}:{item.get('date')}"


def merge_clinical_trial_catalysts(
    existing: Sequence[Any] | None,
    fresh: Sequence[Mapping[str, Any]],
    *,
    today: date,
    max_new: int = MAX_CLINICAL_TRIALS,
) -> tuple[list[Any], list[dict[str, Any]]]:
    """Sustituye solo los catalizadores de ClinicalTrials.gov por los frescos.

    - Conserva el resto de catalizadores (resultados, dividendos, oficiales...).
      Si una tesis antigua guardó cadenas en vez de objetos, no se pierden.
    - Elimina los ensayos clínicos antiguos: si su fecha ya pasó, no deben
      seguir presentándose como futuros.
    - Deduplica por ``source:external_id`` y descarta fechas pasadas o ausentes.
    - Devuelve ``(lista_final, añadidos)``; si no hay cambios, la lista final es
      igual a la existente.
    """
    kept: list[Any] = []
    seen: set[str] = set()
    for raw_item in existing or []:
        if not isinstance(raw_item, Mapping):
            kept.append(raw_item)
            continue
        candidate = dict(raw_item)
        if candidate.get("source") == SOURCE_CLINICALTRIALS:
            continue
        key = _catalyst_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        kept.append(candidate)

    added: list[dict[str, Any]] = []
    for raw_item in fresh:
        if len(added) >= max(0, max_new):
            break
        if raw_item.get("source") != SOURCE_CLINICALTRIALS:
            continue
        event_date = _parse_iso_date(raw_item.get("date"))
        if event_date is None or event_date <= today:
            continue
        candidate = dict(raw_item)
        key = _catalyst_key(candidate)
        if key in seen:
            continue
        seen.add(key)
        kept.append(candidate)
        added.append(candidate)
    return kept, added
