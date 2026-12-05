"""Material oficial de un evento de resultados, emparejado con su filing real de la SEC.

Usa ``SECClient`` (identidad/User-Agent configurada, ritmo compartido, cache y mirror
existentes). Solo se enlaza el documento presentado a la SEC; no se copia ni resume.

Reglas (comprobadas con 8-K reales de TSLA, META y ASTS el 21-oct-2026):
- Un 8-K con Item 2.02 no siempre es un resultado trimestral (Tesla presenta un 2.02
  con produccion y entregas el dia 2 del trimestre): se empareja por ventana de fechas
  del evento (presentado entre D y D+2), no por "el ultimo 2.02".
- EX-99.1/99.2 no dicen si es nota o presentacion (Tesla trae el deck en 99.1, META solo
  la nota, ASTS nota en 99.1 y deck en 99.2): se clasifica por el encabezado real.
- Solo se enlaza un documento si su propio texto confirma el periodo del evento en contexto
  (cierre con "ended" o trimestre con año); una fecha suelta de portada no confirma y un
  "ended" de otro periodo contradice aunque la portada lleve la fecha del cierre. Ante la
  duda no hay enlace.
- Emisores extranjeros (6-K/20-F/40-F, sin Item 2.02): se empareja el 6-K de la ventana
  D..D+2 y el periodo lo confirma el propio documento, igual que con el 8-K. Como el 6-K
  de resultados es voluntario, si no hay 6-K en ventana o ningun documento confirma el
  periodo no se afirma nada (``sin_cobertura_sec``, no ``sin_filing``).
- Estados: ``ok``, ``sin_filing`` (leido bien, emisor domestico, nada en D..D+2),
  ``no_disponible`` (fallo de red/SEC: NO es ausencia), ``sin_cobertura_sec`` (emisor
  extranjero sin 6-K verificado, ticker sin CIK o fecha estimada) y ``periodo_no_coincide``.
"""

from __future__ import annotations

import asyncio
import calendar
import json
import logging
import re
import time
from datetime import date, timedelta
from html import unescape
from typing import Any

logger = logging.getLogger(__name__)

HISTORY_DAYS = 7
MATCH_WINDOW_AFTER_DAYS = 2
MAX_EXHIBITS_PER_FILING = 4
MAX_EVENTS = 8
# < 15 s: el cliente del frontend corta a los 15 s; asi siempre llega un parcial y no un {} por abort.
TOTAL_BUDGET_S = 12.0
HEAD_BYTES = 32_768
HEAD_CHARS = 12_000
OK_TTL_S = 24 * 3600
MISS_TTL_S = 10 * 60

KIND_LABEL = {"nota_prensa": "Nota de resultados", "presentacion": "Presentación", "documento": "Documento SEC"}
_EXHIBIT_RE = re.compile(r"^EX-99(\.\d+)?$", re.IGNORECASE)
_PRESS_RE = re.compile(
    r"press release|\b(reports?|announces?|provides?|reported|announced)\b[^.]{0,160}\bresults\b"
    r"|\bresults\b[^.]{0,80}\b(quarter|fiscal)\b",
    re.IGNORECASE,
)
_DECK_RE = re.compile(
    r"presentation|slides|\bbusiness update\b|\bq[1-4]\s*\d{4}\s*update\b"
    r"|\b(first|second|third|fourth) quarter \d{4}\s*(update|presentation)\b",
    re.IGNORECASE,
)
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]
_ORDINALS = ["first", "second", "third", "fourth"]
_cache: dict[str, tuple[float, dict[str, Any]]] = {}

# L2 Redis compartida entre workers y usuarios (misma frescura por estado que
# la L1: ok 24 h / miss 10 min). Sin ella cada worker de gunicorn frio repetia
# las llamadas a la SEC para los mismos eventos: /api/calendar/followed/materials
# media 2.346 ms en el barrido del piloto (2026-10-31). Fail-open siempre:
# Redis caido degrada a la L1 + SEC exactamente como antes.
_MATERIALS_REDIS_PREFIX = "cavaai:earnings-materials:v2:"


