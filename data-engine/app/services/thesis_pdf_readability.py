"""Legibilidad del PDF de tesis: especificación y puerta (tras flag).

Queja 2026-12-12: «muchísimo texto y pequeño» en el PDF de NVDA. La
maqueta heredada ponía el cuerpo a 9-10 pt con líneas de ~90-105
caracteres y párrafos-muro: denso aunque el contenido sea correcto.

Con ``THESIS_PDF_READABILITY_ENABLED`` (encendido por defecto desde 2026-12-15; apagado = PDF y memo
idénticos a los de antes) el generador usa la especificación de aquí:
cuerpo >= 11 pt, línea de 65-75 caracteres, interlineado >= 1,45,
párrafos cortos con blanco entre ellos, tablas >= 9,5 pt con relleno,
gráficos grandes y márgenes amplios, aunque salgan más páginas.

La puerta (``evaluate_pdf_readability``) mide la especificación y el
contenido: fuente mínima de cuerpo/tablas, densidad máxima de
caracteres por página, jerarquía de títulos presente y longitud de
línea. Si no cumple, el documento se rotula y no se presenta como
informe profesional; no bloquea la descarga ni oculta cifras.

La maqueta del frontend (``lib/thesis/memo-pdf.ts``) espeja estos
números en su ``READABLE_LAYOUT``; el flag viaja en los metadatos
``gerarai-pdf`` del memo (``readability``) para que haya una sola
fuente de verdad y el frontend no necesite su propio interruptor.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# --- Especificación legible (la misma que espeja el frontend) ---------------
BODY_PT = 11.5
TABLE_PT = 9.5
HEADING1_PT = 26.0
HEADING2_PT = 20.0
HEADING3_PT = 13.5
HEADING4_PT = 11.5
LEADING_RATIO = 1.55
LINE_CHARS_MIN = 65
LINE_CHARS_MAX = 75
# Columna de texto del frontend: 400 pt a 11,5 pt Helvetica (~0,457 em
# por carácter medio en castellano medido con pdfkit) = ~76 -> se usa
# 392 pt para quedar dentro de 65-75 con margen. El backend envuelve a
# 70 caracteres exactos con textwrap.
TEXT_COLUMN_PT = 392.0
AVG_CHAR_EM = 0.457
LINE_CHARS = TEXT_COLUMN_PT / (BODY_PT * AVG_CHAR_EM)
# Densidad: líneas por página útiles (A4, márgenes amplios) x caracteres.
LINES_PER_PAGE = 38
MAX_CHARS_PER_PAGE = 3200
CHARS_PER_PAGE = round(LINES_PER_PAGE * LINE_CHARS)
# Párrafo renderizado máximo: más largo se parte por frases al maquetar.
MAX_PARAGRAPH_CHARS = 560
# Backend legado (matplotlib): envoltura y tamaños equivalentes.
BACKEND_WRAP_CHARS = 70
BACKEND_BODY_PT = 11.0
BACKEND_TABLE_PT = 9.5
BACKEND_LEADING = 1.5


def readability_enabled() -> bool:
    from app.core.config import get_settings

    return bool(get_settings().thesis_pdf_readability_enabled)


@dataclass
class ReadabilityReport:
    ok: bool
    issues: list[str] = field(default_factory=list)
    metrics: dict[str, float] = field(default_factory=dict)

    def to_metadata(self) -> dict:
        return {"enabled": True, "ok": self.ok, "issues": list(self.issues)}


_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+(?=[¿¡\"«(A-ZÁÉÍÓÚÑ0-9])")


def split_paragraph(text: str, max_chars: int = MAX_PARAGRAPH_CHARS) -> list[str]:
    """Parte un párrafo-muro en párrafos cortos por frases, sin tocar palabras.

    Solo se parte si supera ``max_chars``; las frases se agrupan hasta
    acercarse al límite. Una frase sola más larga que el límite queda
    entera (no se corta una frase por la mitad: la puerta lo detecta).
    """
    clean = " ".join(text.split())
    if len(clean) <= max_chars:
        return [clean] if clean else []
    parts: list[str] = []
    current = ""
    for sentence in _SENTENCE_RE.split(clean):
        if current and len(current) + 1 + len(sentence) > max_chars:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return parts


def evaluate_pdf_readability(
    *,
    headings2: int,
    headings3: int,
    paragraphs: list[str],
    body_pt: float = BODY_PT,
    table_pt: float = TABLE_PT,
    leading_ratio: float = LEADING_RATIO,
    line_chars: float = LINE_CHARS,
    chars_per_page: float = CHARS_PER_PAGE,
) -> ReadabilityReport:
    """Puerta de legibilidad: especificación + estructura del contenido."""
    issues: list[str] = []
    if body_pt < 11:
        issues.append(f"cuerpo a {body_pt:g} pt (< 11 pt)")
    if table_pt < 9.5:
        issues.append(f"tablas a {table_pt:g} pt (< 9,5 pt)")
    if leading_ratio < 1.45:
        issues.append(f"interlineado {leading_ratio:g} (< 1,45)")
    if not (LINE_CHARS_MIN <= line_chars <= LINE_CHARS_MAX):
        issues.append(
            f"línea de {line_chars:.0f} caracteres (fuera de {LINE_CHARS_MIN}-{LINE_CHARS_MAX})"
        )
    if chars_per_page > MAX_CHARS_PER_PAGE:
        issues.append(
            f"densidad de {chars_per_page:.0f} caracteres/página (> {MAX_CHARS_PER_PAGE})"
        )
    if headings2 < 3:
        issues.append(f"jerarquía insuficiente: {headings2} secciones (mínimo 3)")
    if headings2 >= 5 and headings3 == 0:
        issues.append("sin subtítulos: secciones largas sin jerarquía interna")
    longest = 0
    for paragraph in paragraphs:
        for part in split_paragraph(paragraph):
            longest = max(longest, len(part))
    if longest > MAX_PARAGRAPH_CHARS:
        issues.append(
            f"párrafo de {longest} caracteres sin corte de frase "
            f"(máximo {MAX_PARAGRAPH_CHARS})"
        )
    return ReadabilityReport(
        ok=not issues,
        issues=issues,
        metrics={
            "body_pt": body_pt,
            "table_pt": table_pt,
            "leading_ratio": leading_ratio,
            "line_chars": round(line_chars, 1),
            "chars_per_page": chars_per_page,
            "headings2": float(headings2),
            "headings3": float(headings3),
            "longest_paragraph_chars": float(longest),
        },
    )


def evaluate_markdown_readability(markdown: str) -> ReadabilityReport:
    """Puerta sobre el memo Markdown que se va a maquetar."""
    headings2 = 0
    headings3 = 0
    paragraphs: list[str] = []
    in_fence = False
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue
        if stripped.startswith("## "):
            headings2 += 1
        elif stripped.startswith("### "):
            headings3 += 1
        elif stripped.startswith(("# ", "|", ">", "- ", "* ")):
            continue
        else:
            paragraphs.append(stripped)
    return evaluate_pdf_readability(
        headings2=headings2, headings3=headings3, paragraphs=paragraphs
    )


def readability_metadata() -> dict:
    """Lo que viaja en los metadatos ``gerarai-pdf`` con el flag encendido.

    Solo el interruptor y la especificación: la puerta sobre el contenido
    la evalúa quien maqueta (frontend sobre el memo, backend sobre sus
    secciones), porque el comentario de metadatos se inserta antes de
    componer el cuerpo.
    """
    return {
        "enabled": True,
        "body_pt": BODY_PT,
        "table_pt": TABLE_PT,
        "line_chars": round(LINE_CHARS),
        "chars_per_page": CHARS_PER_PAGE,
    }
