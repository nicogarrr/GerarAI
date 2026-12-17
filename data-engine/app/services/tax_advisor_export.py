"""Exportación en CSV orientativa para asesoría fiscal (IRPF + Modelo 720).

Reutiliza únicamente los cálculos de ``TaxReportService`` y ``Modelo720Service``:
nunca inventa cifras ni casillas para ejercicios sin orden ministerial verificada.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any

from sqlalchemy.orm import Session

from app.services.tax_irpf_filing import CASILLAS_BASIS_DISPLAY, CASILLAS_YEARS
from app.services.tax_modelo720_service import Modelo720Service
from app.services.tax_report_service import TaxReportService

_SAFE_NEGATIVE_NUMBER = re.compile(r"^-\d+(?:\.\d+)?$")
_FORMULA_PREFIXES = ("=", "+", "@", "\t", "\r")
_DEFAULT_DISCLAIMER = (
    "AYUDA DE COMPUTO ORIENTATIVA: no constituye asesoramiento fiscal ni declaración "
    "presentada. Contrastar con los extractos del bróker y con tu asesor fiscal."
)


def _csv_safe(value: object) -> str:
    """Devuelve texto seguro frente a inyección de fórmulas en Excel/Calc."""
    if value is None:
        return "N/D"
    if isinstance(value, bool):
        return "SI" if value else "NO"
    if isinstance(value, (list, tuple, set)):
        items = [str(item) for item in value if item is not None and str(item) != ""]
        text = ", ".join(items) if items else "-"
    else:
        text = str(value)
    if not text:
        return ""
    if text[0] in _FORMULA_PREFIXES or (text[0] == "-" and not _SAFE_NEGATIVE_NUMBER.match(text)):
        return f"'{text}"
    return text


def _num_or_nd(value: object) -> str:
    if value is None:
        return "N/D"
    return _csv_safe(value)


def _row(writer: Any, section: str, *cols: object) -> None:
    writer.writerow([_csv_safe(section), *(_csv_safe(col) for col in cols)])


def build_advisor_csv(
    report: dict,
    thresholds_720: dict | None,
    fiscal_year: int,
) -> str:
    """Construye un CSV con BOM UTF-8 y delimitador ';' listo para asesor fiscal."""
    summary = report.get("summary") or {}
    filing = report.get("filing") or {}
    casillas = filing.get("casillas") or {}
    acciones = casillas.get("acciones_negociadas") or {}
    etf = casillas.get("etf_iic_75_3_j") or {}
    dividendos_box = casillas.get("dividendos") or {}
    intereses = filing.get("intereses") or {}
    dt = filing.get("double_taxation") or {}
    casillas_ok = bool(filing.get("available") is True and casillas.get("available") is True)
    verified_basis = (
        str(casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        if casillas_ok and fiscal_year in CASILLAS_YEARS
        else str(casillas.get("unavailable_reason") or filing.get("reason") or "Sin orden ministerial verificada")
    )

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\n")
    _row(writer, "SECCION", "CONCEPTO_O_TICKER", "DETALLE_1", "DETALLE_2", "DETALLE_3", "DETALLE_4", "DETALLE_5", "NOTAS")

    _row(writer, "CABECERA", "ejercicio", fiscal_year)
    _row(writer, "CABECERA", "divisa_base", summary.get("base_currency") or "N/D")
    _row(writer, "CABECERA", "naturaleza", _DEFAULT_DISCLAIMER)
    _row(writer, "CABECERA", "metodo_fifo", summary.get("method") or "N/D")
    _row(writer, "CABECERA", "criterio_fx_valores", summary.get("securities_fx_criterion") or "N/D")
    _row(writer, "CABECERA", "regla_wash_sale", summary.get("wash_sale_rule") or "N/D")
    _row(writer, "CABECERA", "revision_manual_requerida", bool(summary.get("manual_review")))
    _row(writer, "CABECERA", "casillas_irpf_verificadas", casillas_ok, verified_basis)

    _row(writer, "RESUMEN", "dividendos_brutos_eur", _num_or_nd(summary.get("total_dividends_base")))
    _row(writer, "RESUMEN", "retenciones_soportadas_eur", _num_or_nd(summary.get("total_withholding_base")))
    _row(writer, "RESUMEN", "ganancias_perdidas_realizadas_eur", _num_or_nd(summary.get("total_realized_gain_base")))
    _row(writer, "RESUMEN", "perdidas_bloqueadas_2m_eur", _num_or_nd(summary.get("total_blocked_loss_base")))
    _row(writer, "RESUMEN", "base_neta_estimada_eur", _num_or_nd(summary.get("net_taxable_base")))
    _row(writer, "RESUMEN", "num_dividendos", _num_or_nd(summary.get("dividend_count")))
    _row(writer, "RESUMEN", "num_ventas", _num_or_nd(summary.get("sell_count")))
    _row(writer, "RESUMEN", "fx_incompleto", bool(summary.get("incomplete_fx")))

    if casillas_ok:
        spanish_wht = dt.get("spanish_withholding_base") or {}
        received_interest = intereses.get("received") or {}
        _row(writer, "CASILLAS_MODELO_100", "0328_transmision_global", _num_or_nd(acciones.get("0328_transmision_global")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "0331_adquisicion_global", _num_or_nd(acciones.get("0331_adquisicion_global")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "0339_suma_ganancias", _num_or_nd(acciones.get("0339_suma_ganancias")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "0340_suma_perdidas", _num_or_nd(acciones.get("0340_suma_perdidas")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "2227_etf_transmision_global", _num_or_nd(etf.get("2227_transmision_global")), "IIC art. 75.3.j Reglamento IRPF")
        _row(writer, "CASILLAS_MODELO_100", "2229_etf_adquisicion_global", _num_or_nd(etf.get("2229_adquisicion_global")), "IIC art. 75.3.j Reglamento IRPF")
        _row(writer, "CASILLAS_MODELO_100", "2235_etf_suma_ganancias", _num_or_nd(etf.get("2235_suma_ganancias")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "2236_etf_suma_perdidas", _num_or_nd(etf.get("2236_suma_perdidas")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "0029_dividendos_integros", _num_or_nd(dividendos_box.get("0029_ingresos_integros")), casillas.get("basis") or CASILLAS_BASIS_DISPLAY)
        _row(writer, "CASILLAS_MODELO_100", "0027_intereses_cobrados", _num_or_nd(received_interest.get("amount_base")), "RCM cuentas/broker")
        _row(writer, "CASILLAS_MODELO_100", "0597_retenciones_espana", _num_or_nd(spanish_wht.get("amount")), spanish_wht.get("status") or "N/D")
        _row(writer, "CASILLAS_MODELO_100", "0588_doble_imposicion", _num_or_nd(dt.get("total_deduction_base")), dt.get("status") or "N/D")
    else:
        _row(writer, "CASILLAS_MODELO_100", "NO_DISPONIBLE", verified_basis)

    _row(
        writer,
        "VENTAS_FIFO_CABECERA",
        "TICKER",
        "DIVISA",
        "NUM_VENTAS",
        "TRANSMISION_DIVISA",
        "COSTE_FIFO_DIVISA",
        "GP_DIVISA",
        "GP_BASE_EUR | BLOQUEADA_EUR | FLAGS",
    )
    for bucket in report.get("realized") or []:
        flags = [
            name
            for name, active in (
                ("wash_sale_2m", bucket.get("wash_sale_window_open") and bucket.get("wash_sale_rule", "es-irpf-2m") == "es-irpf-2m"),
                ("wash_sale_1y", bucket.get("wash_sale_window_open") and bucket.get("wash_sale_rule") == "es-irpf-1y"),
                ("wash_sale_pending_classification", bucket.get("wash_sale_pending_classification")),
                ("over_sell", bucket.get("over_sell")),
                ("cost_unknown", bucket.get("cost_unknown")),
                ("cancelled_lot", bucket.get("cancelled_lot")),
                ("missing_fx", bucket.get("missing_fx")),
            )
            if active
        ]
        note = f"bloqueada_eur={_num_or_nd(bucket.get('blocked_loss_base'))}; flags={','.join(flags) or 'ninguna'}"
        _row(
            writer,
            "VENTAS_FIFO",
            bucket.get("ticker") or "N/D",
            bucket.get("currency") or "N/D",
            _num_or_nd(bucket.get("sale_count")),
            _num_or_nd(bucket.get("proceeds_native")),
            _num_or_nd(bucket.get("cost_native")),
            _num_or_nd(bucket.get("gain_native")),
            f"gp_base_eur={_num_or_nd(bucket.get('gain_base'))}; {note}",
        )

    _row(
        writer,
        "DIVIDENDOS_CABECERA",
        "TICKER",
        "DIVISA",
        "BRUTO_DIVISA",
        "BRUTO_EUR",
        "RETENCION_DIVISA",
        "RETENCION_EUR",
        "FLAGS",
    )
    for bucket in report.get("dividends") or []:
        flags = [
            name
            for name, active in (
                ("unattributed", bucket.get("unattributed")),
                ("missing_fx", bucket.get("missing_fx")),
                ("ambiguous_cash", bucket.get("ambiguous_cash")),
            )
            if active
        ]
        _row(
            writer,
            "DIVIDENDOS",
            bucket.get("ticker") or "N/D",
            bucket.get("currency") or "N/D",
            _num_or_nd(bucket.get("dividends_native")),
            _num_or_nd(bucket.get("dividends_base")),
            _num_or_nd(bucket.get("withholding_native")),
            _num_or_nd(bucket.get("withholding_base")),
            ",".join(flags) or "ninguna",
        )

    for country in dt.get("countries") or []:
        _row(
            writer,
            "DOBLE_IMPOSICION_ART_80",
            country.get("country") or "N/D",
            f"bruto_eur={_num_or_nd(country.get('gross_base'))}",
            f"retenido_eur={_num_or_nd(country.get('withheld_base'))}",
            f"tipo_convenio={_num_or_nd(country.get('treaty_rate'))}",
            f"tope_convenio_eur={_num_or_nd(country.get('treaty_cap_base'))}",
            f"deduccion_eur={_num_or_nd(country.get('deduction_base'))}",
            f"estado={country.get('status') or 'N/D'}; exceso_reclamable_eur={_num_or_nd(country.get('excess_reclaimable_base'))}",
        )

    categories = (thresholds_720 or {}).get("categories") or {}
    for cat_key in ("valores", "cuentas", "inmuebles"):
        cat = categories.get(cat_key)
        if not isinstance(cat, dict):
            continue
        reasons = cat.get("reasons") or ([cat["note"]] if cat.get("note") else [])
        _row(
            writer,
            "MODELO_720",
            cat_key,
            cat.get("status") or "desconocido",
            _num_or_nd(cat.get("total_base")),
            cat.get("exceeds"),
            " | ".join(str(r) for r in reasons) if reasons else "-",
        )

    for item in dt.get("manual_review") or []:
        _row(writer, "REVISION_MANUAL", item.get("ticker") or item.get("country") or "N/D", item.get("reason") or "-")
    for key in ("over_sell", "cost_unknown", "cancelled_lot", "missing_fx", "ambiguous_cash", "wash_sale_window_open", "unattributed_tickers"):
        values = summary.get(key) or []
        if values:
            _row(writer, "AVISO_RESUMEN", key, values)
    kind_unknown = casillas.get("kind_unknown_tickers") or []
    if kind_unknown:
        _row(writer, "AVISO_RESUMEN", "tipo_valor_sin_identificar", kind_unknown,
             "sin assetCategory en el extracto: van en acciones negociadas; si alguno era ETF, muévelo al bloque 2227/2229")
    for label, url in (
        ("manual_practico_renta_2025", "https://sede.agenciatributaria.gob.es/Sede/Ayuda/25Manual/100.html"),
        ("ayuda_cumplimentacion_f2", "https://sede.agenciatributaria.gob.es/Sede/ayuda/manuales-videos-folletos/manuales-ayuda-presentacion/irpf-2025/7-cumplimentacion-irpf/7_6-ganancias-perdidas-patrimoniales/7_6_6-cumplimentacion/7_6_6_2-apartado-f2.html"),
        ("modelo_100", "https://sede.agenciatributaria.gob.es/Sede/procedimientos/G229.shtml"),
    ):
        _row(writer, "FUENTES_AEAT", label, url)
    zero_cost = summary.get("zero_cost_buys") or []
    if zero_cost:
        _row(writer, "AVISO_RESUMEN", "zero_cost_buys", f"{len(zero_cost)} compra(s) a coste cero registradas para revisar")

    return "\ufeff" + buf.getvalue()


def build_advisor_pack(db: Session, fiscal_year: int) -> dict:
    """Construye el pack CSV para asesoría sin persistir estado (solo lectura).

    Es una descarga que el usuario pide pulsando un botón, no la carga de
    una página: si el informe aún no se generó, se calcula en memoria
    para esta descarga sin guardarlo (``compute_if_missing``). El GET del
    informe en sí nunca recalcula (BCF-10).
    """
    report = TaxReportService().get_report(db, fiscal_year, compute_if_missing=True)
    thresholds_720 = Modelo720Service().check_thresholds(db, fiscal_year)
    filing = report.get("filing") or {}
    casillas = filing.get("casillas") or {}
    casillas_verified = bool(filing.get("available") is True and casillas.get("available") is True)
    csv_content = build_advisor_csv(report, thresholds_720, fiscal_year)
    return {
        "available": True,
        "fiscal_year": fiscal_year,
        "filename": f"pack-asesor-{fiscal_year}.csv",
        "encoding": "utf-8-sig",
        "media_type": "text/csv",
        "content": csv_content,
        "casillas_verified": casillas_verified,
        "casillas_basis": casillas.get("basis") if casillas_verified else None,
        "disclaimer": _DEFAULT_DISCLAIMER,
    }