def _materials_cache_key(event: dict[str, Any]) -> str:
    # Public response identity remains ticker|date. Period verification belongs
    # to the internal identity too; never reuse a result for another quarter.
    label = (event.get("fiscal_label") or "").strip().casefold()
    return json.dumps([event["ticker"], event["date"], label], separators=(",", ":"))


def _materials_redis_key(key: str) -> str:
    return f"{_MATERIALS_REDIS_PREFIX}{key}"


def _materials_redis():
    """Cliente Redis del cache layer (backoff interno); None si no disponible."""
    try:
        from app.core.cache import _redis_client

        return _redis_client()
    except Exception:  # noqa: BLE001 - cache best-effort
        return None


def _redis_ttl_for(value: dict[str, Any]) -> int:
    return OK_TTL_S if value.get("status") == "ok" else MISS_TTL_S


def reset_cache() -> None:
    _cache.clear()


def _col(recent: dict[str, Any], name: str, index: int) -> Any:
    values = recent.get(name) or []
    return values[index] if index < len(values) else None


def _text(html: str) -> str:
    html = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.IGNORECASE)
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def is_foreign_private_issuer(submissions: dict[str, Any]) -> bool:
    forms = set(((submissions.get("filings") or {}).get("recent") or {}).get("form") or [])
    return bool(forms & {"6-K", "20-F", "40-F"}) and not (forms & {"8-K", "10-Q", "10-K"})


def pick_results_filing(
    submissions: dict[str, Any],
    event_date: date,
    *,
    forms: tuple[str, ...] = ("8-K", "8-K/A"),
    require_results_item: bool = True,
) -> dict[str, str] | None:
    """Filing de resultados entre ``event_date`` y +2 dias (el mas cercano; la forma base gana a la /A).

    Emisores domesticos: 8-K con Item 2.02. Extranjeros (``forms=("6-K", "6-K/A)",
    require_results_item=False``): el 6-K no lleva items; la ventana de fechas solo
    candidata y la confirmacion del periodo la hace el texto del propio documento.
    """
    recent = (submissions.get("filings") or {}).get("recent") or {}
    best: dict[str, str] | None = None
    last = event_date + timedelta(days=MATCH_WINDOW_AFTER_DAYS)
    for index, form in enumerate(recent.get("form") or []):
        if form not in forms:
            continue
        if require_results_item:
            items = [i.strip() for i in str(_col(recent, "items", index) or "").split(",")]
            if "2.02" not in items:
                continue
        try:
            filed = date.fromisoformat(str(_col(recent, "filingDate", index)))
        except ValueError:
            continue
        accession = str(_col(recent, "accessionNumber", index) or "")
        if not accession or not event_date <= filed <= last:
            continue
        if best is None or filed.isoformat() < best["filed_at"] or (
            filed.isoformat() == best["filed_at"] and form == forms[0]
        ):
            best = {"accession": accession, "filed_at": filed.isoformat(), "form": str(form)}
    return best


def parse_filing_index(html: str) -> list[dict[str, str]]:
    """Exhibits EX-99.x de ``<accession>-index.htm``: solo nombres simples .htm/.html/.pdf."""
    out: list[dict[str, str]] = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S | re.IGNORECASE):
        cells = [_text(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.IGNORECASE)]
        if len(cells) < 4 or not _EXHIBIT_RE.match(cells[3]):
            continue
        filename = cells[2].split(" ")[0] if cells[2] else ""
        if not filename or "/" in filename or not re.search(r"\.(htm|html|pdf)$", filename, re.IGNORECASE):
            continue
        out.append({"type": cells[3].upper(), "filename": filename})
    return out


def classify_exhibit(head_html: str) -> str:
    head = _text(head_html)[:420]
    if _PRESS_RE.search(head):
        return "nota_prensa"
    if _DECK_RE.search(head):
        return "presentacion"
    return "documento"


_ENDED_RE = re.compile(
    r"(?:quarter|period|months?|semester|year)\s+(?:ended|ending)\s+([a-z]+)\s+\d{1,2},?\s+(\d{4})",
    re.IGNORECASE,
)


