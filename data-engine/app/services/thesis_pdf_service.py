"""Servicio de exportación de tesis de inversión a formato PDF.

Fulfills: VAL-DATA-005 (y satisface VAL-DATA-001)
Expected Behavior:
- PDF generado con biblioteca estándar (matplotlib/pypdf) 100% en Python (EUR0)
- Diseño profesional con branding GerarAI y texto visible en español
- Incluye resumen ejecutivo, composición de cartera/posiciones y secciones de análisis
- Generación de descarga en <5 segundos
- Sanitización rigurosa de nombres de archivo contra inyección de comandos o cabeceras
"""

from __future__ import annotations

import io
import re
import textwrap
import unicodedata
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from sqlalchemy import desc, select
from sqlalchemy.orm import Session, selectinload

if TYPE_CHECKING:
    # Solo tipos: el import real es perezoso (ver _new_page/build_thesis_pdf).
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure

from app.core.local_date import local_today
from app.models.entities import (
    Claim,
    ClaimEvidence,
    Portfolio,
    Position,
    ThesisSection,
    ThesisVersion,
)
from app.schemas.api import VALUATION_WITHHELD_REASON, valuation_uses_inferred_inputs
from app.services.company_resolver import resolve_company
from app.services.fair_value_service import resolve_fair_values
from app.services.position_value import position_base_value
from app.services.thesis_completeness import (
    completeness_gate_enabled,
    evaluate_thesis_completeness,
)
from app.services.thesis_discovery_sweep import discovery_sweep_enabled
from app.services.thesis_lean_seal import lean_seal_lines, lean_seal_of
from app.services.thesis_professional_standard import professional_standard_enabled
from app.services.thesis_publication_gate import archived_thesis_notice, thesis_withheld_reason
from app.services.thesis_service import ThesisService
from app.services.user_context import num_es
from app.valuation.currency import listing_currency, normalize_currency
from app.valuation.margin_convention import (
    guarded_stored_margin,
    guarded_upside,
    margin_convention_known,
    percent_sanity_reason_es,
)


@dataclass
class PdfSection:
    """Sección de texto de la tesis."""

    title: str
    body: str = ""


@dataclass
class HoldingItem:
    """Activo o posición en cartera. price/value a None = sin dato verificado (se muestra N/D)."""

    ticker: str
    shares: float
    price: float | None
    value: float | None
    weight: str
    currency: str = ""
    price_is_cost: bool = False
    value_currency: str = ""


@dataclass
class ThesisPdfData:
    """Estructura de datos para generar el PDF de una tesis o cartera."""

    ticker: str = ""
    company_name: str = ""
    portfolio_name: str = ""
    version: int = 1
    # rating=None -> sin insignia (los informes de cartera no tienen calificación)
    rating: str | None = None
    status: str = "draft"
    generated_on: str = ""
    executive_summary: str = ""
    provenance: str = ""
    sections: list[PdfSection] = field(default_factory=list)
    holdings: list[HoldingItem] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    decision_summary: list[str] = field(default_factory=list)


def sanitize_pdf_filename(raw_name: str, fallback: str = "gerarai-tesis") -> str:
    """Sanitiza el nombre de archivo eliminando caracteres peligrosos (SSRF/Command Injection)."""
    normalized = unicodedata.normalize("NFKD", raw_name).encode("ascii", "ignore").decode("ascii")
    # Solo alfanuméricos, guiones y puntos
    clean = re.sub(r"[^a-zA-Z0-9_\.-]", "-", normalized)
    clean = re.sub(r"-+", "-", clean).strip("-.")
    return clean[:64] or fallback


def _new_page() -> tuple[Figure, Axes]:
    """Página A4 con lienzo fijo 0-1.

    Sin límites explícitos, matplotlib autoescala los ejes con los artistas
    (rectángulo de cabecera, líneas separadoras): la cabecera acababa ocupando
    media página y los textos por debajo del separador salían del área visible.
    """
    # Import perezoso: matplotlib cuesta ~4 s en frío (font_manager escanea las
    # fuentes del contenedor) y el API lo pagaba en CADA arranque aunque el PDF
    # se exporta una vez al día. El primer PDF de un proceso frío lo paga él;
    # el calentado en segundo plano del arranque (main._start_pdf_warmup) lo
    # adelanta en producción.
    import matplotlib.pyplot as plt

    fig = plt.figure(figsize=(8.27, 11.69), dpi=100)
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_axis_off()
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    return fig, ax



