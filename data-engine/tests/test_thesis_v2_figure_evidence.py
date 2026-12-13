"""Caja negra del redactor de tesis: proveedor simulado, sin conexiones ni gasto."""

from __future__ import annotations

import asyncio
from dataclasses import replace

import pytest

from app.services.expert_team import thesis_v2 as T
from tests.test_thesis_v2 import _ctx
from tests.test_thesis_v2_guardia_cifras import PASSAGE, _reply


def _write(monkeypatch, claim, *sources):
    monkeypatch.setattr(T, "MAX_ATTEMPTS", 1)
    ctx = replace(
        _ctx(),
        passages=[{**PASSAGE, "text": text, "document": f"Informe {i}"} for i, text in enumerate(sources)],
    )
    return asyncio.run(T.write_thesis(reasoner=_reply(claim), ctx=ctx))


@pytest.mark.parametrize(
    ("evidence", "claim"),
    [
        ("Revenue was 87 million euros.", "El margen fue del 87 %."),
        ("The margin rose by 87%.", "El margen fue del −87 %."),
        ("The change was -87%.", "La variación fue del 87 %."),
        ("The margin fell to 8.7%.", "El margen fue del 87 %."),
        ("El margen fue 8,7 %.", "The margin was 87%."),
        ("The margin was not 87%.", "El margen fue del 87 %."),
        ("Revenue was $87 million.", "La facturación asciende a 87 M€."),
        ("Revenue was 87 million.", "La facturación asciende a 87 M€."),
        ("Revenue was 87 thousand euros.", "La facturación asciende a 87 M€."),
        ("Revenue was 87 million euros.", "La facturación asciende a 87 €."),
        ("The cost was €87.", "The cost was $87."),
        ("El margen era de 87 puntos básicos.", "El margen fue del 87 %."),
        ("The margin increased 87 bps.", "El margen creció 87 pp."),
        ("The margin grew 87%.", "El margen creció 87 pp."),
        ("The margin grew 87 percentage points.", "El margen creció 87 %."),
        ("The share price was 87.", "El múltiplo es de 87x."),
        ("The ratio was 87x.", "El margen fue del 87 %."),
        ("Revenue was 1,234.5 million.", "La facturación asciende a 12.345 M."),
        ("FY2024: margin of 87%.", "El margen de 2025 fue del 87 %."),
        ("On 2025-03-16, the margin was 87%.", "El 2025-03-17 el margen fue del 87 %."),
        ("FY2025: margin of 87%.", "El 2025-03-16 el margen fue del 87 %."),
        ("On 2025-03-16, the margin was 87%.", "El margen de 2025 fue del 87 %."),
        ("Margin of 87%.", "El margen de 2025 fue del 87 %."),
        ("Q2 2025: margin of 87%.", "En el 1T 2025 el margen fue del 87 %."),
        ("FY2024 vs FY2025: 83% vs 87%.", "El margen de 2024 fue del 87 %."),
        ("Revenue was $87bn.", "Los ingresos fueron de 87 $."),
        ("The price was $87.", "Revenue was $87 million."),
        ("El margen no fue del 87 %.", "The margin was 87%."),
        ("La pérdida fue de (€87).", "El beneficio fue de 87 €."),
        ("Revenue was 870 euros.", "La cifra fue de 870."),
        ("Revenue was EUR 87 000.", "El precio fue de 87 €."),
        ("Revenue was 1,234 million.", "La facturación asciende a 1234 M."),
        ("Margin of 8.7%.", "El margen fue del 870 bps."),
    ],
)
def test_no_atribuye_cifras_sin_soporte(monkeypatch, evidence, claim):
    result = _write(monkeypatch, claim, evidence)
    assert result.status == "stripped"
    assert result.guard["quitadas"] == len(result.sections) > 0
    assert result.guard["a_documento"] == 0
    assert not result.figure_markers