_HEADING_RE = re.compile(r"<(?:h1|h2|h3|title)[^>]*>(.*?)</(?:h1|h2|h3|title)>", re.IGNORECASE | re.S)
_GUIDANCE_RE = re.compile(r"\b(guidance|outlook|forecast|gu[ií]a|previsi[oó]n(?:es)?)\b", re.IGNORECASE)


def _headline(doc_html: str, text: str) -> str:
    """Titular/periodo principal del documento: el primer encabezado (h1-h3/title)
    o, si no hay marcas, el principio del texto. Las frases de guía a futuro
    («guidance», «outlook») no son el periodo del que informa el documento y se
    retiran: una nota del T2-2025 con «guidance for second quarter 2026» habla
    del T2-2025.
    """
    headings = list(_HEADING_RE.finditer(doc_html[:6000]))
    if headings:
        headline = _text(headings[0].group(1))
    else:
        # Sin titular marcado solo vale el primer enunciado: lo que sigue ya es
        # cuerpo (guía, comparativas, texto corrido) y no es el periodo principal.
        headline = re.split(r"(?<=[.!?;])\s", text, maxsplit=1)[0][:200]
    kept = [s for s in re.split(r"(?<=[.!?;])\s+", headline) if not _GUIDANCE_RE.search(s)]
    return " ".join(kept).lower()


def check_period(doc_html: str, fiscal_label: str | None) -> str:
    """``confirmado`` / ``contradice`` / ``no_verificado`` frente al cierre del calendario ("Sep/2026").

    Confirma solo el periodo declarado en contexto: un "quarter/period/months ended ..." que
    coincide con el cierre, o el nombre del trimestre con su año EN EL TITULAR del documento
    (primer encabezado; "Second quarter 2026 results"). Una fecha suelta de portada o
    publicación ("June 5, 2026") NO confirma, y una mención del trimestre en el cuerpo tampoco:
    la guía a futuro ("guidance for second quarter 2026" en una nota del T2-2025) no es el
    periodo del que informa el documento. Si el texto declara "ended" de otro periodo y ninguno
    del cierre, contradice aunque la portada lleve una fecha del mes del cierre; las
    comparativas de otros años no tumban una confirmación real: un "ended" de OTRO AÑO
    ("quarter ended June 30, 2025" al lado del titular "second quarter 2026") es la
    comparativa habitual del año previo y no contradice el titular, mientras que un "ended" del
    MISMO año y otro mes es una declaración estructurada de otro periodo y sí contradice aunque
    el titular diga el trimestre del cierre.
    """
    match = re.match(r"^([A-Za-z]{3})/(\d{4})$", fiscal_label or "")
    if not match:
        return "no_verificado"
    abbr = [m[:3] for m in _MONTHS]
    if match.group(1).lower() not in abbr:
        return "no_verificado"
    month_index = abbr.index(match.group(1).lower())
    year = match.group(2)
    month = _MONTHS[month_index]
    text = _text(doc_html)[:6000].lower()
    ended_matches = list(_ENDED_RE.finditer(text))
    if any(m.group(1) == month and m.group(2) == year for m in ended_matches):
        return "confirmado"
    # Mismo año y otro mes: declaración estructurada de otro periodo del mismo año
    # fiscal; contradice incluso si el titular dice el trimestre del cierre.
    if any(m.group(1) in _MONTHS and m.group(2) == year for m in ended_matches):
        return "contradice"
    if month_index % 3 == 2:
        quarter = month_index // 3
        # La confirmación por nombre de trimestre se ancla al titular: el cuerpo
        # puede mencionar otros trimestres (guía, comparativas) sin informar de ellos.
        if re.search(rf"\b{_ORDINALS[quarter]} quarter,? (?:of )?{year}\b|\bq{quarter + 1}\s*{year}\b", _headline(doc_html, text)):
            return "confirmado"
    # Solo «ended» de otros años (filing viejo o comparativa sin confirmación del
    # cierre): contradice — no hay nada que respalde el periodo esperado.
    if any(m.group(1) in _MONTHS for m in ended_matches):
        return "contradice"
    return "no_verificado"


def _result(status: str, **extra: Any) -> dict[str, Any]:
    return {"status": status, "filed_at": None, "filing_url": None, "documents": [], **extra}