def _build_readable_pdf(data: ThesisPdfData) -> bytes:
    """Maqueta legible (tras flag): cuerpo 11 pt, línea de 70 caracteres,
    interlineado 1,5, párrafos cortos con blanco y paginación completa.

    A diferencia de la maqueta heredada (2 páginas fijas que truncaban
    secciones y citas), aquí todo el contenido fluye y salta de página:
    más páginas si hace falta, nada recortado en silencio.
    """
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import Rectangle

    from app.services.thesis_pdf_readability import (
        BACKEND_BODY_PT,
        BACKEND_LEADING,
        BACKEND_TABLE_PT,
        BACKEND_WRAP_CHARS,
        split_paragraph,
    )

    left, right = 0.11, 0.89
    top, bottom = 0.93, 0.07
    # Alto de línea en fracción de página: pt / (11,69 in * 72 pt/in).
    line_h = (BACKEND_BODY_PT * BACKEND_LEADING) / 841.68
    buf = io.BytesIO()
    page_no = 0
    fig = ax = None
    y = top

    def new_page(first: bool = False) -> None:
        nonlocal fig, ax, y, page_no
        if fig is not None:
            pdf.savefig(fig)
            plt.close(fig)
        page_no += 1
        fig, ax = _new_page()
        y = top
        if not first:
            ax.plot([left, right], [0.955, 0.955], color="#0f172a", lw=1.5)
            ax.text(left, 0.968, "GerarAI", fontsize=10, weight="bold", color="#0f766e")
            ax.text(right, 0.968, f"Página {page_no}", fontsize=9.5, color="#64748b", ha="right")

    def ensure(lines: int = 1) -> None:
        if y - lines * line_h < bottom:
            new_page()

    def block(
        text: str,
        *,
        size: float = BACKEND_BODY_PT,
        weight: str = "normal",
        color: str = "#1e293b",
        wrap: int = BACKEND_WRAP_CHARS,
        indent: float = 0.0,
        space_after: float = 0.012,
        leading: float = BACKEND_LEADING,
    ) -> None:
        nonlocal y
        wrapped = textwrap.fill(text, width=wrap) if wrap else text
        lines = wrapped.split("\n")
        lh = (size * leading) / 841.68
        # Un bloque que no cabe entero salta si es corto; si es largo se
        # parte por líneas entre páginas (nunca se sale del lienzo).
        for line in lines:
            if y - lh < bottom:
                new_page()
            ax.text(left + indent, y, line, fontsize=size, weight=weight,
                    color=color, va="top", linespacing=leading)
            y -= lh
        y -= space_after

    def paragraphs(text: str, **kw) -> None:
        for chunk in re.split(r"\n\s*\n", text.strip()):
            chunk = " ".join(chunk.split())
            if not chunk:
                continue
            for part in split_paragraph(chunk):
                block(part, space_after=0.014, **kw)

    with PdfPages(buf) as pdf:
        new_page(first=True)
        # Portada sobria: marca, título grande, metadatos legibles.
        ax.add_patch(Rectangle((0, 0.90), 1, 0.10, facecolor="#0f172a", edgecolor="none"))
        ax.text(left, 0.962, "GERARAI", fontsize=18, weight="bold", color="#38bdf8", va="center")
        ax.text(left, 0.928, "Informe de tesis de inversión", fontsize=11, color="#cbd5e1", va="center")
        date_str = data.generated_on or "Fecha no especificada"
        ax.text(right, 0.945, date_str, fontsize=10, color="#cbd5e1", ha="right", va="center")
        y = 0.865
        if data.ticker and data.company_name:
            main_title = f"{data.company_name} ({data.ticker})"
        elif data.portfolio_name:
            main_title = f"Cartera: {data.portfolio_name}"
        else:
            main_title = data.company_name or data.ticker or "Informe de Inversión"
        block(main_title, size=20, weight="bold", wrap=42, space_after=0.006, leading=1.25)
        meta_parts = [f"Versión v{data.version}"]
        if data.rating:
            meta_parts.append(f"Rating: {data.rating}")
        if data.status:
            meta_parts.append(f"Estado: {data.status}")
        if data.provenance:
            meta_parts.append(f"Procedencia: {data.provenance}")
        block(" · ".join(meta_parts), size=10, color="#64748b", space_after=0.02)
        ax.plot([left, right], [y + 0.008, y + 0.008], color="#0f766e", lw=1.5)

        block("Resumen ejecutivo", size=15, weight="bold", wrap=0, space_after=0.01, leading=1.3)
        paragraphs(data.executive_summary.strip() or "Sin resumen ejecutivo disponible.")

        if data.decision_summary:
            ensure(3)
            block("Resumen de decisión", size=15, weight="bold", wrap=0,
                  space_after=0.01, leading=1.3)
            for item in data.decision_summary:
                for part in split_paragraph(item):
                    block(f"•  {part}", wrap=BACKEND_WRAP_CHARS - 3,
                          indent=0.015, space_after=0.012)

        if data.holdings:
            ensure(4)
            block("Composición de la cartera", size=15, weight="bold", wrap=0,
                  space_after=0.012, leading=1.3)

            def _fmt(v: float | None, ccy: str, is_cost: bool = False) -> str:
                if v is None:
                    return "n/d"
                return (f"{num_es(v)} {ccy}".strip()) + (" *" if is_cost else "")

            rows = [["Activo", "Títulos", "Precio", "Valor", "Peso"]]
            for h in data.holdings:
                rows.append([h.ticker, num_es(h.shares),
                             _fmt(h.price, h.currency, h.price_is_cost),
                             _fmt(h.value, h.value_currency), h.weight])
            # Tabla con relleno: filas de 0,034 de página (~28 pt) a 9,5 pt.
            row_h = 0.034
            idx = 0
            while idx < len(rows):
                fit = max(2, int((y - bottom) / row_h))
                chunk = [rows[0]] + rows[max(1, idx): idx + fit] if idx else rows[:fit]
                if len(chunk) < 2:
                    new_page()
                    continue
                tbl = ax.table(
                    cellText=chunk,
                    colWidths=[0.18, 0.16, 0.24, 0.24, 0.18],
                    loc="center",
                    bbox=[left, y - row_h * len(chunk), right - left, row_h * len(chunk)],
                )
                tbl.auto_set_font_size(False)
                tbl.set_fontsize(BACKEND_TABLE_PT)
                for (r, _c), cell in tbl.get_celld().items():
                    cell.set_edgecolor("#cbd5e1")
                    cell.PAD = 0.06
                    if r == 0:
                        cell.set_facecolor("#0f766e")
                        cell.set_text_props(weight="bold", color="white")
                    else:
                        cell.set_facecolor("#ffffff" if r % 2 == 1 else "#f3f4f6")
                        cell.set_text_props(color="#1e293b")
                y -= row_h * len(chunk) + 0.016
                idx += len(chunk) - (1 if idx else 0)
                if idx < len(rows):
                    new_page()
            if any(h.price_is_cost for h in data.holdings):
                block("* Sin cotización disponible: valorado al coste de adquisición "
                      "o al precio de la última operación.",
                      size=9.5, color="#64748b")

        for sec in data.sections:
            ensure(4)
            block(sec.title, size=15, weight="bold", wrap=52,
                  space_after=0.01, leading=1.3)
            for raw in re.split(r"\n\s*\n", (sec.body or "").strip()):
                chunk = raw.strip()
                if not chunk:
                    continue
                for line in chunk.splitlines():
                    stripped = line.strip()
                    if not stripped or re.fullmatch(r"\|?[\s:|-]+\|?", stripped):
                        continue
                    if stripped.startswith("### "):
                        ensure(3)
                        block(stripped[4:], size=12.5, weight="bold", wrap=58,
                              space_after=0.008, leading=1.3)
                    elif stripped.startswith(("## ", "# ")):
                        ensure(3)
                        block(stripped.lstrip("# ").strip(), size=13.5,
                              weight="bold", wrap=54, space_after=0.008, leading=1.3)
                    elif stripped.startswith(("- ", "* ")):
                        for part in split_paragraph(stripped[2:]):
                            block(f"•  {part}", wrap=BACKEND_WRAP_CHARS - 3,
                                  indent=0.015, space_after=0.01)
                    elif stripped.startswith("|"):
                        cells = [c.strip() for c in stripped.strip("|").split("|")]
                        block(" · ".join(cells), size=BACKEND_TABLE_PT,
                              wrap=BACKEND_WRAP_CHARS, space_after=0.008)
                    else:
                        for part in split_paragraph(" ".join(stripped.split())):
                            block(part, space_after=0.014)

        if data.citations:
            ensure(4)
            block("Fuentes y evidencias consultadas", size=15, weight="bold",
                  wrap=0, space_after=0.01, leading=1.3)
            for cit in data.citations:
                block(f"•  {cit}", size=9.5, wrap=BACKEND_WRAP_CHARS - 2,
                      indent=0.015, space_after=0.01)

        ensure(5)
        y -= 0.01
        ax.add_patch(Rectangle((left, y - 0.075), right - left, 0.075,
                               facecolor="#fffbeb", edgecolor="#f59e0b"))
        disclaimer = (
            "Aviso legal: este informe tiene fines exclusivamente informativos. "
            "No constituye asesoramiento financiero personalizado ni recomendación "
            "de inversión. Rentabilidades pasadas no garantizan rendimientos futuros."
        )
        ax.text(left + 0.02, y - 0.012, textwrap.fill(disclaimer, width=66),
                fontsize=9.5, color="#92400e", va="top", linespacing=1.45)
        y -= 0.09
        ax.text(left, 0.035, "GerarAI — documento informativo, no es asesoramiento financiero",
                fontsize=9, color="#94a3b8", va="bottom")
        pdf.savefig(fig)
        plt.close(fig)
        fig = None
    return buf.getvalue()


