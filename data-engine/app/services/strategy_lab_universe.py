"""Universo histórico point-in-time para backtesting, con sesgo declarado.

Un backtest honesto solo puede elegir entre lo que cotizaba ENTONCES: incluir
hoy una empresa que salió a bolsa después es lookahead, y excluir a las que
quebraron o dejaron de cotizar infla el resultado (sesgo de supervivencia).

Membresía en ``as_of`` con lo que la BD realmente sabe:
- primera barra de ``market_prices`` <= as_of (proxy de «ya cotizaba»: no hay
  fecha de salida a bolsa registrada; se declara, no se inventa);
- ``delisted_at`` nulo o posterior a as_of (las deslistadas SIGUEN dentro
  mientras cotizaban: excluirlas sería el sesgo que se quiere evitar).
Lo que no se puede saber se cuenta y se avisa: empresas sin ninguna barra,
deslistadas sin evidencia primaria (``delisted_at`` solo se fija con ella,
ver ``listing_delisting``) y barras que empiezan tarde por cobertura, no por
salida a bolsa. Solo lectura.
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Company, MarketPrice
from app.services.strategy_lab_data_quality import SURVIVORSHIP_WARNING

MAX_MEMBERS = 500


def point_in_time_universe(db: Session, as_of: date) -> dict:
    first_bar = dict(db.execute(
        select(MarketPrice.company_id, func.min(MarketPrice.date))
        .where(MarketPrice.adj_close.is_not(None), MarketPrice.adj_close > 0)
        .group_by(MarketPrice.company_id)
    ).all())
    companies = db.execute(
        select(Company.id, Company.ticker, Company.delisted_at).order_by(Company.ticker)
    ).all()
    members, future, delisted_before, without_bars = [], 0, 0, 0
    delisted_members = 0
    for cid, ticker, delisted_at in companies:
        start = first_bar.get(cid)
        if start is None:
            without_bars += 1
            continue
        if start > as_of:
            future += 1  # aún no cotizaba (o sin cobertura): fuera, sin lookahead
            continue
        if delisted_at is not None and delisted_at.date() <= as_of:
            delisted_before += 1
            continue
        if delisted_at is not None:
            delisted_members += 1  # cotizaba entonces, baja después: DENTRO
        members.append({"ticker": ticker, "primera_barra": start.isoformat(),
                        "deslistada_despues": delisted_at.date().isoformat() if delisted_at else None})
    return {
        "as_of": as_of.isoformat(),
        "miembros": members[:MAX_MEMBERS],
        "n_miembros": len(members),
        "miembros_truncados": max(0, len(members) - MAX_MEMBERS),
        "deslistadas_incluidas": delisted_members,
        "excluidas_aun_no_cotizaban": future,
        "excluidas_ya_deslistadas": delisted_before,
        "sin_ninguna_barra": without_bars,
        "sesgo_supervivencia": "PARCIAL" if delisted_members or delisted_before else "NO_MEDIDO",
        "avisos": [
            SURVIVORSHIP_WARNING,
            "La primera barra guardada es el proxy de «ya cotizaba»: puede empezar "
            "tarde por cobertura del proveedor, no por la salida a bolsa real.",
            "Las deslistadas con evidencia primaria permanecen en el universo "
            "mientras cotizaban; las bajas sin evidencia no se pueden reconstruir.",
        ],
        "fuente": "companies + market_prices (primera barra) + delisted_at con evidencia primaria",
    }