async def resolve_materials(
    *, sec: Any, ticker: str, event_date: date, fiscal_label: str | None, confirmed: bool | None,
    entity_name: str | None = None, exchange: str | None = None,
) -> dict[str, Any] | None:
    """Materiales del evento. ``None`` = resultado incompleto que no debe memorizarse."""
    if confirmed is False:
        return _result("sin_cobertura_sec")
    try:
        # Con nombre y bolsa de la ficha el CIK de una ficha NO-US se contrasta
        # por razón social: un homónimo US del ticker nunca aporta sus
        # materiales. Una ficha US (o sin identidad en el nombre) resuelve
        # como siempre.
        if entity_name:
            cik = await sec.cik_for_ticker(ticker, entity_name=entity_name, exchange=exchange)
        else:
            cik = await sec.cik_for_ticker(ticker)
    except Exception as exc:  # noqa: BLE001 - fallo de transporte != ausencia
        logger.warning("materiales: cik %s fallo: %s", ticker, exc)
        return _result("no_disponible")
    if not cik:
        return _result("sin_cobertura_sec")
    try:
        submissions = await sec.submissions(cik)
    except Exception as exc:  # noqa: BLE001
        logger.warning("materiales: submissions %s fallo: %s", ticker, exc)
        return _result("no_disponible")
    # Reconstruccion parcial (EFTS) sin items/formas completos: no se puede afirmar nada.
    if not isinstance(submissions, dict) or submissions.get("_fallback"):
        return _result("no_disponible")
    # SEC recent is column-oriented. Malformed columns are a provider failure,
    # not evidence that no matching results filing exists.
    filings = submissions.get("filings", {})
    if not isinstance(filings, dict):
        return _result("no_disponible")
    recent = filings.get("recent", {})
    if not isinstance(recent, dict) or any(
        not isinstance(recent.get(name, []), list)
        for name in ("form", "items", "filingDate", "accessionNumber")
    ):
        return _result("no_disponible")
    foreign = is_foreign_private_issuer(submissions)
    required_columns = ("filingDate", "accessionNumber") + (() if foreign else ("items",))
    if any(len(recent.get(name, [])) != len(recent.get("form", [])) for name in required_columns):
        return _result("no_disponible")
    filing = (
        pick_results_filing(submissions, event_date, forms=("6-K", "6-K/A"), require_results_item=False)
        if foreign
        else pick_results_filing(submissions, event_date)
    )
    if filing is None:
        # Domestico sin 8-K 2.02 en ventana: ausencia real. Extranjero sin 6-K: el
        # furnish de resultados es voluntario, asi que no se afirma ni presencia ni ausencia.
        return _result("sin_cobertura_sec" if foreign else "sin_filing")
    base = sec.filing_index_url(cik, filing["accession"])
    index_url = f"{base}{filing['accession']}-index.htm"
    try:
        raw, _ = await sec.filing_document(index_url)
    except Exception as exc:  # noqa: BLE001
        logger.warning("materiales: indice %s fallo: %s", index_url, exc)
        return _result("no_disponible", filed_at=filing["filed_at"], filing_url=index_url)
    documents: list[dict[str, str]] = []
    incomplete = False
    for exhibit in parse_filing_index(raw.decode("utf-8", "replace"))[:MAX_EXHIBITS_PER_FILING]:
        url = f"{base}{exhibit['filename']}"
        try:
            doc = await sec.filing_document_head(url, HEAD_BYTES)
        except Exception as exc:  # noqa: BLE001
            logger.warning("materiales: exhibit %s fallo: %s", url, exc)
            incomplete = True
            continue
        head = doc.decode("utf-8", "replace")[:HEAD_CHARS]
        # Sin el periodo confirmado en el texto del propio documento, ante la duda no se enlaza.
        if check_period(head, fiscal_label) != "confirmado":
            continue
        kind = classify_exhibit(head)
        documents.append({"kind": kind, "label": KIND_LABEL[kind], "exhibit": exhibit["type"], "url": url})
    if incomplete and not documents:
        return None
    if not documents:
        if foreign:
            # Habia un 6-K en la ventana pero ningun documento confirma el periodo: no se
            # puede afirmar que ese 6-K fuera (ni que no fuera) el de los resultados.
            return _result("sin_cobertura_sec", filed_at=filing["filed_at"], filing_url=index_url)
        return _result("periodo_no_coincide", filed_at=filing["filed_at"], filing_url=index_url)
    return _result("ok", filed_at=filing["filed_at"], filing_url=index_url, documents=documents)