def build_thesis_pdf(data: ThesisPdfData, *, readable: bool = False) -> bytes:
    """Construye un documento PDF vectorial de alta calidad con branding GerarAI.

    ``readable`` (flag de legibilidad) usa la maqueta amplia paginada;
    apagado, la maqueta heredada de dos páginas, idéntica a la de antes.
    """
    if readable:
        return _build_readable_pdf(data)
    # Import perezoso (mismo motivo que _new_page): el arranque del API no paga
    # matplotlib; tras el primer import estas líneas son una consulta a
    # sys.modules.
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.patches import Rectangle

    buf = io.BytesIO()

    # Formato A4 estándar
    with PdfPages(buf) as pdf:
        # Página 1: Portada, Resumen Ejecutivo y Cartera/Activos
        fig1, ax1 = _new_page()

        # Cabecera superior con branding oscuro
        header_rect = Rectangle((0, 0.88), 1, 0.12, facecolor="#0f172a", edgecolor="none")
        ax1.add_patch(header_rect)

        ax1.text(0.06, 0.95, "GERAR AI", fontsize=20, weight="bold", color="#38bdf8", va="center")
        ax1.text(
            0.06,
            0.91,
            "INFORME DE TESIS DE INVERSIÓN Y CARTERA",
            fontsize=10,
            weight="bold",
            color="#94a3b8",
            va="center",
        )
        date_str = data.generated_on or "Fecha no especificada"
        ax1.text(0.94, 0.93, f"Fecha: {date_str}", fontsize=9, color="#94a3b8", ha="right", va="center")

        # Título principal
        title_entity = data.company_name or data.portfolio_name or data.ticker or "Informe de Inversión"
        if data.ticker and data.company_name:
            main_title = f"{data.company_name} ({data.ticker})"
        elif data.portfolio_name:
            main_title = f"Cartera: {data.portfolio_name}"
        else:
            main_title = title_entity

        ax1.text(0.06, 0.83, main_title, fontsize=17, weight="bold", color="#0f172a", va="center")

        # Insignia de Calificación (solo si la tesis tiene rating; un informe
        # de cartera nunca inventa una calificación)
        meta_parts = [f"Versión v{data.version}"]
        if data.status:
            meta_parts.append(f"Estado: {data.status.upper()}")
        if data.provenance:
            meta_parts.append(f"Procedencia: {data.provenance}")
        meta_x = 0.06
        if data.rating:
            rating_map = {
                "buy": ("#16a34a", "COMPRA"),
                "strong_buy": ("#15803d", "COMPRA FUERTE"),
                "hold": ("#d97706", "MANTENER"),
                "watch": ("#2563eb", "SEGUIMIENTO"),
                "sell": ("#dc2626", "VENTA"),
                "insufficient_data": ("#64748b", "DATOS INSUFICIENTES"),
            }
            badge_bg, badge_lbl = rating_map.get(data.rating.lower(), ("#475569", data.rating.upper()))
            badge_rect = Rectangle((0.06, 0.77), 0.22, 0.035, facecolor=badge_bg, edgecolor="none")
            ax1.add_patch(badge_rect)
            ax1.text(0.17, 0.787, badge_lbl, fontsize=9.5, weight="bold", color="white", ha="center", va="center")
            meta_x = 0.31
        ax1.text(
            meta_x,
            0.787,
            " · ".join(meta_parts),
            fontsize=9,
            color="#64748b",
            va="center",
        )

        # Línea separadora
        ax1.plot([0.06, 0.94], [0.75, 0.75], color="#e2e8f0", lw=1.5)

        # Resumen Ejecutivo
        ax1.text(0.06, 0.72, "Resumen Ejecutivo", fontsize=13, weight="bold", color="#1e293b", va="top")
        summary_text = data.executive_summary.strip() or "Sin resumen ejecutivo disponible."
        wrapped_summary = textwrap.fill(summary_text, width=88)
        ax1.text(0.06, 0.69, wrapped_summary, fontsize=9.5, color="#334155", va="top", linespacing=1.4)

        current_y = 0.52
        if data.decision_summary:
            ax1.text(0.06, current_y, "Resumen de decisión", fontsize=12, weight="bold", color="#1e293b", va="top")
            current_y -= 0.025
            for item in data.decision_summary[:4]:
                wrapped_item = textwrap.fill(f"• {item}", width=90)
                ax1.text(0.06, current_y, wrapped_item, fontsize=9, color="#334155", va="top", linespacing=1.3)
                current_y -= (len(wrapped_item.split("\n")) * 0.017 + 0.008)
            current_y -= 0.015

        # Tabla de Cartera si existen activos
        if data.holdings:
            ax1.text(0.06, current_y, "Composición de la Cartera", fontsize=13, weight="bold", color="#1e293b", va="top")
            current_y -= 0.03
            table_data = [["Activo", "Títulos", "Precio", "Valor", "Peso"]]

            def _fmt_money(v: float | None, ccy: str, is_cost: bool = False) -> str:
                if v is None:
                    return "n/d"
                lbl = f"{num_es(v)} {ccy}".strip()
                return lbl + (" *" if is_cost else "")

            for h in data.holdings[:6]:
                price_lbl = _fmt_money(h.price, h.currency, h.price_is_cost)
                value_lbl = _fmt_money(h.value, h.value_currency)
                table_data.append([h.ticker, num_es(h.shares), price_lbl, value_lbl, h.weight])

            tbl = ax1.table(
                cellText=table_data,
                colWidths=[0.16, 0.16, 0.22, 0.24, 0.10],
                loc="center",
                bbox=[0.06, current_y - 0.18, 0.88, 0.18],
            )
            tbl.auto_set_font_size(False)
            tbl.set_fontsize(8.5)
            for (r, _c), cell in tbl.get_celld().items():
                cell.set_edgecolor("#cbd5e1")
                if r == 0:
                    cell.set_facecolor("#f1f5f9")
                    cell.set_text_props(weight="bold", color="#1e293b")
                else:
                    cell.set_facecolor("#ffffff" if r % 2 == 1 else "#f8fafc")
                    cell.set_text_props(color="#334155")
            current_y -= 0.20
            if any(h.price_is_cost for h in data.holdings[:6]):
                ax1.text(
                    0.06,
                    current_y,
                    "* Sin cotización disponible: valorado al coste de adquisición o al precio de la última operación.",
                    fontsize=7.5,
                    color="#64748b",
                    va="top",
                )
            current_y -= 0.02

        # Primera sección si hay espacio
        if data.sections and current_y > 0.14:
            sec0 = data.sections[0]
            ax1.text(0.06, current_y, sec0.title, fontsize=12, weight="bold", color="#1e293b", va="top")
            current_y -= 0.025
            wrapped_sec = textwrap.fill(sec0.body[:420], width=88)
            ax1.text(0.06, current_y, wrapped_sec, fontsize=9, color="#334155", va="top", linespacing=1.35)

        # Pie de página
        ax1.text(0.06, 0.03, "GerarAI — Informe de Análisis Financiero Confidencial", fontsize=8, color="#94a3b8", va="bottom")
        ax1.text(0.94, 0.03, "Página 1 de 2", fontsize=8, color="#94a3b8", ha="right", va="bottom")

        pdf.savefig(fig1)
        plt.close(fig1)

        # Página 2: Análisis Detallado, Riesgos y Evidencias
        fig2, ax2 = _new_page()

        # Mini cabecera
        ax2.plot([0.06, 0.94], [0.94, 0.94], color="#0f172a", lw=2)
        ax2.text(0.06, 0.96, f"GerarAI · {main_title} — Análisis Detallado", fontsize=10, weight="bold", color="#0f172a")
        ax2.text(0.94, 0.96, f"v{data.version}", fontsize=9, color="#64748b", ha="right")

        y2 = 0.90
        # Secciones siguientes (la primera ya está en la página 1)
        for sec in data.sections[1:4]:
            ax2.text(0.06, y2, sec.title, fontsize=12, weight="bold", color="#1e293b", va="top")
            y2 -= 0.025
            wrapped = textwrap.fill(sec.body, width=88)
            ax2.text(0.06, y2, wrapped, fontsize=9, color="#334155", va="top", linespacing=1.35)
            lines_c = len(wrapped.split("\n"))
            y2 -= (lines_c * 0.018 + 0.03)
            if y2 < 0.25:
                break

        # Citas y fuentes
        if data.citations and y2 > 0.16:
            ax2.text(0.06, y2, "Fuentes y Evidencias Consultadas", fontsize=11, weight="bold", color="#1e293b", va="top")
            y2 -= 0.025
            for cit in data.citations[:4]:
                ax2.text(0.08, y2, f"• {cit[:110]}", fontsize=8, color="#475569", va="top")
                y2 -= 0.02

        # Aviso legal en español (es-ES)
        disclaimer_box = Rectangle((0.06, 0.06), 0.88, 0.06, facecolor="#f8fafc", edgecolor="#e2e8f0")
        ax2.add_patch(disclaimer_box)
        disclaimer_text = (
            "Aviso legal: Este informe tiene fines exclusivamente informativos y formativos. No constituye "
            "asesoramiento financiero personalizado ni recomendación de inversión. Rentabilidades pasadas no "
            "garantizan rendimientos futuros."
        )
        ax2.text(0.08, 0.095, textwrap.fill(disclaimer_text, width=95), fontsize=7.5, color="#64748b", va="center")

        # Pie de página
        ax2.text(0.06, 0.03, "GerarAI — Informe de Análisis Financiero Confidencial", fontsize=8, color="#94a3b8", va="bottom")
        ax2.text(0.94, 0.03, "Página 2 de 2", fontsize=8, color="#94a3b8", ha="right", va="bottom")

        pdf.savefig(fig2)
        plt.close(fig2)

    return buf.getvalue()


