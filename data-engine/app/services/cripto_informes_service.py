"""Informes del paper trading cripto (PR 9): numeros medidos, nunca estimados.

Agrega lo que hay en crypto_paper_trades + crypto_signals del tenant y lo
devuelve como datos (la presentacion es del PR 10). Reglas de veracidad:
- Un agregado sin filas es None (SIN_DATOS), nunca 0 inventado.
- Solo los trades CERRADOS cuentan para PnL y win rate; los abiertos se
  cuentan aparte.
- Todos los numeros salen de las filas persistidas (precios y fees leidos).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.cripto_paper import CriptoPaperTrade
from app.models.cripto_signal import CriptoSignal


@dataclass(frozen=True)
class ResumenTipo:
    tipo: str
    cerrados: int
    pnl_medio_pct: Decimal | None  # None = sin cerrados
    aciertos: int  # pnl_pct_neto > 0
    win_rate_pct: Decimal | None  # None = sin cerrados


@dataclass(frozen=True)
class InformeCripto:
    abiertos: int
    cerrados: int
    pnl_total_pct: Decimal | None  # suma de pnl_pct_neto de los cerrados
    pnl_medio_pct: Decimal | None
    win_rate_pct: Decimal | None
    por_tipo: list[ResumenTipo] = field(default_factory=list)


def _redondear(x: Decimal) -> Decimal:
    return x.quantize(Decimal("0.000001"))


def informe_paper(db: Session, tenant_id: int) -> InformeCripto:
    """Resumen del paper trading del tenant con los datos persistidos."""
    abiertos = db.scalar(
        select(func.count()).select_from(CriptoPaperTrade).where(
            CriptoPaperTrade.tenant_id == tenant_id, CriptoPaperTrade.status == "open"
        )
    ) or 0
    cerrados_rows = db.execute(
        select(CriptoPaperTrade, CriptoSignal.tipo)
        .join(CriptoSignal, CriptoSignal.id == CriptoPaperTrade.signal_id)
        .where(CriptoPaperTrade.tenant_id == tenant_id, CriptoPaperTrade.status == "closed")
    ).all()
    if not cerrados_rows:
        return InformeCripto(
            abiertos=abiertos, cerrados=0,
            pnl_total_pct=None, pnl_medio_pct=None, win_rate_pct=None, por_tipo=[],
        )
    pnls = [t.pnl_pct_neto for t, _ in cerrados_rows if t.pnl_pct_neto is not None]
    total = _redondear(sum(pnls, Decimal(0))) if pnls else None
    medio = _redondear(sum(pnls, Decimal(0)) / len(pnls)) if pnls else None
    aciertos = sum(1 for p in pnls if p > 0)
    win = _redondear(Decimal(aciertos) / len(pnls) * 100) if pnls else None
    por_tipo: list[ResumenTipo] = []
    for tipo in sorted({t for _, t in cerrados_rows}):
        sub = [t.pnl_pct_neto for t, ty in cerrados_rows if ty == tipo and t.pnl_pct_neto is not None]
        sub_aciertos = sum(1 for p in sub if p > 0)
        por_tipo.append(ResumenTipo(
            tipo=tipo,
            cerrados=len(sub),
            pnl_medio_pct=_redondear(sum(sub, Decimal(0)) / len(sub)) if sub else None,
            aciertos=sub_aciertos,
            win_rate_pct=_redondear(Decimal(sub_aciertos) / len(sub) * 100) if sub else None,
        ))
    return InformeCripto(
        abiertos=abiertos, cerrados=len(cerrados_rows),
        pnl_total_pct=total, pnl_medio_pct=medio, win_rate_pct=win, por_tipo=por_tipo,
    )
