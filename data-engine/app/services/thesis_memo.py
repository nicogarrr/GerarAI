"""Memo Markdown descargable de una tesis (solo lectura de datos persistidos).

Nunca inventa contenido: cada seccion sale de ThesisVersion/ThesisSection/
ClaimEvidence tal cual esta persistida; lo que falta se marca como
"pendiente". Siempre cierra con el aviso de que no es asesoramiento
financiero.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.tenancy import session_tenant_id, tenant_filters
from app.models import (
    Claim,
    ClaimEvidence,
    Company,
    Portfolio,
    Position,
    SourceAudit,
    ThesisSection,
    ThesisVersion,
)
from app.services.display_es import fecha_es
from app.services.memo_text_es import RATING_ES, STATUS_ES, label_es, money_thesis, percent_es
from app.services.thesis_approval_service import APPROVAL_SECTION_TITLE
from app.services.thesis_publication_gate import archived_thesis_notice, thesis_withheld_reason
from app.valuation.margin_convention import (
    MARGIN_OF_SAFETY_CONVENTION,
    MARGIN_OF_SAFETY_FORMULA,
)


def _fecha_hora_utc(value: datetime, *, en: bool = False) -> str:
    """«24 oct 2026, 09:41 UTC»: la fecha en la forma corta que usa la web.

    La ficha pinta «generada el 24 oct 2026» (formatGeneratedDate, es-ES);
    el memo es el mismo documento y no puede fechar en ISO crudo. En inglés,
    «Oct 24, 2026, 09:41 UTC» (en-US, como la web en inglés).
    """
    return f"{_date_en(value) if en else fecha_es(value)}, {value:%H:%M} UTC"


_MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MADRID = ZoneInfo("Europe/Madrid")


def _date_en(value) -> str:
    """Misma fecha que ``fecha_es`` (día de Madrid para instantes) en inglés: «Oct 18, 2026».

    Un texto que no es ISO se devuelve tal cual: nunca se inventa un día.
    """
    if value is None:
        return "n/a"
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        value = value.astimezone(_MADRID).date()
    return f"{_MONTHS_EN[value.month - 1]} {value.day}, {value.year}"


def _money_en(value, currency: str | None) -> str:
    """Valor por acción en inglés: «$343.46», «€1,234.50»; otra divisa con su código («1,234.50 GBP»)."""
    if value is None:
        return "pending"
    amount = float(value)
    sign = "-" if amount < 0 else ""
    if currency in ("USD", "EUR"):
        return f"{sign}{'$' if currency == 'USD' else '€'}{abs(amount):,.2f}"
    if currency and len(currency) == 3 and currency.isupper():
        return f"{amount:,.2f} {currency}"
    return f"{amount:,.2f}"


def _fraction_row_to_percent(line: str) -> str:
    """Fila de tabla con unidad EXPLÍCITA «fracción» y valor 0,xx -> «xx %».

    Solo si la celda de unidad dice exactamente «fracción» y el valor es un
    decimal simple; en cualquier otro caso la fila queda tal cual.
    """
    cells = line.split("|")
    # cells[0] y cells[-1] son los bordes vacíos de la fila.
    if len(cells) < 5 or cells[3].strip() != "fracción":
        return line
    raw = cells[2].strip()
    if not re.fullmatch(r"-?\d+,\d+", raw):
        return line
    # Decimal exacto: sin redondeo (0,2345 -> 23,45 %; 0,23 -> 23 %).
    pct = (Decimal(raw.replace(",", ".")) * 100).normalize()
    text = format(pct, "f").replace(".", ",")
    cells[2] = f" {text} % "
    cells[3] = " porcentaje "
    return "|".join(cells)


def _full_analysis_lines(markdown: str) -> list[str]:
    """Cuerpo del análisis persistido (thesis_markdown) listo para el memo.

    Se quita el título propio y se baja un nivel cada encabezado para que cuelgue
    de «Análisis completo». Es el mismo texto que ve la ficha: no se reescribe ni
    se rellena nada.
    """
    out: list[str] = []
    seen_refs: set[str] = set()
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if line.startswith("# "):
            continue
        if line.startswith("Doctrina de inversión") or line.startswith("Extracto documental"):
            # Contexto recuperado (biblioteca o documentos): solo la referencia
            # (título y fuente), nunca el texto del fragmento en un documento exportable.
            ref = re.split(r"\s(?:Biblioteca|Documento)\s\d+:", line, maxsplit=1)[0].rstrip()
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            line = f"- {ref} [texto del extracto omitido; consultar en la ficha]"
            out.append(line)
            continue
        # Solo campos identificados del productor, nunca prosa libre:
        # - "- Estado: `ok` publicable=True" (marca interna que contradice el estado);
        # - celdas "N hechos citados (id, id, ...)" de la tabla de procedencia
        #   (los ids siguen en la ficha).
        if line.startswith("- Estado:"):
            line = re.sub(r"\s+publicable=(?:True|False|None)\s*$", "", line)
        if line.startswith("|"):
            line = re.sub(r"(\d+ hechos? citados?) \(\d+(?:, \d+)*\)", r"\1", line)
            line = _fraction_row_to_percent(line)
        if line.startswith("### "):
            out.append(f"**{line[4:]}**")
        elif line.startswith("## "):
            out.append(f"### {line[3:]}")
        else:
            out.append(line)
    return out


def _narrative_lines(narrative: list | None) -> list[str]:
    """Secciones narrativas persistidas (mismo texto que la ficha), sin reescribir."""
    out: list[str] = []
    for section in narrative or []:
        if not isinstance(section, dict):
            continue
        # La marca técnica INFERIDO se sustituye, no se borra: la calificación
        # (interpretación a partir de titulares, no confirmada) se conserva.
        titulo = str(section.get("titulo") or "").strip()
        if re.search(r"\s*-?\s*INFERIDO$", titulo):
            titulo = re.sub(r"\s*-?\s*INFERIDO$", "", titulo).strip() + " (interpretación, no confirmado)"
        parrafos = [
            re.sub(r"^INFERIDO:\s*", "Interpretación a partir de titulares, no confirmada: ", str(p)).strip()
            for p in (section.get("parrafos") or [])
            if str(p).strip()
        ]
        if not titulo or not parrafos:
            continue
        out.append(f"### {titulo}")
        # Cada párrafo es un párrafo: con salto simple se fusionaban en uno
        # solo en Markdown y salían pegados en el PDF. Las pistas «Evidencia»
        # consecutivas siguen juntas (una lista, no párrafos separados).
        primero = True
        prev_evidencia = False
        for parrafo in parrafos:
            es_evidencia = parrafo.startswith("Evidencia ")
            if not primero and not (es_evidencia and prev_evidencia):
                out.append("")
            out.append(f"- {parrafo}" if es_evidencia else parrafo)
            primero = False
            prev_evidencia = es_evidencia
        out.append("")
    return out


def _money(value, currency: str | None) -> str:
    """Valor por acción en la divisa del listado, como la ficha (thesisMoney).

    Nunca el símbolo $ a secas: para una acción en EUR seria una cifra
    inventada. Sin cifra, «pendiente».
    """
    return money_thesis(float(value), currency) if value is not None else "pendiente"


_ENGLISH_LABELS: dict[str, str] = {
    "changes_requested": "changes requested",
    "draft_failed_audit": "draft (audit not passed)",
    "incomplete_price": "incomplete price",
    "insufficient_data": "insufficient data",
}


def _english_label(value: str | None) -> str:
    """Rating/estado guardado (clave inglesa) legible en ingles."""
    key = (value or "").strip()
    if not key:
        return "n/a"
    return _ENGLISH_LABELS.get(key, key.replace("_", " "))


_DRAFT_VALUATION_CRITERION_RE = re.compile(
    r"reverse\s*dcf|margen de seguridad|valor intr[ií]nseco"
    r"|escenario\s+(?:base|optimista|pesimista|de\s+valoraci[oó]n)"
    r"|\d+(?:[.,]\d+)?\s*(?:%|€|\$|x\b|millones|por acci[oó]n)",
    re.IGNORECASE,
)


def _num_es(value, decimals: int = 4) -> str:
    """Cantidad es-ES sin ceros de relleno: 120,0000 -> «120»; 1,5 -> «1,5»."""
    text = f"{float(value):,.{decimals}f}"
    text = text.replace(",", "@").replace(".", ",").replace("@", ".")
    if "," in text:
        text = text.rstrip("0").rstrip(",")
    return text


def _position_lines(db: Session, company: Company, *, money, day, pct, tr) -> list[str]:
    """Posición del tenant que descarga el memo y su peso en cartera.

    Solo con contexto de tenant (fail-closed: sin tenant no se lee ninguna
    posición) y solo cifras persistidas en ``positions``. El peso solo se
    calcula si TODAS las posiciones de esa cartera tienen valor en divisa
    base y ninguna está en suspenso de valoración; si no, se declara no
    disponible en vez de dar un porcentaje que no cuadra con Cartera.
    """
    if session_tenant_id(db) is None:
        return [tr(
            "Posición no disponible en este documento: se generó sin contexto de "
            "usuario, así que no se ha leído ninguna cartera.",
            "Position not available in this document: it was generated without a "
            "user context, so no portfolio was read.",
        ), ""]
    positions = [
        p for p in db.scalars(
            select(Position).where(
                Position.company_id == company.id, *tenant_filters(db, Position)
            )
        ).all()
        if p.quantity
    ]
    if not positions:
        return [tr(
            f"Sin posición registrada en {company.ticker} en la cartera del usuario "
            "a la fecha de generación de este documento. Es una tesis de seguimiento, "
            "no una posición.",
            f"No position in {company.ticker} recorded in the user's portfolio at "
            "the generation date of this document. This is a watchlist thesis, "
            "not a holding.",
        ), ""]
    out: list[str] = []
    for position in positions:
        portfolio_name = None
        if position.portfolio_id is not None:
            portfolio_name = db.scalar(
                select(Portfolio.name).where(
                    Portfolio.id == position.portfolio_id,
                    *tenant_filters(db, Portfolio),
                )
            )
        out.append(f"### {portfolio_name or tr('Cartera', 'Portfolio')}")
        out.append(tr("| Concepto | Valor |", "| Item | Value |"))
        out.append("|---|---|")
        out.append(f"| {tr('Cantidad', 'Quantity')} | {_num_es(position.quantity)} |")
        out.append(
            f"| {tr('Coste medio', 'Average cost')} | "
            f"{money(position.average_cost, position.currency)} |"
        )
        if position.valuation_hold_reason:
            out.append(
                f"| {tr('Precio de mercado', 'Market price')} | "
                + tr("valoración en suspenso", "valuation on hold")
                + f" ({position.valuation_hold_reason}) |"
            )
        else:
            out.append(
                f"| {tr('Precio de mercado', 'Market price')} | "
                f"{money(position.market_price, position.currency)} |"
            )
        if position.market_value_native is not None:
            out.append(
                f"| {tr('Valor de mercado', 'Market value')} | "
                f"{money(position.market_value_native, position.currency)} |"
            )
        if position.market_value_base is not None:
            out.append(
                f"| {tr('Valor en divisa base', 'Value in base currency')} | "
                f"{money(position.market_value_base, position.base_currency)} |"
            )
        if position.unrealized_pnl_base is not None:
            out.append(
                f"| {tr('Plusvalía latente (base)', 'Unrealized gain (base)')} | "
                f"{money(position.unrealized_pnl_base, position.base_currency)} |"
            )
        # Peso: denominador completo o nada (misma cifra que Cartera o ninguna).
        weight = None
        if position.portfolio_id is not None and position.market_value_base is not None:
            siblings = db.scalars(
                select(Position).where(
                    Position.portfolio_id == position.portfolio_id,
                    *tenant_filters(db, Position),
                )
            ).all()
            live = [p for p in siblings if p.quantity]
            if live and all(
                p.market_value_base is not None and not p.valuation_hold_reason
                for p in live
            ):
                total = sum(float(p.market_value_base) for p in live)
                if total > 0:
                    weight = float(position.market_value_base) / total
        out.append(
            f"| {tr('Peso en cartera', 'Portfolio weight')} | "
            + (pct(weight, decimals=2) if weight is not None else tr(
                "no disponible (faltan valores en divisa base o hay valoración en suspenso)",
                "not available (missing base-currency values or a valuation is on hold)",
            ))
            + " |"
        )
        out.append(
            f"| {tr('Fecha de la posición', 'Position as of')} | {day(position.as_of)} |"
        )
        if position.statement_as_of is not None:
            out.append(
                f"| {tr('Fecha del extracto', 'Statement as of')} | "
                f"{day(position.statement_as_of)} |"
            )
        out.append("")
    out.append(tr(
        "Cifras de la posición persistida del usuario (misma fuente que Cartera); "
        "no se han recalculado precios ni tipos de cambio para este documento.",
        "Figures from the user's stored position (same source as the portfolio "
        "page); prices and FX rates were not recomputed for this document.",
    ))
    out.append("")
    return out


def _sensitivity_lines(thesis: ThesisVersion, probs: dict, *, money, pct, tr) -> list[str]:
    """Sensibilidad aritmética de los escenarios persistidos frente al precio.

    No es un modelo nuevo: cada fila deriva de valor/probabilidad/precio ya
    persistidos en esta versión (valor/precio - 1 y probabilidad x valor).
    Lo que falta se marca pendiente; la suma de contribuciones se contrasta
    con el valor esperado persistido para que el lector vea si cuadra.
    """
    price = float(thesis.current_price) if thesis.current_price else None
    rows = []
    contributions = []
    for key, label, value in (
        ("bear", tr("Bajista", "Bear"), thesis.bear_value),
        ("base", "Base", thesis.base_value),
        ("bull", tr("Alcista", "Bull"), thesis.bull_value),
    ):
        prob = probs.get(key)
        prob = float(prob) if isinstance(prob, (int, float)) else None
        amount = float(value) if value is not None else None
        vs_price = (
            pct(amount / price - 1, decimals=1)
            if amount is not None and price
            else tr("pendiente", "pending")
        )
        contribution = amount * prob if amount is not None and prob is not None else None
        if contribution is not None:
            contributions.append(contribution)
        rows.append(
            f"| {label} | {money(value)} | "
            f"{pct(prob, decimals=0) if prob is not None else tr('pendiente', 'pending')} | "
            f"{vs_price} | "
            f"{money(contribution) if contribution is not None else tr('pendiente', 'pending')} |"
        )
    out = [
        tr("### Sensibilidad de escenarios (derivada)", "### Scenario sensitivity (derived)"),
        tr(
            "Aritmética sobre las cifras persistidas de esta versión, sin modelo nuevo: "
            "«frente al precio» es valor/precio del modelo - 1 y «contribución» es "
            "probabilidad x valor.",
            "Arithmetic on this version's stored figures, no new model: "
            "\"vs price\" is value/model price - 1 and \"contribution\" is "
            "probability x value.",
        ),
        "",
        tr(
            "| Escenario | Valor | Probabilidad | Frente al precio | Contribución al esperado |",
            "| Scenario | Value | Probability | Vs price | Contribution to expected |",
        ),
        "|---|---|---|---|---|",
        *rows,
        "",
    ]
    if len(contributions) == 3 and thesis.expected_value is not None:
        total = sum(contributions)
        out.append(tr(
            f"Suma de contribuciones: {money(total)} · valor esperado persistido: "
            f"{money(thesis.expected_value)}.",
            f"Sum of contributions: {money(total)} · stored expected value: "
            f"{money(thesis.expected_value)}.",
        ))
        out.append("")
    return out


def _pdf_metadata_comment(
    company: Company, thesis: ThesisVersion, *, en: bool, draft: bool
) -> str:
    """Metadatos estructurados para la portada/gráficos del PDF.

    Viajan en un comentario HTML del memo (invisible al renderizar el .md)
    solo cuando la ruta de descarga pide la variante PDF; el maquetador los
    consume y los retira del cuerpo. Todo sale de la versión persistida.
    """
    def num(value):
        return float(value) if value is not None else None

    probs = thesis.scenario_probabilities or {}
    payload = {
        "ticker": company.ticker,
        "name": company.name or company.ticker,
        "currency": company.currency,
        "version": thesis.version,
        "status": _english_label(thesis.status) if en else label_es(STATUS_ES, thesis.status),
        "rating": None if draft else (
            _english_label(thesis.rating) if en else label_es(RATING_ES, thesis.rating)
        ),
        "draft": draft,
        "generated_at": thesis.created_at.isoformat() if thesis.created_at else None,
        "updated_at": thesis.updated_at.isoformat() if thesis.updated_at else None,
        "price": None if draft else num(thesis.current_price),
        "price_as_of": (thesis.valuation_basis or {}).get("price_as_of"),
        "bear": None if draft else num(thesis.bear_value),
        "base": None if draft else num(thesis.base_value),
        "bull": None if draft else num(thesis.bull_value),
        "expected": None if draft else num(thesis.expected_value),
        "margin_of_safety": None if draft else num(thesis.margin_of_safety),
        "probabilities": {
            key: (float(probs[key]) if isinstance(probs.get(key), (int, float)) else None)
            for key in ("bear", "base", "bull")
        },
        "scores": {
            "data_confidence": thesis.data_confidence_score,
            "source_coverage": thesis.source_coverage_score,
            "red_team": thesis.red_team_score,
            "valuation_risk": thesis.valuation_risk_score,
        },
        "fingerprint": thesis.input_fingerprint,
    }
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # Un «-->» dentro de un texto cerraría el comentario antes de tiempo.
    return f"<!-- gerarai-pdf:{raw.replace('-->', '-- >')} -->"


def build_memo_markdown(
    db: Session,
    company: Company,
    thesis: ThesisVersion,
    *,
    stale: bool = False,
    latest_data_at: datetime | None = None,
    draft: bool = False,
    isolated: bool = False,
    language: str = "es",
    engine_stale: bool = False,
    include_position: bool = False,
    pdf_metadata: bool = False,
) -> str:
    """``draft=True``: memo de un borrador sin publicar, por lista blanca.

    Solo cabecera sin veredicto, catalizadores, criterios de invalidacion y
    calidad de la evidencia. Sin rating, hipotesis, resumen, valoracion,
    secciones ni fuentes: pueden llevar cifras o veredicto que la ficha oculta.

    ``include_position=True`` (solo la descarga del propio usuario) añade su
    posición y peso en cartera; por defecto no, para que la sincronización a
    conocimiento y el audio nunca lleven datos privados de cartera.
    ``pdf_metadata=True`` añade el comentario estructurado que consume la
    portada del PDF; por defecto no, para no ensuciar el .md ni el RAG.
    """
    reason = thesis_withheld_reason(db, thesis)
    if reason and language == "en":
        return (
            f"# Thesis memo - {company.ticker}\n\n"
            f"{archived_thesis_notice(thesis, reason, language)}\n\n"
            "The stored original is kept; this document does not publish its archived analysis.\n\n"
            "Informational research document. It is NOT financial advice "
            "or a recommendation to buy or sell.\n"
        )
    if reason:
        return (
            f"# Memo de tesis - {company.ticker}\n\n"
            f"{archived_thesis_notice(thesis, reason)}\n\n"
            "El original persistido se conserva; este documento no publica su análisis archivado.\n\n"
            "Documento informativo de investigación. NO es asesoramiento financiero "
            "ni recomendación de compra o venta.\n"
        )
    sections = list(
        db.scalars(
            select(ThesisSection)
            .where(ThesisSection.thesis_version_id == thesis.id)
            .order_by(ThesisSection.order_index, ThesisSection.id)
        ).all()
    )
    evidence_query = (
        select(
            Claim.statement,
            ClaimEvidence.source_url,
            ClaimEvidence.source_tier,
            ClaimEvidence.quote,
            ClaimEvidence.created_at,
        )
        .join(ClaimEvidence, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            ClaimEvidence.source_url.is_not(None),
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    )
    evidence_rows = db.execute(evidence_query.limit(30)).all()
    evidence_total = db.scalar(
        select(func.count())
        .select_from(ClaimEvidence)
        .join(Claim, ClaimEvidence.claim_id == Claim.id)
        .where(
            Claim.thesis_version_id == thesis.id,
            ClaimEvidence.source_url.is_not(None),
            *tenant_filters(db, Claim, ClaimEvidence),
        )
    ) or len(evidence_rows)

    probs = thesis.scenario_probabilities or {}
    # Ingles (Ajustes): solo el andamiaje fijo del memo; el contenido persistido
    # (hipotesis, secciones, catalizadores...) sale en el idioma en que se genero.
    en = language == "en"

    def tr(es: str, english: str) -> str:
        return english if en else es

    def pct(value: float, decimals: int = 1) -> str:
        return f"{value * 100:.{decimals}f}%" if en else percent_es(value, decimals=decimals)

    def money(value) -> str:
        return _money_en(value, company.currency) if en else _money(value, company.currency)

    def day(value) -> str:
        return _date_en(value) if en else fecha_es(value)

    pending = tr("_Pendiente._", "_Pending._")

    def _prob(key: str) -> str:
        value = probs.get(key)
        return pct(float(value), decimals=0) if isinstance(value, (int, float)) else tr("pendiente", "pending")

    lines: list[str] = []
    lines.append(f"# {tr('Memo de tesis', 'Thesis memo')} — {company.ticker} ({company.name or company.ticker})")
    lines.append("")
    if pdf_metadata:
        lines.append(_pdf_metadata_comment(company, thesis, en=en, draft=draft))
        lines.append("")
    if en:
        rating_part = "" if draft else f"rating {_english_label(thesis.rating)} · "
        lines.append(
            f"Version {thesis.version} · status {_english_label(thesis.status)} · {rating_part}"
            f"generated {_fecha_hora_utc(thesis.created_at, en=True)} · "
            f"updated {_fecha_hora_utc(thesis.updated_at, en=True)}"
        )
    else:
        rating_part = "" if draft else f"rating {label_es(RATING_ES, thesis.rating)} · "
        lines.append(
            f"Versión {thesis.version} · estado {label_es(STATUS_ES, thesis.status)} · "
            f"{rating_part}"
            f"generada {_fecha_hora_utc(thesis.created_at)} · actualizada {_fecha_hora_utc(thesis.updated_at)}"
        )
    if stale:
        when = day(latest_data_at) if latest_data_at else tr("desconocida", "unknown")
        lines.append(tr(f"\n> AVISO: tesis potencialmente DESACTUALIZADA: hay datos mas nuevos (hasta {when}).",
                        f"\n> WARNING: thesis possibly OUT OF DATE: there is newer data (up to {when})."))
    if engine_stale:
        lines.append(tr("\n> AVISO: el motor de valoracion cambio desde que se genero esta version; los numeros pueden no coincidir con la ficha actual. Regenera la tesis para recalcularla.",
                        "\n> WARNING: the valuation engine changed after this version was generated; figures may not match the current company page. Regenerate the thesis to recompute."))
    lines.append("")

    if not draft and thesis.margin_of_safety is not None:
        convention = (thesis.valuation_basis or {}).get("margin_of_safety_convention")
        if convention == MARGIN_OF_SAFETY_CONVENTION:
            lines.append(tr(
                f"> Convención del margen de seguridad: {MARGIN_OF_SAFETY_FORMULA}; "
                "V es el valor de referencia del modelo y P el precio comparable de esta versión.",
                f"> Margin of safety convention: {MARGIN_OF_SAFETY_FORMULA}; "
                "V is the model's reference value and P the comparable price of this version.",
            ))
        else:
            lines.append(tr(
                "> AVISO: margen de seguridad histórico sin convención de fórmula verificada. "
                "Se conserva la cifra y el texto originales; no se ha recalculado. "
                "No comparar este porcentaje con el margen actual (V - P) / V.",
                "> WARNING: historical margin of safety without a verified formula convention. "
                "The original figure and text are kept; it has not been recalculated. "
                "Do not compare this percentage with the current margin (V - P) / V.",
            ))
        lines.append("")

    if not draft:
        audit = db.scalars(
            select(SourceAudit)
            .where(SourceAudit.thesis_version_id == thesis.id, *tenant_filters(db, SourceAudit))
            .order_by(SourceAudit.id.desc())
            .limit(1)
        ).first()
        if audit is not None and not audit.passed:
            lines.append(tr(
                "> AVISO: la auditoría de fuentes de esta versión NO pasó. La valoración puede estar "
                "incompleta y es solo indicativa, no un veredicto. Correcciones pendientes de la auditoría:",
                "> WARNING: the source audit of this version did NOT pass. The valuation may be "
                "incomplete and is only indicative, not a verdict. Fixes pending from the audit:",
            ))
            for fix in (audit.required_fixes or [])[:5]:
                lines.append(f"> - {fix}")
            lines.append("")
        elif audit is None:
            lines.append(tr("> Sin auditoría de fuentes registrada para esta versión.",
                            "> No source audit recorded for this version."))
            lines.append("")

    if isolated:
        lines.append(tr(
            "> ARTEFACTO DE PRUEBA AISLADA: generada en una transacción con rollback; NO está "
            "persistida, ni publicada ni aprobada.",
            "> ISOLATED TEST ARTIFACT: generated in a rolled-back transaction; it is NOT "
            "stored, published or approved.",
        ))
        lines.append("")
    if not draft and thesis.status != "published":
        lines.append(tr(
            f"> ESTADO: versión en estado «{label_es(STATUS_ES, thesis.status)}», no publicada ni "
            "aprobada. Es una lectura de seguimiento, no un veredicto ni una recomendación.",
            f"> STATUS: version in status «{_english_label(thesis.status)}», not published or "
            "approved. It is a follow-up reading, not a verdict or a recommendation.",
        ))
        lines.append("")

    if draft:
        lines.append(tr(
            "> BORRADOR sin publicar. No incluye veredicto, hipótesis, resumen, "
            "valoración ni secciones de la tesis.",
            "> Unpublished DRAFT. It does not include the verdict, hypothesis, summary, "
            "valuation or sections of the thesis.",
        ))
        lines.append("")
    else:
        same_text = bool(thesis.hypothesis) and (thesis.hypothesis or "").strip() == (
            thesis.executive_summary or ""
        ).strip()
        if same_text:
            # Hipótesis y resumen idénticos: se dice una vez, no dos.
            lines.append(tr("## Hipótesis y resumen ejecutivo", "## Hypothesis and executive summary"))
            lines.append(thesis.executive_summary or pending)
            lines.append("")
        else:
            lines.append(tr("## Hipótesis", "## Hypothesis"))
            lines.append(thesis.hypothesis or pending)
            lines.append("")

            lines.append(tr("## Resumen ejecutivo", "## Executive summary"))
            lines.append(thesis.executive_summary or pending)
            lines.append("")

        # Coherencia de cifra con la pantalla de tesis (thesisScenarioDisplay):
        # el motor valora por acción ordinaria y la tesis persiste los
        # valores por unidad cotizada (listed_share_values, p. ej. por ADR)
        # y la divisa declarada (value_currency). El memo pintaba los
        # valores ordinarios crudos con company.currency: para un ADR el
        # PDF daba un valor esperado distinto (÷ ratio) al de la ficha y
        # al valor justo canónico. Misma elección y mismo rótulo de base
        # que la pantalla; sin base persistida se dice no verificada.
        basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else None
        listed = (basis or {}).get("listed_share_values")
        listed = listed if isinstance(listed, dict) else None
        ratio = (basis or {}).get("adr_ratio")
        ratio_ok = isinstance(ratio, (int, float)) and not isinstance(ratio, bool) and ratio > 0

        def scenario_value(key: str, raw):
            if listed is not None:
                value = listed.get(key)
                return float(value) if isinstance(value, (int, float)) else None
            return raw

        if listed is not None:
            basis_label = tr(" (por ADR", " (per ADR") + (f", ×{ratio:g})" if ratio_ok else ")")
        elif basis is None or (ratio_ok and ratio != 1):
            basis_label = tr(" (base por acción no verificada)", " (per-share basis not verified)")
        else:
            basis_label = ""
        value_ccy = str((basis or {}).get("value_currency") or "").strip().upper() or company.currency

        def scenario_money(key: str, raw) -> str:
            value = scenario_value(key, raw)
            if value is None:
                return tr("pendiente", "pending")
            return _money_en(value, value_ccy) if en else _money(value, value_ccy)

        lines.append(tr("## Valoración y escenarios", "## Valuation and scenarios"))
        lines.append(tr(f"| Escenario | Valor{basis_label} | Probabilidad |",
                        f"| Scenario | Value{basis_label} | Probability |"))
        lines.append("|---|---|---|")
        lines.append(f"| {tr('Bajista', 'Bear')} | {scenario_money('bear', thesis.bear_value)} | {_prob('bear')} |")
        lines.append(f"| Base | {scenario_money('base', thesis.base_value)} | {_prob('base')} |")
        lines.append(f"| {tr('Alcista', 'Bull')} | {scenario_money('bull', thesis.bull_value)} | {_prob('bull')} |")
        # El precio guardado es el que usó el modelo al generar la versión,
        # no la cotización de hoy: se rotula como tal, con la fecha de la
        # cotización solo si quedó persistida (nunca una fecha inventada).
        price_as_of = (thesis.valuation_basis or {}).get("price_as_of")
        price_label = tr("Precio del modelo", "Model price") + (
            f" {tr('al', 'as of')} {day(price_as_of)}" if price_as_of else ""
        )
        price_ccy = str((basis or {}).get("price_currency") or "").strip().upper() or value_ccy
        price_text = (
            tr("pendiente", "pending") if thesis.current_price is None
            else _money_en(thesis.current_price, price_ccy) if en
            else _money(thesis.current_price, price_ccy)
        )
        lines.append(
            f"\n{price_label}: {price_text} · {tr('Valor esperado', 'Expected value')}{basis_label}: "
            f"{scenario_money('expected', thesis.expected_value)} · {tr('Margen de seguridad', 'Margin of safety')}: "
            + (pct(float(thesis.margin_of_safety)) if thesis.margin_of_safety is not None else tr("pendiente", "pending"))
        )
        lines.append("")
        lines.extend(_sensitivity_lines(thesis, probs, money=money, pct=pct, tr=tr))

    lines.append(tr("## Catalizadores", "## Catalysts"))
    catalysts = thesis.catalysts or []
    if catalysts:
        for item in catalysts:
            if isinstance(item, dict):
                label = item.get("label") or item.get("title") or item.get("name") or str(item)
                when = item.get("date") or item.get("when") or ""
                lines.append(f"- {label}" + (f" ({when})" if when else ""))
            else:
                lines.append(f"- {item}")
    else:
        lines.append(pending)
    lines.append("")

    lines.append(tr("## Criterios de invalidación", "## Invalidation criteria"))
    criteria = thesis.invalidation_criteria or []
    if draft:
        # Un criterio con terminos o cifras de valoracion (p. ej. el reverse DCF)
        # reproduce lo que el borrador retiene. Anos y recuentos cualitativos pasan.
        criteria = [item for item in criteria if not _DRAFT_VALUATION_CRITERION_RE.search(str(item))]
    if criteria:
        for item in criteria:
            lines.append(f"- {item}")
    else:
        lines.append(pending)
    lines.append("")

    lines.append(tr("## Calidad de la evidencia", "## Evidence quality"))
    lines.append(tr(
        f"Confianza de datos {thesis.data_confidence_score}/100 · cobertura de fuentes "
        f"{thesis.source_coverage_score}/100 · red-team {thesis.red_team_score}/100 · "
        f"riesgo de valoración {thesis.valuation_risk_score}/100",
        f"Data confidence {thesis.data_confidence_score}/100 · source coverage "
        f"{thesis.source_coverage_score}/100 · red-team {thesis.red_team_score}/100 · "
        f"valuation risk {thesis.valuation_risk_score}/100",
    ))
    lines.append("")

    if include_position and not draft:
        lines.append(tr("## Posición y peso en cartera", "## Position and portfolio weight"))
        lines.extend(_position_lines(
            db, company,
            money=lambda value, currency: (
                _money_en(value, currency) if en else _money(value, currency)
            ),
            day=day, pct=pct, tr=tr,
        ))

    if not draft:
        # La aprobación por Telegram es un registro operativo, no análisis.
        sections = [sec for sec in sections if sec.title != APPROVAL_SECTION_TITLE]
        narrative = _narrative_lines(thesis.narrative_sections)
        if narrative:
            lines.append(tr("## Análisis narrativo", "## Narrative analysis"))
            lines.extend(narrative)

        if sections:
            lines.append(tr("## Secciones", "## Sections"))
            for section in sections:
                lines.append(f"### {section.title}")
                lines.append(section.body or pending)
                lines.append("")

        analysis = _full_analysis_lines(thesis.thesis_markdown or "")
        if any(item.strip() for item in analysis):
            lines.append(tr("## Análisis completo", "## Full analysis"))
            origin = (
                tr("Texto de la tesis de una ejecución aislada (no persistida)",
                   "Thesis text from an isolated run (not stored)")
                if isolated
                else tr("Texto de la tesis persistida (misma versión que la ficha)",
                        "Stored thesis text (same version as the company page)")
            )
            lines.append(tr(
                f"{origin}. Descriptivo: no garantiza que cifras, fuentes o inferencias "
                "estén validadas.",
                f"{origin}. Descriptive: it does not guarantee that figures, sources or inferences "
                "are validated.",
            ))
            lines.append("")
            lines.extend(analysis)
            lines.append("")

        if evidence_rows:
            lines.append(tr("## Fuentes", "## Sources"))
            lines.append(tr(
                "Cada afirmación con su nivel de fuente, la cita exacta registrada "
                "cuando existe y el enlace a la fuente. La fecha es la de registro "
                "de la evidencia en GerarAI, no necesariamente la de publicación.",
                "Each claim with its source tier, the exact stored quote when one "
                "exists and a link to the source. The date is when the evidence was "
                "recorded in GerarAI, not necessarily its publication date.",
            ))
            lines.append("")
            tier_es = {
                "primary": "primaria", "secondary": "secundaria",
                "official": "oficial", "inferred": "inferida",
            }
            for statement, url, tier, quote, recorded_at in evidence_rows:
                text = " ".join((statement or "").split())
                if len(text) > 300:
                    text = text[:297].rstrip() + "…"
                tier_label = tier if en else tier_es.get(tier, tier)
                entry = f"- [{tier_label}] {text}"
                if quote and str(quote).strip():
                    exact = " ".join(str(quote).split())
                    if len(exact) > 280:
                        exact = exact[:277].rstrip() + "…"
                    entry += f" — «{exact}»"
                entry += f" — [{tr('fuente', 'source')}]({url})"
                if recorded_at is not None:
                    entry += tr(
                        f" (registrada el {day(recorded_at)})",
                        f" (recorded {day(recorded_at)})",
                    )
                lines.append(entry)
            if evidence_total > len(evidence_rows):
                lines.append(tr(
                    f"- … y {evidence_total - len(evidence_rows)} evidencias más con "
                    "enlace registradas en esta versión (se muestran las 30 primeras; "
                    "el resto está en la ficha).",
                    f"- … and {evidence_total - len(evidence_rows)} more linked "
                    "evidence records in this version (first 30 shown; the rest is "
                    "on the company page).",
                ))
            lines.append("")

    if not draft:
        lines.append(tr("## Metodología y límites", "## Methodology and limits"))
        lines.append(tr(
            "Este documento se compone solo con datos persistidos de esta versión de la "
            "tesis (misma fuente que la ficha): nada se recalcula ni se completa al "
            "exportar, salvo la sensibilidad de escenarios, que es aritmética etiquetada "
            "sobre las cifras persistidas. Las cifras oficiales, inferidas y pendientes "
            "se distinguen en el texto; lo que falta se declara pendiente en vez de "
            "estimarse. El precio es el que usó el modelo al generar la versión, no la "
            "cotización de hoy, y los escenarios son salidas de un modelo con supuestos, "
            "no precios objetivo garantizados.",
            "This document is composed only from this thesis version's stored data "
            "(same source as the company page): nothing is recomputed or filled in on "
            "export, except the scenario sensitivity, which is labelled arithmetic on "
            "the stored figures. Official, inferred and pending figures are told apart "
            "in the text; what is missing is declared pending instead of estimated. "
            "The price is the one the model used when this version was generated, not "
            "today's quote, and scenarios are model outputs under assumptions, not "
            "guaranteed price targets.",
        ))
        lines.append("")
        lines.append(tr(
            "Documento de investigación con fines informativos. Not financial advice: "
            "no es asesoramiento financiero ni recomendación de compra o venta.",
            "Informational research document. Not financial advice: it is not "
            "financial advice or a recommendation to buy or sell.",
        ))
        lines.append("")

    lines.append("---")
    if isolated:
        lines.append(tr(
            f"Generado {_fecha_hora_utc(datetime.now(UTC))} desde una ejecución aislada "
            "(rollback, no persistida; sin fingerprint persistido).",
            f"Generated {_fecha_hora_utc(datetime.now(UTC), en=True)} from an isolated run "
            "(rolled back, not stored; no stored fingerprint).",
        ))
    else:
        lines.append(tr(
            f"Generado {_fecha_hora_utc(datetime.now(UTC))} desde la versión persistida "
            f"{thesis.version} (fingerprint {thesis.input_fingerprint or 'n/a'}).",
            f"Generated {_fecha_hora_utc(datetime.now(UTC), en=True)} from stored version "
            f"{thesis.version} (fingerprint {thesis.input_fingerprint or 'n/a'}).",
        ))
    lines.append(tr(
        "Documento informativo de investigación. NO es asesoramiento financiero "
        "ni recomendación de compra o venta.",
        "Informational research document. It is NOT financial advice "
        "or a recommendation to buy or sell.",
    ))
    return "\n".join(lines) + "\n"