def _summary_item_text(item: object) -> str:
    if isinstance(item, dict):
        for key in ("label", "title", "catalyst", "criterion", "summary", "text"):
            val = item.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return str(item).strip() if item is not None else ""


def _build_decision_summary(db: Session, company, thesis: ThesisVersion) -> list[str]:
    """Bloque breve de decisión canónica (valor justo, método/procedencia, margen y señales)."""
    summary: list[str] = []
    reading = resolve_fair_values(db, [company]).get(int(company.id))
    fv = reading.get("value") if isinstance(reading, dict) else None
    if isinstance(fv, (int, float)) and fv > 0:
        ccy = (
            (reading.get("currency") if isinstance(reading, dict) else None)
            or listing_currency(company.ticker, company.currency)
            or ""
        )
        fv_line = f"Valor justo canónico: {num_es(float(fv))} {ccy}".strip()
        prov_parts = [
            str(part)
            for part in (
                reading.get("label") if isinstance(reading, dict) else None,
                reading.get("method_label") if isinstance(reading, dict) else None,
                reading.get("as_of") if isinstance(reading, dict) else None,
            )
            if part
        ]
        if prov_parts:
            fv_line += f" ({' · '.join(prov_parts)})"
        summary.append(fv_line)
        warning = reading.get("plausibility_warning") if isinstance(reading, dict) else None
        if isinstance(warning, dict) and warning.get("message_es"):
            summary.append(f"Aviso de plausibilidad: {warning['message_es']}")

    if thesis.margin_of_safety is not None and margin_convention_known(thesis.valuation_basis):
        # Guarda general: un margen archivado fuera de banda (ASTS -1.546 %)
        # no se imprime como cifra; se declara no calculable con el motivo.
        mos, mos_reason = guarded_stored_margin(thesis.margin_of_safety)
        if mos is not None:
            summary.append(f"Margen de seguridad: {num_es(mos * 100.0)} %")
        else:
            summary.append(
                "Margen de seguridad: no calculable ("
                + (percent_sanity_reason_es(mos_reason) or "sin cifras comparables")
                + ")."
            )
    elif isinstance(fv, (int, float)) and fv > 0 and thesis.current_price and float(thesis.current_price) > 0:
        # Coherencia de cifra: el potencial cruza el valor justo canónico
        # de HOY con el precio guardado en la tesis. Solo se publica si
        # ambas cifras declaran la misma divisa y el precio lleva fecha;
        # sin eso es un cruce de divisas/fechas sin declarar y se omite
        # (antes se dividía sin comprobar ni una cosa ni la otra).
        basis = thesis.valuation_basis if isinstance(thesis.valuation_basis, dict) else {}
        price_ccy = str(basis.get("price_currency") or "").strip().upper()
        fv_ccy = str((reading.get("currency") if isinstance(reading, dict) else None) or "").strip().upper()
        price_as_of = str(basis.get("price_as_of") or "").strip()
        if price_ccy and fv_ccy and price_ccy == fv_ccy and price_as_of:
            upside, upside_reason = guarded_upside(fv, thesis.current_price)
            if upside is not None:
                summary.append(
                    f"Potencial frente al precio del modelo ({price_as_of}, {price_ccy}): {num_es(upside * 100.0)} %"
                )
            else:
                summary.append(
                    "Potencial frente al precio del modelo: no calculable ("
                    + (percent_sanity_reason_es(upside_reason) or "sin cifras comparables")
                    + ")."
                )

    catalysts = [_summary_item_text(c) for c in (thesis.catalysts or [])]
    catalysts = [c for c in catalysts if c][:2]
    if catalysts:
        summary.append(f"Catalizadores clave: {'; '.join(catalysts)}")

    invalidations = [_summary_item_text(c) for c in (thesis.invalidation_criteria or [])]
    invalidations = [c for c in invalidations if c][:2]
    if invalidations:
        summary.append(f"Criterios de invalidación: {'; '.join(invalidations)}")

    return summary


