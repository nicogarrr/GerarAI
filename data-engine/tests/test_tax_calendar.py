"""Calendario fiscal: plazos oficiales citados, sin fechas inventadas."""

from datetime import date

from app.services.tax_assistant_service import build_assistant
from app.services.tax_calendar_service import build_tax_calendar


def _by_id(cal):
    return {m["id"]: m for m in cal["milestones"]}


def test_diciembre_avisa_cierre_y_cuenta_atras():
    cal = build_tax_calendar(2026, date(2026, 12, 12))
    cierre = _by_id(cal)["cierre_ejercicio"]
    assert cierre["status"] == "en_curso"
    assert cierre["sell_by"] == "2026-12-31"
    assert cierre["days_to_end"] == 19
    assert "cierre_ejercicio" in cal["alerts"]
    # El 720 abre en 20 días: también avisa antes de que empiece.
    assert _by_id(cal)["modelo_720"]["status"] == "proximo"
    assert "modelo_720" in cal["alerts"]


def test_campana_2025_fechas_oficiales_aeat():
    cal = build_tax_calendar(2025, date(2026, 5, 1))
    campana = _by_id(cal)["campana_renta"]
    assert campana["official"] is True
    assert campana["starts_on"] == "2026-04-08"
    assert campana["ends_on"] == "2026-06-30"
    assert campana["domiciliacion_hasta"] == "2026-06-25"
    assert campana["segundo_plazo"] == "2026-11-05"
    assert campana["status"] == "en_curso"
    assert "agenciatributaria.gob.es" in campana["source"]


def test_campana_sin_publicar_no_inventa_fechas():
    cal = build_tax_calendar(2026, date(2026, 12, 12))
    campana = _by_id(cal)["campana_renta"]
    assert campana["official"] is False
    assert campana["starts_on"] is None and campana["ends_on"] is None
    assert campana["status"] == "sin_fecha_oficial"
    assert "campana_renta" not in cal["alerts"]


def test_720_ventana_enero_marzo_y_pasado_no_avisa():
    cal = build_tax_calendar(2025, date(2026, 2, 15))
    m720 = _by_id(cal)["modelo_720"]
    assert (m720["starts_on"], m720["ends_on"]) == ("2026-01-01", "2026-03-31")
    assert m720["status"] == "en_curso"
    cal2 = build_tax_calendar(2025, date(2026, 9, 1))
    assert _by_id(cal2)["modelo_720"]["status"] == "pasado"
    assert "modelo_720" not in cal2["alerts"]


def test_checklist_codigos_y_estado_por_hito():
    cal = build_tax_calendar(2026, date(2026, 12, 12))
    codes = [c["code"] for c in cal["checklist"]]
    assert codes == [
        "revisar_cosecha",
        "no_recomprar_2_meses",
        "arrastres_que_caducan",
        "guardar_extracto_cierre",
        "revisar_modelo_720",
        "contrastar_borrador_aeat",
        "domiciliacion_a_ingresar",
    ]
    assert cal["checklist"][0]["status"] == "en_curso"
    assert "no asesoramiento" in cal["disclaimer"]


def test_asistente_incluye_calendario_con_fecha_inyectada():
    out = build_assistant(2026, {"summary": {}}, None, today=date(2026, 12, 12))
    assert out["calendar"]["as_of"] == "2026-12-12"
    assert out["calendar"]["alerts"] == ["cierre_ejercicio", "modelo_720"]