async def materials_for_events(events: list[dict[str, Any]], today: date, *, sec: Any) -> dict[str, dict[str, Any]]:
    """Resuelve (con cache) el material de eventos ya ocurridos; nunca excede ``TOTAL_BUDGET_S``."""
    due = [
        e for e in events
        if today - timedelta(days=HISTORY_DAYS) <= date.fromisoformat(e["date"]) <= today
    ][:MAX_EVENTS]
    out: dict[str, dict[str, Any]] = {}
    pending: list[dict[str, Any]] = []
    now = time.monotonic()
    redis_client = _materials_redis()
    for event in due:
        key = f"{event['ticker']}|{event['date']}"
        # Event confirmation can change while shared caches are still fresh.
        # An estimated event never inherits links from a confirmed one.
        if event.get("confirmed") is False:
            out[key] = _result("sin_cobertura_sec")
            continue
        cache_key = _materials_cache_key(event)
        hit = _cache.get(cache_key)
        if hit and now - hit[0] < (OK_TTL_S if hit[1]["status"] == "ok" else MISS_TTL_S):
            out[key] = hit[1]
            continue
        redis_hit = None
        redis_age_s = 0.0
        if redis_client is not None:
            rkey = _materials_redis_key(cache_key)
            try:
                raw = redis_client.get(rkey)
                redis_hit = json.loads(raw) if raw else None
            except Exception:  # noqa: BLE001 - fail-open a la resolucion
                redis_hit = None
            if redis_hit is not None:
                # PTTL: la L1 hereda la EDAD de la entrada de Redis. Sin esto,
                # rehidratar reinicia la frescura y un miss llega a 10+10 min.
                try:
                    pttl_ms = redis_client.pttl(rkey)
                    if pttl_ms and pttl_ms > 0:
                        redis_age_s = max(
                            0.0, _redis_ttl_for(redis_hit) - pttl_ms / 1000.0
                        )
                except Exception:  # noqa: BLE001 - sin PTTL, frescura actual
                    redis_age_s = 0.0
        if redis_hit is not None:
            out[key] = redis_hit
            # Rehidrata la L1 del worker conservando el TTL restante de L2.
            _cache[cache_key] = (now - redis_age_s, redis_hit)
        else:
            pending.append(event)

    async def one(event: dict[str, Any]) -> None:
        key = f"{event['ticker']}|{event['date']}"
        value = await resolve_materials(
            sec=sec, ticker=event["ticker"], event_date=date.fromisoformat(event["date"]),
            fiscal_label=(event.get("fiscal_label") or "").strip().casefold() or None,
            confirmed=event.get("confirmed"), entity_name=event.get("company"),
            exchange=event.get("exchange"),
        )
        if value is None:
            return
        out[key] = value
        cache_key = _materials_cache_key(event)
        _cache[cache_key] = (time.monotonic(), value)
        if redis_client is not None:
            try:
                redis_client.set(_materials_redis_key(cache_key), json.dumps(value), ex=_redis_ttl_for(value))
            except Exception:  # noqa: BLE001 - no cachear nunca rompe la lectura
                logger.warning("materials cache: escritura Redis fallo; se sirve sin cache", exc_info=True)

    if pending:
        tasks = [asyncio.create_task(one(e)) for e in pending]
        _, not_done = await asyncio.wait(tasks, timeout=TOTAL_BUDGET_S)
        for task in not_done:
            task.cancel()
    return dict(out)


# ---------------------------------------------------------------------------
# Historico por empresa (bajo demanda, sin calendario): ultimos 8-K Item 2.02.
# ---------------------------------------------------------------------------
HISTORY_MAX_RESULTS = 8
# Un comunicado informa del trimestre recien cerrado: el cierre declarado cae 0-135 dias antes de presentarlo.
# Una comparativa del año previo (~365 dias) o una fecha lejana no sirve de periodo.
PERIOD_MAX_AGE_DAYS = 135