def export_thesis_pdf_for_ticker(db: Session, ticker: str) -> tuple[bytes, str]:
    """Genera el PDF para un ticker específico a partir de la última versión de su tesis."""
    company = resolve_company(db, ticker)
    if not company:
        raise ValueError(f"No existe la empresa con ticker {ticker}")

    thesis = db.scalar(
        select(ThesisVersion)
        .where(ThesisVersion.company_id == company.id)
        .order_by(desc(ThesisVersion.version))
        .limit(1)
    )
    shared_thesis = False
    if thesis is None or thesis.status != "published":
        thesis_service = ThesisService()
        if thesis_service.latest_published(db, ticker) is None:
            shared = thesis_service.latest_shared_published(db, ticker)
            if shared is not None:
                thesis = shared
                shared_thesis = True
    if not thesis:
        raise ValueError(f"No hay ninguna versión de tesis para {company.ticker}")

    # Con el flag de expertos, un borrador más nuevo (p. ej. el veredicto
    # del equipo) no sustituye en el PDF a la tesis publicada: se exporta
    # la publicada y la sección de expertos se añade rotulada abajo.
    if not shared_thesis and thesis.status != "published":
        from app.core.config import get_settings

        if get_settings().thesis_pdf_expert_section_enabled:
            published = db.scalar(
                select(ThesisVersion)
                .where(
                    ThesisVersion.company_id == company.id,
                    ThesisVersion.status == "published",
                )
                .order_by(desc(ThesisVersion.version))
                .limit(1)
            )
            if published is not None:
                thesis = published

    sections_stmt = (
        select(ThesisSection)
        .where(ThesisSection.thesis_version_id == thesis.id)
        .order_by(ThesisSection.order_index)
    )
    claims_stmt = select(Claim).where(Claim.thesis_version_id == thesis.id)
    if shared_thesis:
        sections_stmt = sections_stmt.execution_options(include_all_tenants=True)
        claims_stmt = claims_stmt.execution_options(include_all_tenants=True)
    else:
        claims_stmt = claims_stmt.options(selectinload(Claim.evidence))

    sections = db.scalars(sections_stmt).all()
    claims = db.scalars(claims_stmt).all()
    evidence_by_claim: dict[int, list[ClaimEvidence]] = {}
    if shared_thesis and claims:
        claim_ids = [int(c.id) for c in claims]
        ev_rows = db.scalars(
            select(ClaimEvidence)
            .where(ClaimEvidence.claim_id.in_(claim_ids))
            .execution_options(include_all_tenants=True)
        ).all()
        for ev in ev_rows:
            evidence_by_claim.setdefault(int(ev.claim_id), []).append(ev)

    reason = (
        (VALUATION_WITHHELD_REASON if valuation_uses_inferred_inputs(thesis.valuation_basis) else None)
        if shared_thesis
        else thesis_withheld_reason(db, thesis)
    )
    pdf_sections = [] if reason else [PdfSection(title=s.title, body=s.body or "") for s in sections]
    decision_summary = [] if reason else _build_decision_summary(db, company, thesis)
    # Sello Lean 4 aditivo en el resumen de decisión: solo si hay sello
    # persistido y la tesis no está retenida; sin tocar la estructura del
    # PDF (#8357). Sin sello, el PDF es idéntico al anterior.
    lean_seal = lean_seal_of(thesis) if not reason else None
    if lean_seal is not None:
        decision_summary.extend(lean_seal_lines(lean_seal))
    # Cableado total equipo 2 (tras flag apagado): el veredicto del equipo
    # de expertos se persiste como borrador de tesis aparte
    # (expert_team.thesis_store, sección section_key="expert_team"), así
    # que el PDF de la tesis publicada no lo incluía nunca y el de un
    # borrador de expertos sustituía a la tesis. Con el flag, si la
    # versión exportada no trae ya la sección, se añade la última del
    # tenant para la empresa, rotulada como borrador no publicado. Nunca
    # en tesis compartida de otro tenant ni con la valoración retenida.
    if not reason and not shared_thesis:
        from app.core.config import get_settings

        if get_settings().thesis_pdf_expert_section_enabled and not any(
            s.section_key == "expert_team" for s in sections
        ):
            expert_section = db.scalar(
                select(ThesisSection)
                .where(
                    ThesisSection.company_id == company.id,
                    ThesisSection.section_key == "expert_team",
                    ThesisSection.thesis_version_id != thesis.id,
                )
                .order_by(desc(ThesisSection.id))
                .limit(1)
            )
            if expert_section is not None and (expert_section.body or "").strip():
                pdf_sections.append(
                    PdfSection(
                        title="Equipo de expertos (borrador, no publicado)",
                        body=expert_section.body or "",
                    )
                )
    # Puerta de completitud (tras flag, apagado por defecto): este PDF
    # tampoco se presenta como informe profesional si faltan bloques
    # núcleo. Sin posición (esta vía no lee cartera: no aplica) y nunca
    # sobre una tesis retenida ni compartida de otro tenant.
    standard = professional_standard_enabled()
    discovery = discovery_sweep_enabled()
    if not reason and not shared_thesis and (
        completeness_gate_enabled() or standard or discovery
    ):
        report = evaluate_thesis_completeness(
            db, company, thesis, sections=list(sections), include_position=False,
            quality=standard, discovery=discovery,
        )
        if not report.complete:
            decision_summary = [
                ("BORRADOR INCOMPLETO: faltan bloques núcleo o de calidad del "
                 "estándar profesional (" if standard else
                 "BORRADOR INCOMPLETO: faltan bloques núcleo (")
                + "; ".join(
                    f"{b.label_es}: {b.detail_es} (buscado en {b.searched_es})"
                    for b in report.missing
                )
                + "). No se presenta como informe profesional completo.",
                *decision_summary,
            ]
    citations: list[str] = []
    tiers: set[str] = set()
    has_evidence = False
    claims_with_link = 0
    if not reason:
        for c in claims:
            evidences = (
                evidence_by_claim.get(int(c.id), [])
                if shared_thesis
                else list(c.evidence or [])
            )
            if evidences:
                has_evidence = True
                tiers.update((e.source_tier or "unknown") for e in evidences)
                first_with_url = next((e for e in evidences if e.source_url), None)
                if first_with_url is not None:
                    claims_with_link += 1
                    citations.append(f"{c.statement} — fuente: {first_with_url.source_url}")
                else:
                    citations.append(f"{c.statement} — fuente registrada sin enlace")
            else:
                citations.append(f"{c.statement} — sin fuente registrada")

    if not claims or not has_evidence:
        provenance = "SIN FUENTES REGISTRADAS"
    elif claims_with_link < len(claims):
        provenance = f"COBERTURA PARCIAL ({claims_with_link}/{len(claims)} afirmaciones con enlace)"
    elif tiers <= {"primary", "tier_primary", "official", "regulatory"}:
        provenance = "FUENTES OFICIALES"
    else:
        provenance = "MIXTA (oficiales y secundarias)"

    data = ThesisPdfData(
        ticker=company.ticker,
        company_name=company.name or "",
        version=thesis.version,
        rating="insufficient_data" if reason else thesis.rating or "watch",
        status=thesis.status or "draft",
        generated_on=local_today(thesis.updated_at).isoformat() if thesis.updated_at else "",
        executive_summary=archived_thesis_notice(thesis, reason) if reason else thesis.executive_summary or "",
        provenance=provenance,
        sections=pdf_sections,
        citations=citations,
        decision_summary=decision_summary,
    )

    from app.services.thesis_pdf_readability import (
        evaluate_pdf_readability,
        readability_enabled,
    )

    readable = readability_enabled()
    if readable and not reason and not shared_thesis:
        report = evaluate_pdf_readability(
            headings2=len(pdf_sections),
            headings3=sum((s.body or "").count("\n### ") for s in pdf_sections),
            paragraphs=[data.executive_summary]
            + [chunk for s in pdf_sections for chunk in (s.body or "").split("\n\n")],
        )
        if not report.ok:
            data.decision_summary = [
                "LEGIBILIDAD NO VERIFICADA: " + "; ".join(report.issues)
                + ". No se presenta como informe profesional completo.",
                *data.decision_summary,
            ]
    filename = f"gerarai-tesis-{sanitize_pdf_filename(company.ticker)}-v{thesis.version}.pdf"
    content = build_thesis_pdf(data, readable=readable)
    return content, filename


