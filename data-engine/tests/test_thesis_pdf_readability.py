"""Puerta de legibilidad del PDF de tesis (tras flag, apagado por defecto)."""

from __future__ import annotations

from app.services.thesis_pdf_readability import (
    BODY_PT,
    CHARS_PER_PAGE,
    LINE_CHARS,
    MAX_CHARS_PER_PAGE,
    TABLE_PT,
    evaluate_markdown_readability,
    evaluate_pdf_readability,
    readability_metadata,
    split_paragraph,
)
from app.services.thesis_pdf_service import PdfSection, ThesisPdfData, build_thesis_pdf

LONG_SENTENCE = (
    "La empresa vende aceleradores de computación y el mercado valora su "
    "crecimiento, pero la concentración de clientes condiciona el margen. "
)


def _memo(paragraphs: int = 6, sections: int = 6) -> str:
    lines = ["# Memo de tesis — NVDA (NVIDIA)", ""]
    for i in range(sections):
        lines += [f"## Sección {i}", "", f"### Detalle {i}", ""]
        lines += [LONG_SENTENCE * 4, ""] * max(1, paragraphs // sections)
    return "\n".join(lines)


def test_spec_meets_readability_floor() -> None:
    assert BODY_PT >= 11
    assert TABLE_PT >= 9.5
    assert 65 <= LINE_CHARS <= 75
    assert CHARS_PER_PAGE <= MAX_CHARS_PER_PAGE
    meta = readability_metadata()
    assert meta["enabled"] is True
    assert meta["body_pt"] >= 11


def test_gate_passes_well_structured_memo() -> None:
    report = evaluate_markdown_readability(_memo())
    assert report.ok, report.issues
    assert report.metrics["headings2"] == 6


def test_gate_rejects_legacy_density_and_small_type() -> None:
    # La maqueta heredada: cuerpo 10 pt, ~105 caracteres/línea, muro denso.
    report = evaluate_pdf_readability(
        headings2=6, headings3=6, paragraphs=["Texto."],
        body_pt=10, table_pt=9.5, leading_ratio=1.3,
        line_chars=105, chars_per_page=5200,
    )
    assert not report.ok
    joined = " ".join(report.issues)
    assert "cuerpo" in joined
    assert "línea" in joined
    assert "densidad" in joined
    assert "interlineado" in joined


def test_gate_rejects_missing_hierarchy() -> None:
    report = evaluate_markdown_readability("# T\n\n" + LONG_SENTENCE * 3)
    assert not report.ok
    assert any("jerarquía" in issue for issue in report.issues)


def test_gate_rejects_unsplittable_wall() -> None:
    wall = "palabra " * 200  # sin corte de frase: no se puede respirar
    report = evaluate_pdf_readability(
        headings2=4, headings3=2, paragraphs=[wall]
    )
    assert not report.ok
    assert any("párrafo" in issue for issue in report.issues)


def test_split_paragraph_keeps_every_word() -> None:
    text = LONG_SENTENCE * 12
    parts = split_paragraph(text)
    assert len(parts) > 1
    assert all(len(part) <= 700 for part in parts)
    assert " ".join(parts).split() == text.split()
    assert split_paragraph("Corto.") == ["Corto."]
    assert split_paragraph("") == []


def _data(sections: int = 8) -> ThesisPdfData:
    return ThesisPdfData(
        ticker="NVDA",
        company_name="NVIDIA",
        version=2,
        rating="hold",
        status="published",
        generated_on="2026-12-12",
        executive_summary=LONG_SENTENCE * 6,
        provenance="MIXTA",
        sections=[
            PdfSection(title=f"Sección {i}", body=(LONG_SENTENCE * 10 + "\n\n") * 3)
            for i in range(sections)
        ],
        citations=[f"Fuente {i} — https://example.com/{i}" for i in range(6)],
        decision_summary=["Esperado frente a precio con margen declarado."],
    )


def test_readable_pdf_paginates_instead_of_truncating() -> None:
    legacy = build_thesis_pdf(_data())
    readable = build_thesis_pdf(_data(), readable=True)
    assert legacy.startswith(b"%PDF-")
    assert readable.startswith(b"%PDF-")
    # La heredada son 2 páginas fijas; la legible fluye a más páginas
    # (mismo contenido, sin recorte silencioso de secciones).
    assert legacy.count(b"/Type /Page") <= 3
    assert readable.count(b"/Type /Page") > legacy.count(b"/Type /Page")