@pytest.mark.parametrize(
    ("evidence", "claim", "literal"),
    [
        ("Gross margin was 8.7%.", "El margen bruto fue del 8,7 %.", "8,7 %"),
        ("Gross margin was -87%.", "El margen bruto fue del −87 %.", "−87 %"),
        ("Revenue was $87 million.", "La facturación llegó a 87 M$.", "87 M$"),
        ("Revenue was EUR 87 million.", "La facturación llegó a 87 M€.", "87 M€"),
        ("Ingresos de 87 millones de euros.", "La facturación llegó a 87 M€.", "87 M€"),
        ("Revenue was 1,234.5 million.", "La facturación llegó a 1.234,5 M.", "1.234,5 M"),
        ("La comisión fue de 87 €.", "The fee was €87.", "€87"),
        ("The margin rose by 87 percentage points.", "El margen creció 87 pp.", "87 pp"),
        ("FY2025: margin of 87%.", "El margen de 2025 fue del 87 %.", "87 %"),
        ("Q1 2025: margin of 87%.", "En el 1T 2025 el margen fue del 87 %.", "87 %"),
        ("The margin rose by 35 basis points.", "El margen creció 35 bps.", "35 bps"),
        ("El margen fue del 8,7 por ciento.", "The margin was 8.7%.", "8.7%"),
        ("El beneficio alcanzó 87 mil euros.", "The profit was EUR 87 thousand.", "EUR 87 thousand"),
    ],
)
def test_recupera_solo_la_fuente_compatible(monkeypatch, evidence, claim, literal):
    result = _write(monkeypatch, claim, "87 basis points.", evidence)
    assert result.status == "ok"
    assert result.guard["quitadas"] == 0
    assert list(result.figure_markers.values()) == [literal]
    [detail] = result.guard["detalle_documento"]
    assert detail["documento"] == "Informe 1"
    assert detail["url"] == PASSAGE["url"] and detail["fecha"] == PASSAGE["date"]
    rendered = T.render(result.sections, result.figure_markers)
    assert all(text == claim for text in rendered.values())


def test_conserva_dos_documentos_para_la_misma_cifra_en_anos_distintos(monkeypatch):
    claim = "El margen de 2024 fue del 87 %. El margen de 2025 fue del 87 %."
    result = _write(monkeypatch, claim, "FY2025: margin of 87%.", "FY2024: margin of 87%.")
    assert result.status == "ok"
    details = result.guard["detalle_documento"]
    assert [row["documento"] for row in details] == ["Informe 1", "Informe 0"]
    markers = T.thesis_markers(_ctx())
    rendered = T.render(result.sections, {**markers, **result.figure_markers})
    assert all(text == claim for text in rendered.values())
    for text in result.sections.values():
        assert text.index("{{fuente.1}}") < text.index("{{fuente.2}}")


@pytest.mark.parametrize("unsupported", ["87 M€", "87 pp", "87 bps", "€87", "EUR 87 million", "−87 %", "870"])
def test_fallback_no_deja_unidades_huerfanas_y_conserva_datos_validos(monkeypatch, unsupported):
    head = "El 2025-03-16, según el 10-K, el margen fue del 90 %"
    claim = f"{head}, con un ajuste de {unsupported}. Cotiza a {{{{punto.precio}}}}."
    result = _write(monkeypatch, claim, "On 2025-03-16, the margin was 90%.")
    assert result.status == "stripped"
    assert result.guard["quitadas"] == len(result.sections) > 0
    assert result.guard["a_documento"] == 1
    ctx = _ctx()
    doc = {"sections": result.sections, "figure_markers": result.figure_markers, "guard": result.guard}
    shown = T.present(ctx, doc, T.thesis_markers(ctx))
    assert any(line.startswith("Guardia de cifras:") for line in shown["warnings"])
    expected = f"{head}, con un ajuste de [cifra no verificada]. Cotiza a 60,00 €."
    assert all(s["text"] == expected for s in shown["sections"])