def results_filings(submissions: dict[str, Any], limit: int, today: date) -> list[dict[str, str]]:
    """8-K / 8-K/A con Item 2.02, mas recientes primero, ya presentados; un solo filing por fecha (la forma base gana)."""
    recent = (submissions.get("filings") or {}).get("recent") or {}
    by_date: dict[str, dict[str, str]] = {}
    for index, form in enumerate(recent.get("form") or []):
        if form not in ("8-K", "8-K/A"):
            continue
        items = [i.strip() for i in str(_col(recent, "items", index) or "").split(",")]
        if "2.02" not in items:
            continue
        try:
            filed = date.fromisoformat(str(_col(recent, "filingDate", index)))
        except ValueError:
            continue
        accession = str(_col(recent, "accessionNumber", index) or "")
        if not accession or filed > today:
            continue
        key = filed.isoformat()
        current = by_date.get(key)
        if current is None or (form == "8-K" and current["form"] != "8-K"):
            by_date[key] = {"accession": accession, "filed_at": key, "form": str(form)}
    return sorted(by_date.values(), key=lambda f: f["filed_at"], reverse=True)[: max(0, limit)]


def declared_period_label(head_html: str, filed: date) -> str | None:
    """``Mon/YYYY`` del cierre que el propio documento declara ("quarter ended September 30, 2026"), o None.

    Solo vale un cierre entre 0 y ``PERIOD_MAX_AGE_DAYS`` dias antes de la presentacion; si hay varios, el mas reciente.
    """
    text = _text(head_html)[:6000].lower()
    abbr = [m[:3] for m in _MONTHS]
    best: date | None = None
    for match in _ENDED_RE.finditer(text):
        name, year = match.group(1), int(match.group(2))
        if name not in _MONTHS:
            continue
        month = _MONTHS.index(name) + 1
        end = date(year, month, calendar.monthrange(year, month)[1])
        # El cierre declarado es el dia exacto ("september 30"); el fin de mes es una cota segura para la ventana.
        if 0 <= (filed - end).days <= PERIOD_MAX_AGE_DAYS and (best is None or end > best):
            best = end
    # Varios cierres en la ventana (la nota cita el trimestre anterior): el periodo del comunicado es el mas reciente.
    return f"{abbr[best.month - 1].title()}/{best.year}" if best else None


async def resolve_filing_materials(*, sec: Any, cik: str, filing: dict[str, str]) -> dict[str, Any] | None:
    """Nota y presentacion de UN 8-K de resultados. ``None`` = incompleto, no memorizar.

    El periodo no viene del calendario: lo declara la nota de prensa del propio filing y con ese
    cierre se confirma cada anexo (``check_period``). Sin periodo declarado no se enlaza nada.
    Estados: ``ok``, ``periodo_no_verificado`` (ningun anexo declara un cierre reciente) y ``no_disponible``.
    """
    filed = date.fromisoformat(filing["filed_at"])
    base = sec.filing_index_url(cik, filing["accession"])
    index_url = f"{base}{filing['accession']}-index.htm"
    extra = {"accession": filing["accession"], "form": filing["form"]}
    try:
        raw, _ = await sec.filing_document(index_url)
    except Exception as exc:  # noqa: BLE001 - fallo de transporte != ausencia
        logger.warning("materiales historico: indice %s fallo: %s", index_url, exc)
        return _result("no_disponible", filed_at=filing["filed_at"], filing_url=index_url, **extra)
    heads: list[tuple[dict[str, str], str]] = []
    incomplete = False
    for exhibit in parse_filing_index(raw.decode("utf-8", "replace"))[:MAX_EXHIBITS_PER_FILING]:
        url = f"{base}{exhibit['filename']}"
        try:
            doc = await sec.filing_document_head(url, HEAD_BYTES)
        except Exception as exc:  # noqa: BLE001
            logger.warning("materiales historico: exhibit %s fallo: %s", url, exc)
            incomplete = True
            continue
        heads.append(({**exhibit, "url": url}, doc.decode("utf-8", "replace")[:HEAD_CHARS]))
    label = next(
        (lab for ex, head in heads if classify_exhibit(head) == "nota_prensa" and (lab := declared_period_label(head, filed))),
        None,
    )
    if label is None:
        if incomplete:
            return None
        return _result("periodo_no_verificado", filed_at=filing["filed_at"], filing_url=index_url, **extra)
    documents = []
    for exhibit, head in heads:
        if check_period(head, label) != "confirmado":
            continue
        kind = classify_exhibit(head)
        documents.append({"kind": kind, "label": KIND_LABEL[kind], "exhibit": exhibit["type"], "url": exhibit["url"]})
    # El periodo sale de la nota que lo declara, y esa nota se confirma a si misma: documents nunca queda vacio.
    # Un anexo que fallo deja el resultado ``partial``: se muestra, pero no se memoriza (el siguiente intento lo completa).
    return _result(
        "ok", filed_at=filing["filed_at"], filing_url=index_url, documents=documents, period_label=label,
        partial=incomplete, **extra,
    )


