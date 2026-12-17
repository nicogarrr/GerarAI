"""Escaneo proactivo de cosecha fiscal de fin de año (solo lectura).

Problema: la fiscalidad de GerarAI es retrospectiva o puntual. El informe
fiscal (``tax_report_service``) compensa pérdidas dentro de un ejercicio ya
cerrado y el simulador del chat (``sale_simulation``) valora UNA venta
hipotética. Lo que no existe es el escaneo de noviembre-diciembre: «estas
posiciones tienen minusvalía latente; venderlas compensaría Y € de ganancias
realizadas este año y te ahorraría entre X € y Z €; no recompres hasta tal
fecha».

Es determinista, no usa LLM y no ejecuta nada ni recomienda vender: devuelve
candidatos ORDENADOS por minusvalía computable, con el ahorro como BANDA
(nunca una cifra exacta: el tipo marginal depende del resto de la base del
ahorro, que GerarAI no conoce) y el aviso de borrador.

Reutiliza, sin tocarlos:

- ``sale_simulation.simulate_fifo_sale``: lotes FIFO de vender TODA la
  posición hoy, coste en EUR con criterio DGT V0152-26 y regla de los dos
  meses (art. 33.5.f LIRPF). La ventana de recompra se calcula con los lotes
  que quedan TRAS la venta FIFO, no con la posición actual: al venderlo todo
  no queda nada en cartera y una compra previa no bloquea la pérdida (el
  riesgo es recomprar DESPUÉS; de ahí la fecha límite).
- ``tax_report_service.TaxReportService.compute_report``: ganancias
  realizadas computables del ejercicio y, vía ``filing``,
  ``build_loss_compensation`` (pérdidas pendientes de los 4 ejercicios
  anteriores, art. 49.1.b LIRPF).
- ``tax_irpf_filing.savings_bands``: escala del ahorro vigente del
  ejercicio para la banda del ahorro (tipo mínimo y máximo).

Base legal (ver ``docs/cosecha-fiscal.md``): arts. 33.5.f, 37.2 y 49.1 LIRPF;
escala del ahorro, Orden HAC/277/2026 (Renta 2025).

Honestidad:

- Sin cotización, sin lotes FIFO que concilien con la posición, sin tipo de
  cambio reciente (máx. 7 días, mismo criterio que el informe fiscal) o con
  valoración en suspenso, el candidato va a ``sin_datos`` con su motivo:
  nunca se inventa un precio ni un coste.
- Divisa base distinta de EUR: hay candidatos con minusvalía en EUR, pero
  SIN escenario fiscal (mismo criterio que
  ``dividend_projection_service``).
- El ahorro es una banda entre el tipo mínimo y el máximo de la escala del
  ejercicio, y solo compensa ganancias realizadas: la pérdida también podría
  compensar hasta el 25 % de los rendimientos del capital mobiliario
  (art. 49.1 LIRPF), no incluido aquí y avisado en la nota.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.local_date import local_today
from app.models.entities import Company, Position
from app.services.portfolio_fx_service import PortfolioFXService
from app.services.sale_hypothetical import latest_quote
from app.services.sale_simulation import repurchase_deadline, simulate_fifo_sale
from app.services.tax_harvest_optimizer import optimize_harvest
from app.services.tax_irpf_filing import savings_bands
from app.services.tax_report_service import (
    MAX_FX_AGE_DAYS,
    TAX_CURRENCY,
    TaxReportService,
    _rate_not_older_than,
)
from app.services.tax_repurchase import LISTED_REPURCHASE_RULE, declared_repurchase_rule
from app.valuation.currency import listing_currency, normalize_currency

#: Meses en los que el escaneo se ofrece sin pedirlo (fin de año fiscal).
HARVEST_SEASON_MONTHS = (11, 12)

#: Días sin cotización a partir de los cuales el precio se marca obsoleto.
PRICE_STALE_DAYS = 7

DISCLAIMER = (
    "Borrador, no asesoramiento fiscal: informe de candidatos ordenados por "
    "minusvalía latente, sin ejecutar nada ni recomendar vender. Revisa las "
    "cifras con un asesor antes de operar: la minusvalía es latente hasta la "
    "venta, el ahorro es una banda estimada y la pérdida no se computa si "
    "recompras valores homogéneos en los dos meses anteriores o posteriores "
    "a la venta (art. 33.5.f LIRPF)."
)

METHOD_NOTE = (
    "Venta hipotética de TODA la posición al precio de la última cotización "
    "guardada (o al precio guardado de la posición si no hay cotización); "
    "coste FIFO por lotes con el criterio DGT V0152-26 (ganancia en la "
    "divisa del valor al cambio de la fecha de venta); ganancia realizada "
    "compensable = plusvalías netas computables del ejercicio menos las "
    "pérdidas pendientes de ejercicios anteriores ya aplicadas; ahorro = "
    "banda entre el tipo mínimo y el máximo de la escala del ahorro del "
    "ejercicio sobre lo compensado."
)

SOURCES = {
    "lirpf_art_33_5_f": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a33-5-f",
    "lirpf_art_37_2": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a37-2",
    "lirpf_art_49_1": "https://www.boe.es/buscar/act.php?id=BOE-A-2006-20764#a49-1",
    "orden_hac_277_2026": "https://www.boe.es/buscar/doc.php?id=BOE-A-2026-5483",
}

_SIN_DATOS_REASONS = {
    "sin_precio": "Sin cotización ni precio guardado para valorar la posición.",
    "sin_lotes": "Las compras y ventas guardadas no explican la posición actual: sin lotes FIFO fiables.",
    "sin_tipo_venta": "Sin tipo de cambio reciente para convertir el importe de la venta a euros.",
    "sin_tipo_coste": "Sin tipo de cambio reciente para algún lote: el coste en euros no se conoce.",
    "valoracion_en_suspenso": "Valoración en suspenso: el precio guardado no es una cotización.",
    "precio_sin_divisa": "El precio guardado no tiene una divisa convertible a euros.",
    "sin_tenant": "La posición no tiene tenant asignado: no se puede reconstruir su libro de operaciones.",
}


def _money(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value.quantize(Decimal("0.01")))


def _year_end(fiscal_year: int, today: date) -> dict[str, Any]:
    """Cuenta atrás al cierre: la venta debe materializarse en el ejercicio.

    Art. 14.1.c LIRPF (imputación al período de la alteración patrimonial):
    vender el 2 de enero ya es otro ejercicio y no compensa las ganancias
    de este. Sin prometer ahorro: solo la fecha y los días que quedan.
    """
    sell_by = date(fiscal_year, 12, 31)
    return {
        "sell_by": sell_by.isoformat(),
        "days_left": max(0, (sell_by - today).days),
        "note": (
            "La pérdida solo compensa ganancias de este ejercicio si la "
            f"venta se materializa antes del {sell_by.isoformat()} "
            "(art. 14.1.c LIRPF); y no recompres valores homogéneos en "
            "los dos meses anteriores ni posteriores a la venta "
            "(art. 33.5.f LIRPF)."
        ),
    }


class TaxHarvestService:
    """Escaneo de candidatos a cosecha fiscal. Solo lectura."""

    def __init__(self, fx: PortfolioFXService | None = None) -> None:
        self.fx = fx or PortfolioFXService()

    def scan(
        self, db: Session, *, fiscal_year: int, force: bool = False, today: date | None = None
    ) -> dict[str, Any]:
        """Candidatos a cosecha fiscal del ejercicio en curso.

        ``fiscal_year`` debe ser el ejercicio en curso: el escaneo valora
        las posiciones de HOY contra las ganancias realizadas DE ESTE AÑO.
        Fuera de noviembre-diciembre solo calcula con ``force=True`` (bajo
        demanda). Nunca escribe en la base.
        """
        today = today or local_today()
        if fiscal_year != today.year:
            raise ValueError(
                "La cosecha fiscal solo se calcula para el ejercicio en curso "
                f"({today.year}): las posiciones de hoy no compensan ganancias "
                f"de {fiscal_year}."
            )
        in_season = today.month in HARVEST_SEASON_MONTHS
        if not in_season and not force:
            return {
                "available": False,
                "label": "BORRADOR",
                "reason": "fuera_de_temporada",
                "fiscal_year": fiscal_year,
                "as_of": today.isoformat(),
                "in_season": False,
                "forced": False,
                "season_months": list(HARVEST_SEASON_MONTHS),
                "next_season": date(fiscal_year, HARVEST_SEASON_MONTHS[0], 1).isoformat(),
                "year_end": _year_end(fiscal_year, today),
                "disclaimer": DISCLAIMER,
                "method": METHOD_NOTE,
                "sources": SOURCES,
            }

        base_currency = self.fx.base_currency(db)
        fiscal_ok = base_currency.upper() == TAX_CURRENCY
        report = TaxReportService().compute_report(db, fiscal_year, include_filing=True)
        summary = report["summary"]
        filing = report.get("filing") or {}
        loss_comp = filing.get("loss_compensation") or {}

        realized_net = (
            None
            if summary.get("total_realized_gain_base") is None
            else Decimal(str(summary["total_realized_gain_base"]))
        )
        prior_applied = (
            None
            if loss_comp.get("applied_to_gains_total_base") is None
            else Decimal(str(loss_comp["applied_to_gains_total_base"]))
        )
        pending_remaining = (
            None
            if loss_comp.get("remaining_to_carry_base") is None
            else Decimal(str(loss_comp["remaining_to_carry_base"]))
        )
        if realized_net is None or prior_applied is None:
            compensable: Decimal | None = None
            realized_reason = (
                "Sin datos: alguna venta del ejercicio carece de tipo de cambio "
                "o de coste fiable, así que la ganancia realizada neta no se conoce."
            )
        elif realized_net < 0:
            compensable = Decimal("0")
            realized_reason = (
                "El ejercicio ya es neto en pérdidas: la cosecha no compensa "
                "ganancias este año, la pérdida se sumaría al arrastre de los "
                "4 ejercicios siguientes (art. 49.1.b LIRPF)."
            )
        elif realized_net == 0:
            compensable = Decimal("0")
            realized_reason = (
                "Sin ganancias realizadas este año: la cosecha no compensa "
                "nada este año, la pérdida se sumaría al arrastre de los "
                "4 ejercicios siguientes (art. 49.1.b LIRPF)."
            )
        else:
            compensable = max(Decimal("0"), realized_net - prior_applied)
            realized_reason = None

        positions = list(
            db.execute(
                select(Position, Company)
                .outerjoin(Company, Position.company_id == Company.id)
                .where(Position.quantity > 0)
                .order_by(Company.ticker)
            ).all()
        )
        currencies = {
            (position.currency or company.currency or TAX_CURRENCY)
            for position, company in positions
            if company is not None
        }
        currencies |= {
            (company.currency or TAX_CURRENCY)
            for _position, company in positions
            if company is not None
        }
        fx_table = self.fx.fx_table(
            db, currencies=currencies, base_currency=TAX_CURRENCY, as_of_max=today
        )

        def resolve_rate(currency: str | None, as_of: date) -> Decimal | None:
            return _rate_not_older_than(
                fx_table,
                quote_currency=currency or TAX_CURRENCY,
                base_currency=TAX_CURRENCY,
                as_of=as_of,
                max_age_days=MAX_FX_AGE_DAYS,
            )

        candidates: list[dict[str, Any]] = []
        sin_perdida: list[dict[str, Any]] = []
        sin_datos: list[dict[str, Any]] = []
        positions_without_company = 0
        repurchase_cases_excluded: list[dict[str, Any]] = []
        for position, company in positions:
            if company is None:
                positions_without_company += 1
                continue
            held = Decimal(str(position.quantity))
            ticker = company.ticker
            rule = declared_repurchase_rule(company.exchange)
            # El informe de cosecha todavía anuncia solo 33.5.f. No se dan
            # recomendaciones para 33.5.g o plaza pendiente con esa ventana.
            if rule != LISTED_REPURCHASE_RULE:
                repurchase_cases_excluded.append({
                    "ticker": ticker, "wash_sale_rule": rule,
                    "reason": "wash_sale_pending_classification" if rule is None else "wash_sale_rule_not_supported_by_harvest",
                })
                continue
            if position.tenant_id is None:
                sin_datos.append({"ticker": ticker, "reason": "sin_tenant"})
                continue
            quote, quote_reason = self._price(db, position, company)
            if quote is None:
                sin_datos.append({"ticker": ticker, "reason": quote_reason or "sin_precio"})
                continue
            price = quote.price
            sale_currency = quote.currency
            price_date = quote.price_date
            price_source = quote.source
            sale_rate = resolve_rate(sale_currency, today)
            if sale_rate is None:
                sin_datos.append({"ticker": ticker, "reason": "sin_tipo_venta"})
                continue
            fifo = simulate_fifo_sale(
                db,
                tenant_id=position.tenant_id,
                company_id=company.id,
                quantity=held,
                held_quantity=held,
                sale_date=today,
            )
            if fifo is None:
                sin_datos.append({"ticker": ticker, "reason": "sin_lotes"})
                continue
            cost_eur = fifo.cost_eur_dgt(sale_currency, sale_rate)
            if cost_eur is None:
                sin_datos.append({"ticker": ticker, "reason": "sin_tipo_coste"})
                continue
            proceeds_eur = held * price * sale_rate
            latent = proceeds_eur - cost_eur
            if latent >= 0:
                sin_perdida.append({"ticker": ticker, "latent_gain_eur": _money(latent)})
                continue
            loss = -latent
            # Pérdida bloqueada por la regla de los dos meses: solo la parte
            # proporcional a las acciones que SIGUEN en cartera tras la venta
            # FIFO (``fifo.blocking_qty`` ya se calcula así). Al vender toda
            # la posición no queda nada y el bloqueo es 0: la compra previa
            # no invalida la pérdida; lo que la invalidaría es recomprar
            # antes de la fecha límite.
            blocked_loss = (
                loss * fifo.blocking_qty / fifo.quantity if fifo.quantity else Decimal("0")
            )
            computable = loss - blocked_loss
            candidates.append(
                {
                    "ticker": ticker,
                    "quantity": float(held),
                    "currency": sale_currency,
                    "price_native": float(price),
                    "price_date": price_date.isoformat(),
                    "price_source": price_source,
                    "price_stale": (today - price_date).days > PRICE_STALE_DAYS,
                    "proceeds_eur": _money(proceeds_eur),
                    "cost_eur": _money(cost_eur),
                    "latent_loss_eur": _money(loss),
                    "blocked_loss_eur": _money(blocked_loss),
                    "computable_loss_eur": _money(computable),
                    "blocked_quantity": float(fifo.blocking_qty),
                    "blocking_dates": [d.isoformat() for d in fifo.blocking_dates],
                    "repurchase_deadline": repurchase_deadline(today).isoformat(),
                    "fully_blocked": computable <= 0,
                    "note": (
                        "Pérdida no computable hoy: las acciones que seguirían "
                        "en cartera tras la venta se compraron en los dos meses "
                        "anteriores."
                        if computable <= 0
                        else (
                            "No recompres valores homogéneos hasta "
                            f"{repurchase_deadline(today).isoformat()}: una "
                            "recompra dentro de los dos meses posteriores a la "
                            "venta bloquearía la pérdida (art. 33.5.f LIRPF)."
                        )
                    ),
                }
            )

        candidates.sort(key=lambda c: c["computable_loss_eur"], reverse=True)
        total_computable = sum(
            (Decimal(str(c["computable_loss_eur"])) for c in candidates), Decimal("0")
        )
        offset, saving_band = self._offset_and_saving(
            compensable, total_computable, fiscal_year, fiscal_ok
        )

        fiscal_reason: str | None = None
        if not fiscal_ok:
            fiscal_reason = (
                "Escenario fiscal no disponible: la divisa base no es EUR. "
                "Las minusvalías latentes se muestran en euros, pero la "
                "ganancia compensable y el ahorro no se calculan."
            )
        elif realized_reason is not None and compensable is None:
            fiscal_reason = realized_reason

        return {
            "available": True,
            "label": "BORRADOR",
            "fiscal_year": fiscal_year,
            "as_of": today.isoformat(),
            "in_season": in_season,
            "forced": force,
            "year_end": _year_end(fiscal_year, today),
            "base_currency": base_currency,
            "fiscal_available": fiscal_ok and compensable is not None,
            "fiscal_unavailable_reason": fiscal_reason,
            "disclaimer": DISCLAIMER,
            "method": METHOD_NOTE,
            "sources": SOURCES,
            "realized": {
                "net_gyp_base": _money(realized_net),
                "prior_losses_applied_base": _money(prior_applied),
                "compensable_gains_base": _money(compensable),
                "pending_losses_remaining_base": _money(pending_remaining),
                "expiring_carryforward_base": (
                    None
                    if loss_comp.get("expiring_this_year_base") is None
                    else float(loss_comp["expiring_this_year_base"])
                ),
                "loss_compensation_estimativo": bool(loss_comp.get("estimativo")),
                "loss_compensation_excluded_years": loss_comp.get("excluded_years") or [],
                "wash_sale_window_open": summary.get("wash_sale_window_open") or [],
                "note": realized_reason,
            },
            "candidates": candidates,
            # P9 fiscal avanzada: subconjunto que cubre la ganancia
            # compensable sin sobre-cosechar (exceso = arrastre declarado).
            "optimizer": optimize_harvest(
                candidates,
                compensable if fiscal_ok else None,
                expiring_carryforward_eur=(
                    None
                    if loss_comp.get("expiring_this_year_base") is None
                    else Decimal(str(loss_comp["expiring_this_year_base"]))
                ),
            ),
            "total_computable_loss_eur": _money(total_computable),
            "offset_gains_eur": _money(offset),
            "saving_band_eur": saving_band,
            "sin_perdida_latente": sin_perdida,
            "repurchase_cases_excluded": repurchase_cases_excluded,
            "sin_datos": [
                {"ticker": item["ticker"], "reason": _SIN_DATOS_REASONS[item["reason"]]}
                for item in sin_datos
            ],
            "coverage": {
                "positions": len(positions),
                "candidates": len(candidates),
                "sin_perdida_latente": len(sin_perdida),
                "sin_datos": len(sin_datos),
                "positions_without_company": positions_without_company,
                "repurchase_cases_excluded": len(repurchase_cases_excluded),
            },
        }

    @dataclass
    class _Quote:
        price: Decimal
        currency: str
        price_date: date
        source: str

    @staticmethod
    def _price(
        db: Session, position: Position, company: Company
    ) -> tuple[_Quote | None, str | None]:
        """Precio de venta hipotético: cotización, o precio guardado.

        Devuelve (cotización, None) o (None, clave de motivo en
        ``_SIN_DATOS_REASONS``). La cotización manda: es el precio del
        listado en su divisa principal. El precio guardado solo vale si su
        divisa se puede pasar a unidades principales y si la valoración no
        está en suspenso (entonces no es una cotización).
        """
        quote = latest_quote(db, company)
        if quote is not None:
            price, price_date, _ref = quote
            return (
                TaxHarvestService._Quote(
                    price=price,
                    currency=listing_currency(company.ticker, company.currency),
                    price_date=price_date,
                    source="cotizacion",
                ),
                None,
            )
        if position.valuation_hold_reason:
            return None, "valoracion_en_suspenso"
        if position.market_price is None or Decimal(str(position.market_price)) <= 0:
            return None, "sin_precio"
        major, divisor = normalize_currency(position.currency)
        if major is None:
            return None, "precio_sin_divisa"
        price = Decimal(str(position.market_price)) / Decimal(divisor)
        return (
            TaxHarvestService._Quote(
                price=price, currency=major, price_date=position.as_of,
                source="precio_guardado",
            ),
            None,
        )

    @staticmethod
    def _offset_and_saving(
        compensable: Decimal | None,
        total_computable: Decimal,
        fiscal_year: int,
        fiscal_ok: bool,
    ) -> tuple[Decimal | None, dict[str, Any] | None]:
        """Ganancia compensada y banda de ahorro (nunca una cifra exacta).

        El ahorro es ``offset × tipo marginal`` y el tipo marginal depende
        del resto de la base del ahorro, que GerarAI no conoce: se devuelve
        la banda entre el tipo mínimo y el máximo de la escala vigente del
        ejercicio, con la etiqueta «hasta ~Z €». Sin escenario fiscal o sin
        ganancia compensable no hay banda.
        """
        if not fiscal_ok or compensable is None:
            return None, None
        offset = min(total_computable, compensable)
        if offset <= 0:
            return Decimal("0"), {
                "min_eur": 0.0,
                "max_eur": 0.0,
                "label": "Sin ganancia compensable este año: el ahorro estimado es 0 €.",
            }
        try:
            rates = [rate for _low, _high, rate in savings_bands(fiscal_year)]
        except ValueError:
            return offset, None
        low, high = min(rates), max(rates)
        band_min = (offset * low).quantize(Decimal("0.01"))
        band_max = (offset * high).quantize(Decimal("0.01"))
        return offset, {
            "min_eur": float(band_min),
            "max_eur": float(band_max),
            "label": (
                f"Hasta ~{band_max:,.2f} € (banda estimada entre ~{band_min:,.2f} € y "
                f"~{band_max:,.2f} € según el tipo marginal del resto de tu base "
                "del ahorro, que no se conoce aquí)."
            ),
            "note": (
                "Solo compensa ganancias realizadas de este año. La pérdida "
                "también podría compensar hasta el 25 % de los rendimientos "
                "del capital mobiliario (art. 49.1 LIRPF), no incluido en "
                "esta banda."
            ),
        }
