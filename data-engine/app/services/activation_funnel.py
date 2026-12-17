"""Embudo de activación derivado de las tablas existentes (agregado).

Responde «¿cuántos tenants llegan a cada hito del primer uso y en cuánto
tiempo?» sin servicio de analytics ni eventos nuevos: lee solo el
``created_at`` (``TimestampMixin``) de ``Tenant``, ``WatchItem``,
``Transaction``, ``ThesisVersion`` y ``AlertRule``. La salida es agregada
(conteos, porcentajes y medianas); nunca lleva identificadores de tenant,
usuario ni empresa, y por eso no se expone en ningún endpoint: con una N
pequeña, un agregado visible para cualquier usuario filtraría actividad
ajena. Lo imprime el script de ops ``scripts/activation_funnel_report.py``.

Límite honesto: el reloj arranca en el alta del tenant, que es el primer
uso real tras la aprobación, NO en la solicitud de acceso. La espera de la
aprobación manual queda fuera (vive en Mongo/``account_approvals``, no en
estas tablas), así que esto mide activación post-aprobación, no el tiempo
total desde que alguien pide entrar.

Definiciones de hito (primera fila del tenant en cada tabla):
- ``watchlist_2``: segunda empresa seguida (el paso 1 de «Primeros pasos»
  pide seguir 2); el instante es el ``created_at`` de esa segunda fila.
- ``first_transaction``: primera transacción registrada (manual o
  importada; el ``created_at`` es cuándo entró en GerarAI, no el
  ``trade_date`` histórico del extracto).
- ``first_thesis``: primera ``ThesisVersion``, también si quedó en draft:
  mide «generó su primera tesis», no «la publicó».
- ``first_alert``: primera regla de alerta creada.

Un hito sin filas se declara como 0 (0,0 % y mediana sin datos), nunca se
inventa. Filas con ``tenant_id`` nulo (legado anterior al multi-tenant) no
cuentan: no se pueden atribuir a ningún tenant. Una duración negativa
(hito anterior al alta del tenant, p. ej. datos sembrados) cuenta como
hito alcanzado pero se excluye de la mediana: una mediana negativa sería
un artefacto, no una medición.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AlertRule, Tenant, ThesisVersion, Transaction, WatchItem

# (clave, etiqueta visible) en el orden de la escalera de «Primeros pasos».
MILESTONES: tuple[tuple[str, str], ...] = (
    ("watchlist_2", "Watchlist con 2 o más empresas"),
    ("first_transaction", "Primera transacción"),
    ("first_thesis", "Primera tesis"),
    ("first_alert", "Primera alerta"),
)


@dataclass(frozen=True)
class MilestoneStat:
    key: str
    label: str
    tenants_reached: int
    share_percent: float
    # Mediana de horas desde el alta del tenant; None = sin datos (0 filas
    # o todas las duraciones excluidas por negativas). No se finge un 0.
    median_hours_to_reach: float | None


@dataclass(frozen=True)
class ActivationFunnel:
    tenants_total: int
    milestones: tuple[MilestoneStat, ...]


def _as_utc(value: datetime) -> datetime:
    """SQLite devuelve datetimes naive; se leen como UTC (así se escriben)."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def compute_activation_funnel(
    tenant_created_at: Mapping[int, datetime],
    reached_at: Mapping[str, Mapping[int, datetime]],
) -> ActivationFunnel:
    """Núcleo puro: altas de tenant + instante de cada hito por tenant.

    Los ids solo se usan para emparejar dentro del cálculo; el resultado
    agregado no contiene ninguno. Hitos de tenants desconocidos se ignoran
    (no inflan el numerador por encima del denominador).
    """
    total = len(tenant_created_at)
    stats: list[MilestoneStat] = []
    for key, label in MILESTONES:
        durations_hours: list[float] = []
        reached = 0
        for tenant_id, milestone_at in reached_at.get(key, {}).items():
            created_at = tenant_created_at.get(tenant_id)
            if created_at is None:
                continue
            reached += 1
            hours = (_as_utc(milestone_at) - _as_utc(created_at)).total_seconds() / 3600.0
            if hours >= 0:
                durations_hours.append(hours)
        stats.append(
            MilestoneStat(
                key=key,
                label=label,
                tenants_reached=reached,
                share_percent=round(100.0 * reached / total, 1) if total else 0.0,
                median_hours_to_reach=(
                    round(statistics.median(durations_hours), 2) if durations_hours else None
                ),
            )
        )
    return ActivationFunnel(tenants_total=total, milestones=tuple(stats))


def _nth_time_per_tenant(rows: Iterable[tuple[int | None, datetime]], n: int) -> dict[int, datetime]:
    """Instante de la fila n-ésima (1-based) de cada tenant, por created_at."""
    by_tenant: dict[int, list[datetime]] = {}
    for tenant_id, created_at in rows:
        if tenant_id is None:
            continue
        by_tenant.setdefault(tenant_id, []).append(created_at)
    result: dict[int, datetime] = {}
    for tenant_id, times in by_tenant.items():
        if len(times) >= n:
            result[tenant_id] = sorted(times)[n - 1]
    return result


def build_activation_funnel(session: Session) -> ActivationFunnel:
    """Lee las cinco tablas (solo tenant_id + created_at) y agrega."""
    # Los tenants del seed demo de Comunidad (demo-community-*) no son
    # altas reales: contarlos diluía cada porcentaje del embudo.
    tenant_created_at = {
        tenant_id: created_at
        for tenant_id, created_at in session.execute(
            select(Tenant.id, Tenant.created_at).where(
                ~Tenant.external_id.like("demo-community-%"))).all()
    }
    reached_at = {
        "watchlist_2": _nth_time_per_tenant(
            session.execute(select(WatchItem.tenant_id, WatchItem.created_at)).all(),
            2,
        ),
        "first_transaction": _nth_time_per_tenant(
            session.execute(select(Transaction.tenant_id, Transaction.created_at)).all(),
            1,
        ),
        "first_thesis": _nth_time_per_tenant(
            session.execute(select(ThesisVersion.tenant_id, ThesisVersion.created_at)).all(),
            1,
        ),
        "first_alert": _nth_time_per_tenant(
            session.execute(select(AlertRule.tenant_id, AlertRule.created_at)).all(),
            1,
        ),
    }
    return compute_activation_funnel(tenant_created_at, reached_at)


def _es_number(value: float, decimals: int = 1) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")


def format_activation_funnel(funnel: ActivationFunnel) -> str:
    """Informe de texto agregado, sin identificadores, listo para ops."""
    lines = [
        "Embudo de activación (derivado de tablas existentes, agregado)",
        f"Tenants: {funnel.tenants_total}",
    ]
    for stat in funnel.milestones:
        if stat.median_hours_to_reach is None:
            median = "mediana: sin datos"
        else:
            median = f"mediana desde el alta: {_es_number(stat.median_hours_to_reach, 2)} h"
        lines.append(
            f"- {stat.label}: {stat.tenants_reached} "
            f"({_es_number(stat.share_percent)} % de los tenants), {median}"
        )
    lines.append(
        "Límite: mide desde el alta del tenant (primer uso real tras la "
        "aprobación), no desde la solicitud de acceso; la espera de la "
        "aprobación manual queda fuera."
    )
    return "\n".join(lines)