def export_portfolio_pdf_report(db: Session, portfolio_id: int) -> tuple[bytes, str]:
    """Genera el informe PDF de una cartera incluyendo activos, ponderaciones y tesis global."""
    portfolio = db.scalar(select(Portfolio).where(Portfolio.id == portfolio_id))
    if not portfolio:
        raise ValueError(f"No se encontró la cartera con ID {portfolio_id}")

    positions = (
        db.scalars(
            select(Position)
            .options(selectinload(Position.company))
            .where(Position.portfolio_id == portfolio_id)
        ).all()
    )

    base_ccy = (portfolio.base_currency or "EUR").upper()
    # quantity/market_price/average_cost son NOT NULL en positions (Numeric, default 0).
    # Una posicion con valoracion en suspenso (split sin precio verificado, coste
    # "Realized P/L not ready" de IBKR, etc.) NO tiene precio fiable: se muestra
    # n/d y se excluye del total, nunca se inventa un 0.
    # Sin cotización guardada el ledger valora con el precio de la última
    # operación (auditoría A3): tampoco es precio de mercado y se marca igual
    # que el coste, como «sin cotización real» en /positions.
    from app.services.portfolio_ledger_service import trade_price_fallbacks

    quote_missing = trade_price_fallbacks(db, positions)
    holdings: list[HoldingItem] = []
    rows: list[tuple] = []
    for p in positions:
        qty = float(p.quantity)
        held = bool(p.valuation_hold_reason)
        market_px = float(p.market_price)
        cost_px = float(p.average_cost)
        price_is_cost = not held and (
            (not market_px and bool(cost_px)) or p.company_id in quote_missing
        )
        px = None if held else (market_px if market_px else cost_px)
        # Subunidad (Londres en «GBp»): precio y valor nativo en la divisa
        # principal; ``.upper()`` rotulaba 2.650 peniques como 2.650 «GBP».
        major, divisor = normalize_currency(p.currency)
        native_ccy = major or ""
        if px is not None and divisor != 1:
            px = px / divisor
        # Valor en divisa base canonico (fuente unica): el ledger en otra
        # divisa no se rotula como base y la derivable GBp/eur entra; si no
        # hay valor en base, valor nativo estimado rotulado en nativa.
        canonical = position_base_value(p, base_ccy)
        base_val = float(canonical) if canonical is not None else None
        val = None if px is None else (base_val if base_val is not None else qty * px)
        rows.append((p, qty, px, price_is_cost, native_ccy, val, base_val is not None))

    # Pesos solo comparables cuando todas las valoraciones comparten divisa.
    valued_rows = [r for r in rows if r[5] is not None]
    all_base = bool(valued_rows) and all(r[6] for r in valued_rows)
    same_ccy = len({(base_ccy if r[6] else r[4]) for r in valued_rows}) <= 1
    total_val = sum(r[5] for r in valued_rows) if (all_base or same_ccy) else 0.0
    for p, qty, px, price_is_cost, native_ccy, val, is_base in rows:
        weight = "n/d" if val is None or total_val <= 0 else f"{num_es(val / total_val * 100, 1)} %"
        ticker_name = p.company.ticker if p.company else f"ACT-{p.company_id}"
        holdings.append(
            HoldingItem(
                ticker=ticker_name,
                shares=qty,
                price=px,
                value=val,
                weight=weight,
                currency=native_ccy,
                price_is_cost=price_is_cost,
                value_currency=base_ccy if is_base else native_ccy,
            )
        )

    cost_rows = sum(1 for r in rows if r[3])
    held_rows = sum(1 for r in rows if r[5] is None)
    composition_body = ""
    if rows:
        if total_val > 0:
            top = sorted(valued_rows, key=lambda r: r[5], reverse=True)[:3]
            lines = []
            for p, _qty, _px, _pc, _ccy, val, _ib in top:
                share = f"{num_es(val / total_val * 100, 1)} %"
                name = p.company.ticker if p.company else f"ACT-{p.company_id}"
                lines.append(f"{name}: {share}")
            composition_body = "Mayores posiciones por peso estimado: " + ", ".join(lines) + "."
        else:
            names = [p.company.ticker if p.company else f"ACT-{p.company_id}" for p, *_r in rows]
            if not valued_rows:
                reason = "todas las posiciones tienen la valoración en suspenso (sin precio verificado)"
            elif not same_ccy:
                # Divisas mezcladas sin valor consolidado: no se ordenan por peso.
                reason = "hay posiciones en divisas distintas sin valor consolidado en divisa base"
            else:
                reason = "ninguna posición tiene valor consolidado distinto de cero"
            composition_body = "Posiciones: " + ", ".join(names) + ". Pesos no calculables: " + reason + "."


    limitations: list[str] = []
    if cost_rows:
        limitations.append(
            f"{cost_rows} posición(es) sin cotización real: valorada(s) al coste de adquisición "
            "o al precio de su última operación"
        )
    if held_rows:
        limitations.append(f"{held_rows} posición(es) con valoración en suspenso (sin precio verificado): n/d y excluida(s) del total")
    ccys = sorted({r[4] for r in rows if r[4]})
    if len(ccys) > 1:
        limitations.append("posiciones en varias divisas (" + ", ".join(ccys) + ")")
    if rows and not all_base:
        limitations.append("sin valor de mercado consolidado en divisa base para alguna posición")
    limitations_body = (
        "Limitaciones de este informe: " + "; ".join(limitations) + "."
        if limitations
        else "Todas las posiciones tienen valor de mercado consolidado en divisa base."
    )
    # Divisa del total: la común a todas las valoraciones (base si hay valor
    # consolidado; la nativa compartida si no), nunca la base por defecto.
    total_ccy = base_ccy if all_base else (ccys[0] if len(ccys) == 1 else "")
    n_active = len(positions)
    summary = (f"Informe consolidado de la cartera {portfolio.name}. Consta de {n_active} "
               f"{'posición activa' if n_active == 1 else 'posiciones activas'}")
    if total_val > 0 and total_ccy:
        summary += f" con un valor total estimado de {num_es(total_val)} {total_ccy}"
    summary += "."

    data = ThesisPdfData(
        portfolio_name=portfolio.name,
        version=1,
        rating=None,
        status="",
        # Fecha del informe (hoy en Madrid): las cifras son las de hoy, no las del alta.
        generated_on=local_today().isoformat(),
        executive_summary=summary,
        provenance="DATOS DE LA CARTERA REGISTRADA",
        holdings=holdings,
        sections=[
            PdfSection(title="1. Composición", body=composition_body or "Cartera sin posiciones registradas."),
            PdfSection(title="2. Datos y limitaciones", body=limitations_body),
        ],
    )

    filename = f"gerarai-cartera-{sanitize_pdf_filename(portfolio.name)}.pdf"
    content = build_thesis_pdf(data)
    return content, filename