async def history_materials(
    *, sec: Any, ticker: str, today: date, limit: int = 6, entity_name: str | None = None, exchange: str | None = None,
) -> dict[str, Any]:
    """Notas y presentaciones de los ultimos ``limit`` (max 8) resultados de una empresa, leidos de EDGAR.

    ``status``: ``ok`` (items por filing; cada uno con su estado), ``no_disponible`` (fallo de red/SEC:
    NO es ausencia) o ``sin_cobertura_sec`` (sin CIK o emisor extranjero: el 6-K de resultados es voluntario).
    """
    limit = max(1, min(int(limit), HISTORY_MAX_RESULTS))
    try:
        cik = (
            await sec.cik_for_ticker(ticker, entity_name=entity_name, exchange=exchange)
            if entity_name else await sec.cik_for_ticker(ticker)
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("materiales historico: cik %s fallo: %s", ticker, exc)
        return {"status": "no_disponible", "items": []}
    if not cik:
        return {"status": "sin_cobertura_sec", "items": []}
    try:
        submissions = await sec.submissions(cik)
    except Exception as exc:  # noqa: BLE001
        logger.warning("materiales historico: submissions %s fallo: %s", ticker, exc)
        return {"status": "no_disponible", "items": []}
    if not isinstance(submissions, dict) or submissions.get("_fallback"):
        return {"status": "no_disponible", "items": []}
    filings = submissions.get("filings", {})
    recent = filings.get("recent") if isinstance(filings, dict) else None
    if not isinstance(recent, dict) or any(
        not isinstance(recent.get(name, []), list) for name in ("form", "items", "filingDate", "accessionNumber")
    ) or any(len(recent.get(name, [])) != len(recent.get("form", [])) for name in ("items", "filingDate", "accessionNumber")):
        return {"status": "no_disponible", "items": []}
    if is_foreign_private_issuer(submissions):
        return {"status": "sin_cobertura_sec", "items": []}
    picked = results_filings(submissions, limit, today)
    out: dict[str, dict[str, Any]] = {}
    pending: list[dict[str, str]] = []
    now = time.monotonic()
    for filing in picked:
        hit = _cache.get(f"hist|{cik}|{filing['accession']}")
        if hit and now - hit[0] < (MISS_TTL_S if hit[1]["status"] == "no_disponible" else OK_TTL_S):
            out[filing["accession"]] = hit[1]
        else:
            pending.append(filing)

    async def one(filing: dict[str, str]) -> None:
        value = await resolve_filing_materials(sec=sec, cik=cik, filing=filing)
        if value is None:
            return
        out[filing["accession"]] = value
        if not value.get("partial"):
            _cache[f"hist|{cik}|{filing['accession']}"] = (time.monotonic(), value)

    if pending:
        tasks = [asyncio.create_task(one(f)) for f in pending]
        _, not_done = await asyncio.wait(tasks, timeout=TOTAL_BUDGET_S)
        for task in not_done:
            task.cancel()
    items = [
        out.get(f["accession"])
        or _result("no_disponible", filed_at=f["filed_at"], accession=f["accession"], form=f["form"])
        for f in picked
    ]
    return {"status": "ok", "items": items}
