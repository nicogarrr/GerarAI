"""Capa compartida de solo lectura para fundamentales publicos entre tenants.

Regla unica de aislamiento y precedencia:
- Si el tenant activo ya tiene filas propias para ``company_id`` en la entidad
  consultada, sus filas mandan SIEMPRE y no se mezclan con las de otro tenant.
- Solo cuando el tenant activo tiene 0 filas propias para ``company_id``, se
  elige de forma determinista UN unico tenant donante con filas publicas
  validadas (mayor cobertura de metricas/filas, luego mas reciente, luego
  menor ``tenant_id``), evitando duplicados parciales entre multiples tenants.
- Las filas privadas, manuales, sinteticas o sobreescritas por revisiones
  humanas (``FactRevision`` aprobada) ni documentos privados (``own_thesis``,
  subidas manuales, tombstones) se comparten jamas.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, bindparam, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.sql_chunks import sql_in_chunks
from app.models import (
    CalculatedMetric,
    Document,
    DocumentChunk,
    FactRevision,
    FinancialFact,
    FinancialStatement,
)
from app.models.declared_input_value import DeclaredInputValue

PRIVATE_FACT_SOURCE_TYPES: frozenset[str] = frozenset(
    {
        "manual",
        "manual_upload",
        "manual_transcript",
        "own_thesis",
        "personal_note",
        "seed",
        "test",
        "dummy",
        "placeholder",
        "inferred",
        "user",
        "chat",
        # BYOK: hechos pagados con la clave de un espacio (planes personales)
        # nunca se donan a otro tenant; sin procedencia por fila, FMP/Finnhub
        # quedan fuera de la capa compartida hasta registrar key_origin.
        "fmp",
        "finnhub",
    }
)

PRIVATE_DOCUMENT_SOURCE_TYPES: frozenset[str] = frozenset(
    {
        "manual",
        "manual_upload",
        "manual_transcript",
        "own_thesis",
        "personal_note",
        "external_thesis",
        "seed",
        "test",
        "dummy",
        "placeholder",
        "inferred",
        "user",
        "chat",
        "fmp",
        "finnhub",
    }
)

OFFICIAL_PUBLIC_DOCUMENT_SOURCE_TYPES: tuple[str, ...] = (
    "SEC",
    "ESEF",
    "CNMV",
    "companies_house",
    "primary_official",
    "annual_report",
    "interim_report",
)


def _private_document_ids_subquery():
    """Ids de documentos privados/tombstoned (NOT IN de public_financial_fact_filter).

    La lista de tipos va como literal en el SQL (literal_execute, orden estable): asi
    PG puede demostrar que el predicado implica el de ix_documents_private (indice
    parcial, migracion 0151) tambien con parametros $n de psycopg3 y planes genericos.
    Mismo predicado y mismos resultados que antes.
    """
    types = bindparam(
        "private_document_types", sorted(PRIVATE_DOCUMENT_SOURCE_TYPES), expanding=True, literal_execute=True
    )
    return select(Document.id).where(
        or_(
            Document.retention_tombstoned_at.is_not(None),
            and_(
                Document.source_type.is_not(None),
                func.lower(Document.source_type).in_(types),
            ),
        )
    )


def public_financial_fact_filter() -> Any:
    """Predicado SQL de hechos publicos compartibles (excluye manual/seed/revisiones)."""
    return and_(
        func.lower(FinancialFact.source_type).notin_(PRIVATE_FACT_SOURCE_TYPES),
        ~FinancialFact.id.in_(
            select(FactRevision.financial_fact_id).where(FactRevision.status == "approved")
        ),
        or_(
            FinancialFact.source_id.is_(None),
            ~FinancialFact.source_id.in_(_private_document_ids_subquery()),
        ),
    )


def public_financial_statement_filter() -> Any:
    """Predicado SQL de estados financieros publicos compartibles.

    Un estado sin documento de origen (``source_id`` NULL) es manual/sin procedencia: es privado.
    """
    return and_(
        FinancialStatement.source_id.is_not(None),
        ~FinancialStatement.source_id.in_(_private_document_ids_subquery()),
    )


def public_declared_guidance_filter() -> Any:
    """Solo guias oficiales extraidas de documentos (nunca manual/infer/default)."""
    return and_(
        DeclaredInputValue.input_key.like("guidance.%"),
        DeclaredInputValue.method == "extract",
        DeclaredInputValue.status == "oficial",
        or_(
            DeclaredInputValue.document_id.is_(None),
            ~DeclaredInputValue.document_id.in_(_private_document_ids_subquery()),
        ),
    )


def public_declared_estimate_filter() -> Any:
    """Solo estimaciones congeladas del sistema (nunca manual/infer/default)."""
    return and_(
        DeclaredInputValue.input_key.like("estimate.%"),
        DeclaredInputValue.method == "derive",
        DeclaredInputValue.status == "derivado",
        or_(
            DeclaredInputValue.document_id.is_(None),
            ~DeclaredInputValue.document_id.in_(_private_document_ids_subquery()),
        ),
    )


def _timestamp_score(value: Any) -> float:
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
        return dt.timestamp()
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.timestamp()
        except ValueError:
            return 0.0
    return 0.0


def _donor_rank_key(
    primary_count: int,
    secondary_count: int,
    latest: Any,
    tenant_id: Any,
) -> tuple[int, int, float, tuple[int, Any]]:
    tid_key = (0, tenant_id) if isinstance(tenant_id, int) else (1, str(tenant_id))
    return (-int(primary_count), -int(secondary_count), -_timestamp_score(latest), tid_key)


def tenant_has_company_rows(
    db: Session,
    model: Any,
    company_id: int,
    *extra_where: Any,
    tenant_id: Any | None = None,
) -> bool:
    """True si la sesion tiene tenant activo y ya posee >= 1 fila para ``company_id``."""
    active_tenant = tenant_id if tenant_id is not None else db.info.get("tenant_id")
    if active_tenant is None:
        return False
    return (
        db.scalar(
            select(model.id)
            .where(
                model.tenant_id == active_tenant,
                model.company_id == company_id,
                *extra_where,
            )
            .limit(1)
            .execution_options(include_all_tenants=True)
        )
        is not None
    )


def companies_with_own_rows(
    db: Session,
    model: Any,
    company_ids: list[int],
    *extra_where: Any,
) -> set[int]:
    """Subconjunto de ``company_ids`` en los que el tenant activo ya tiene >= 1 fila."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or not company_ids:
        return set()
    found: set[int] = set()
    for chunk in sql_in_chunks(set(company_ids)):
        found.update(
            int(cid)
            for cid in db.scalars(
                select(model.company_id)
                .where(
                    model.tenant_id == tenant_id,
                    model.company_id.in_(chunk),
                    *extra_where,
                )
                .distinct()
            ).all()
        )
    return found


# Cache en memoria del donante elegido por (tenant activo, empresa). El predicado
# publico (NOT IN de revisiones y de documentos privados) hace la consulta cara y
# una ficha la repite por cada metrica/servicio. DECLARADO: el donante puede tardar
# hasta _DONOR_CACHE_TTL_SECONDS en cambiar cuando otro tenant ingesta mas hechos;
# NO afecta a la precedencia de filas propias: tenant_has_company_rows se evalua
# siempre en vivo antes de consultar donante. Tambien se cachea "sin donante".
_DONOR_CACHE_TTL_SECONDS = 300
_DONOR_CACHE_MAX = 8192
_MISSING = object()
_donor_cache: dict[tuple[Any, int], tuple[float, Any]] = {}
_donor_cache_lock = threading.Lock()


def clear_donor_cache() -> None:
    with _donor_cache_lock:
        _donor_cache.clear()


def select_donor_tenants_for_facts_batch(
    db: Session,
    company_ids: list[int],
    *,
    current_tenant_id: Any,
) -> dict[int, Any]:
    """Elige un unico donante determinista de ``FinancialFact`` publicos por empresa."""
    if not company_ids or current_tenant_id is None:
        return {}
    now = time.monotonic()
    result: dict[int, Any] = {}
    misses: list[int] = []
    with _donor_cache_lock:
        for cid in {int(c) for c in company_ids}:
            hit = _donor_cache.get((current_tenant_id, cid))
            if hit is not None and now - hit[0] < _DONOR_CACHE_TTL_SECONDS:
                if hit[1] is not _MISSING:
                    result[cid] = hit[1]
            else:
                misses.append(cid)
    if not misses:
        return result
    fresh = _query_donor_tenants_for_facts(db, misses, current_tenant_id=current_tenant_id)
    stamp = time.monotonic()
    with _donor_cache_lock:
        if len(_donor_cache) + len(misses) > _DONOR_CACHE_MAX:
            _donor_cache.clear()
        for cid in misses:
            _donor_cache[(current_tenant_id, cid)] = (stamp, fresh.get(cid, _MISSING))
    result.update(fresh)
    return result


def _query_donor_tenants_for_facts(
    db: Session,
    company_ids: list[int],
    *,
    current_tenant_id: Any,
) -> dict[int, Any]:
    best: dict[int, tuple[tuple[int, int, float, tuple[int, Any]], Any]] = {}
    n_metrics = func.count(func.distinct(FinancialFact.metric))
    n_rows = func.count()
    latest = func.max(FinancialFact.updated_at)
    for chunk in sql_in_chunks(set(company_ids)):
        rows = db.execute(
            select(
                FinancialFact.company_id,
                FinancialFact.tenant_id,
                n_metrics,
                n_rows,
                latest,
            )
            .where(
                FinancialFact.company_id.in_(chunk),
                FinancialFact.tenant_id != current_tenant_id,
                FinancialFact.tenant_id.is_not(None),
                public_financial_fact_filter(),
            )
            .group_by(FinancialFact.company_id, FinancialFact.tenant_id)
            .execution_options(include_all_tenants=True)
        ).all()
        for cid, tid, metrics_cnt, rows_cnt, upd in rows:
            cid_int = int(cid)
            rank = _donor_rank_key(int(metrics_cnt or 0), int(rows_cnt or 0), upd, tid)
            if cid_int not in best or rank < best[cid_int][0]:
                best[cid_int] = (rank, tid)
    return {cid: tid for cid, (_, tid) in best.items()}


def select_donor_tenant_for_facts(
    db: Session,
    company_id: int,
    *,
    current_tenant_id: Any,
) -> Any | None:
    return select_donor_tenants_for_facts_batch(
        db, [company_id], current_tenant_id=current_tenant_id
    ).get(company_id)


def _select_donor_tenant(
    db: Session,
    model: Any,
    company_id: int,
    *public_where: Any,
    current_tenant_id: Any,
    primary_expr: Any | None = None,
) -> Any | None:
    n_rows = func.count()
    primary = primary_expr if primary_expr is not None else n_rows
    latest = func.max(model.updated_at)
    rows = db.execute(
        select(model.tenant_id, primary, n_rows, latest)
        .where(
            model.company_id == company_id,
            model.tenant_id != current_tenant_id,
            model.tenant_id.is_not(None),
            *public_where,
        )
        .group_by(model.tenant_id)
        .execution_options(include_all_tenants=True)
    ).all()
    if not rows:
        return None
    winner = min(
        rows,
        key=lambda row: _donor_rank_key(int(row[1] or 0), int(row[2] or 0), row[3], row[0]),
    )
    return winner[0]


def shared_public_facts(
    db: Session,
    company_id: int,
    *,
    metric: str | None = None,
    period: str | None = None,
    extra_where: tuple[Any, ...] = (),
    order_by: tuple[Any, ...] = (),
    limit: int | None = None,
    load_source: bool = False,
) -> list[FinancialFact]:
    """Hechos publicos de un unico donante cuando el tenant tiene 0 filas de ``company_id``."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or tenant_has_company_rows(db, FinancialFact, company_id):
        return []
    donor = select_donor_tenant_for_facts(db, company_id, current_tenant_id=tenant_id)
    if donor is None:
        return []
    stmt = select(FinancialFact).where(
        FinancialFact.company_id == company_id,
        FinancialFact.tenant_id == donor,
        public_financial_fact_filter(),
        *extra_where,
    )
    if metric is not None:
        stmt = stmt.where(FinancialFact.metric == metric)
    if period is not None:
        stmt = stmt.where(FinancialFact.period == period)
    if load_source:
        stmt = stmt.options(selectinload(FinancialFact.source))
    if order_by:
        stmt = stmt.order_by(*order_by)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt.execution_options(include_all_tenants=True)).all())


def shared_public_statements(
    db: Session,
    company_id: int,
    *,
    extra_where: tuple[Any, ...] = (),
    order_by: tuple[Any, ...] = (),
    limit: int | None = None,
) -> list[FinancialStatement]:
    """Estados financieros publicos cuando el tenant tiene 0 filas de ``company_id``."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or tenant_has_company_rows(db, FinancialStatement, company_id):
        return []
    donor = _select_donor_tenant(
        db,
        FinancialStatement,
        company_id,
        public_financial_statement_filter(),
        current_tenant_id=tenant_id,
    )
    if donor is None:
        return []
    stmt = select(FinancialStatement).where(
        FinancialStatement.company_id == company_id,
        FinancialStatement.tenant_id == donor,
        public_financial_statement_filter(),
        *extra_where,
    )
    if order_by:
        stmt = stmt.order_by(*order_by)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt.execution_options(include_all_tenants=True)).all())


def _filter_private_calculated_metrics(
    db: Session, rows: list[CalculatedMetric]
) -> list[CalculatedMetric]:
    """Excluye metricas calculadas que dependan de hechos privados o revisados."""
    if not rows:
        return []
    suspect_ids: set[int] = set()
    kept_candidates: list[CalculatedMetric] = []
    for row in rows:
        trace = row.calculation_trace if isinstance(row.calculation_trace, dict) else {}
        raw_inputs = trace.get("inputs")
        inputs = raw_inputs if isinstance(raw_inputs, dict) else {}
        if any(
            isinstance(item, dict)
            and str(item.get("source_type") or "").strip().lower() in PRIVATE_FACT_SOURCE_TYPES
            for item in inputs.values()
        ):
            continue
        fact_ids = [int(fid) for fid in (row.source_fact_ids or []) if isinstance(fid, int)]
        suspect_ids.update(fact_ids)
        kept_candidates.append(row)
    if not suspect_ids:
        return kept_candidates
    public_fact_ids: set[int] = set()
    for chunk in sql_in_chunks(suspect_ids):
        public_fact_ids.update(
            int(fid)
            for fid in db.scalars(
                select(FinancialFact.id)
                .where(FinancialFact.id.in_(chunk), public_financial_fact_filter())
                .execution_options(include_all_tenants=True)
            ).all()
        )
    out: list[CalculatedMetric] = []
    for row in kept_candidates:
        fact_ids = [int(fid) for fid in (row.source_fact_ids or []) if isinstance(fid, int)]
        if fact_ids and not set(fact_ids) <= public_fact_ids:
            continue
        out.append(row)
    return out


def shared_public_calculated_metrics(
    db: Session,
    company_id: int,
    *,
    extra_where: tuple[Any, ...] = (),
    order_by: tuple[Any, ...] = (),
    limit: int | None = None,
) -> list[CalculatedMetric]:
    """Metricas calculadas publicas de un unico donante cuando el tenant tiene 0."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or tenant_has_company_rows(db, CalculatedMetric, company_id):
        return []
    ok_expr = func.sum(case((CalculatedMetric.status == "ok", 1), else_=0))
    donor = _select_donor_tenant(
        db,
        CalculatedMetric,
        company_id,
        current_tenant_id=tenant_id,
        primary_expr=ok_expr,
    )
    if donor is None:
        return []
    stmt = select(CalculatedMetric).where(
        CalculatedMetric.company_id == company_id,
        CalculatedMetric.tenant_id == donor,
        *extra_where,
    )
    if order_by:
        stmt = stmt.order_by(*order_by)
    rows = list(db.scalars(stmt.execution_options(include_all_tenants=True)).all())
    filtered = _filter_private_calculated_metrics(db, rows)
    return filtered[:limit] if limit is not None else filtered


def shared_public_declared_inputs(
    db: Session,
    company_id: int,
    *,
    key_prefix: str,
    current_only: bool = True,
    tenant_id: Any | None = None,
) -> list[DeclaredInputValue]:
    """Fallback publico para ``guidance.*`` (extract/oficial) o ``estimate.*`` (derive/derivado)."""
    active_tenant = tenant_id if tenant_id is not None else db.info.get("tenant_id")
    if active_tenant is None:
        return []
    if key_prefix == "guidance.":
        public_filter = public_declared_guidance_filter()
    elif key_prefix == "estimate.":
        public_filter = public_declared_estimate_filter()
    else:
        raise ValueError(f"Unsupported shared declared input prefix: {key_prefix}")

    if tenant_has_company_rows(
        db,
        DeclaredInputValue,
        company_id,
        DeclaredInputValue.input_key.like(f"{key_prefix}%"),
        tenant_id=active_tenant,
    ):
        return []

    distinct_keys = func.count(func.distinct(DeclaredInputValue.input_key))
    donor = _select_donor_tenant(
        db,
        DeclaredInputValue,
        company_id,
        public_filter,
        current_tenant_id=active_tenant,
        primary_expr=distinct_keys,
    )
    if donor is None:
        return []

    stmt = select(DeclaredInputValue).where(
        DeclaredInputValue.company_id == company_id,
        DeclaredInputValue.tenant_id == donor,
        public_filter,
    )
    if current_only:
        stmt = stmt.where(DeclaredInputValue.superseded_at.is_(None))
    return list(
        db.scalars(
            stmt.order_by(DeclaredInputValue.id).execution_options(include_all_tenants=True)
        ).all()
    )


# Hasta N empresas: una sola agregacion; mas: dos pasos (lotes de /snapshots, medidos en prod).
_ONE_PASS_MAX_COMPANIES = 1


def _resolved_counts_one_pass(
    db: Session,
    entity: Any,
    company_ids: list[int],
    *,
    tenant_id: Any,
    public_where: tuple[Any, ...] = (),
    ok_column: Any | None = None,
) -> dict[int, int]:
    """Una sola agregacion (propio y donantes a la vez): 1 query. Para pocas empresas."""
    own_count = func.sum(case((entity.tenant_id == tenant_id, 1), else_=0))
    pub_cond = (
        and_(entity.tenant_id != tenant_id, *public_where)
        if public_where
        else (entity.tenant_id != tenant_id)
    )
    public_count = func.sum(case((pub_cond, 1), else_=0))
    ok_expr = (
        func.sum(case((and_(pub_cond, ok_column == "ok"), 1), else_=0))
        if ok_column is not None
        else public_count
    )
    latest = func.max(entity.updated_at)

    rows = db.execute(
        select(entity.company_id, entity.tenant_id, own_count, public_count, ok_expr, latest)
        .where(entity.company_id.in_(company_ids))
        .group_by(entity.company_id, entity.tenant_id)
        .execution_options(include_all_tenants=True)
    ).all()

    own_by_company: dict[int, int] = {}
    donor_best: dict[int, tuple[tuple[int, int, float, tuple[int, Any]], int]] = {}
    for cid, tid, own_n, pub_n, ok_n, upd in rows:
        cid_int = int(cid)
        if tid == tenant_id:
            own_val = int(own_n or 0)
            if own_val > 0:
                own_by_company[cid_int] = own_val
            continue
        if tid is None:
            continue
        pub_val = int(pub_n or 0)
        if pub_val <= 0:
            continue
        rank = _donor_rank_key(int(ok_n or 0), pub_val, upd, tid)
        if cid_int not in donor_best or rank < donor_best[cid_int][0]:
            donor_best[cid_int] = (rank, pub_val)

    return {
        int(cid): (
            own_by_company[int(cid)]
            if int(cid) in own_by_company
            else donor_best[int(cid)][1]
            if int(cid) in donor_best
            else 0
        )
        for cid in company_ids
    }


def resolved_snapshot_counts(
    db: Session,
    entity: Any,
    company_ids: list[int],
    *,
    public_where: tuple[Any, ...] = (),
    ok_column: Any | None = None,
) -> dict[int, int]:
    """Conteo por empresa en UNA query: propio si >0; si es 0, del donante publico."""
    if not company_ids:
        return {}
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None:
        rows = db.execute(
            select(entity.company_id, func.count())
            .where(entity.company_id.in_(company_ids))
            .group_by(entity.company_id)
        ).all()
        return {int(cid): int(n) for cid, n in rows}

    if len(company_ids) <= _ONE_PASS_MAX_COMPANIES:
        # Una empresa (ficha /snapshot): una agregacion cuesta lo que las filas de ESA
        # empresa; dos pasos anadian 1 query por entidad (13 vs presupuesto 10 en
        # test_perf_guard_query_budgets) sin ahorrar lecturas relevantes.
        return _resolved_counts_one_pass(
            db, entity, company_ids, tenant_id=tenant_id, public_where=public_where, ok_column=ok_column
        )

    # Dos pasos (medido por el piloto en prod, 3 dic: 91% de las filas leidas eran de OTROS
    # tenants y solo sirven si el tenant activo tiene 0 propias). Mismo resultado que la
    # agregacion unica: propio si > 0; el donante solo se calcula para las empresas sin propias.
    own_rows = db.execute(
        select(entity.company_id, func.count())
        .where(entity.company_id.in_(company_ids), entity.tenant_id == tenant_id)
        .group_by(entity.company_id)
        .execution_options(include_all_tenants=True)
    ).all()
    own_by_company: dict[int, int] = {int(cid): int(n) for cid, n in own_rows}
    missing = [cid for cid in company_ids if int(cid) not in own_by_company]

    donor_best: dict[int, tuple[tuple[int, int, float, tuple[int, Any]], int]] = {}
    if missing:
        pub_cond = (
            and_(entity.tenant_id != tenant_id, *public_where)
            if public_where
            else (entity.tenant_id != tenant_id)
        )
        public_count = func.sum(case((pub_cond, 1), else_=0))
        ok_expr = (
            func.sum(case((and_(pub_cond, ok_column == "ok"), 1), else_=0))
            if ok_column is not None
            else public_count
        )
        latest = func.max(entity.updated_at)
        rows = db.execute(
            select(entity.company_id, entity.tenant_id, public_count, ok_expr, latest)
            .where(entity.company_id.in_(missing), entity.tenant_id != tenant_id)
            .group_by(entity.company_id, entity.tenant_id)
            .execution_options(include_all_tenants=True)
        ).all()
        for cid, tid, pub_n, ok_n, upd in rows:
            # tenant_id != T en SQL ya excluye los NULL (antes se saltaban aqui).
            cid_int = int(cid)
            pub_val = int(pub_n or 0)
            if pub_val <= 0:
                continue
            rank = _donor_rank_key(int(ok_n or 0), pub_val, upd, tid)
            if cid_int not in donor_best or rank < donor_best[cid_int][0]:
                donor_best[cid_int] = (rank, pub_val)

    return {
        int(cid): (
            own_by_company[int(cid)]
            if int(cid) in own_by_company
            else donor_best[int(cid)][1]
            if int(cid) in donor_best
            else 0
        )
        for cid in company_ids
    }


def shared_public_sec_documents(
    db: Session,
    company_id: int,
    *,
    limit: int = 8,
) -> list[Document]:
    """Filings SEC oficiales ya ingeridos por otro tenant cuando el actual tiene 0."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or tenant_has_company_rows(
        db, Document, company_id, Document.source_type == "SEC"
    ):
        return []
    donor = _select_donor_tenant(
        db,
        Document,
        company_id,
        Document.source_type == "SEC",
        Document.retention_tombstoned_at.is_(None),
        current_tenant_id=tenant_id,
    )
    if donor is None:
        return []
    return list(
        db.scalars(
            select(Document)
            .where(
                Document.company_id == company_id,
                Document.tenant_id == donor,
                Document.source_type == "SEC",
                Document.retention_tombstoned_at.is_(None),
            )
            .order_by(Document.published_at.desc().nullslast(), Document.id.desc())
            .limit(limit)
            .execution_options(include_all_tenants=True)
        ).all()
    )


def shared_public_filing_has_text(db: Session, company_id: int, url: str) -> bool:
    """True si un filing oficial publico ya tiene chunks en otro tenant."""
    tenant_id = db.info.get("tenant_id")
    if tenant_id is None or not url:
        return False
    doc_ids = db.scalars(
        select(Document.id)
        .where(
            Document.company_id == company_id,
            Document.source_url == url,
            Document.source_type.in_(OFFICIAL_PUBLIC_DOCUMENT_SOURCE_TYPES),
            Document.retention_tombstoned_at.is_(None),
        )
        .execution_options(include_all_tenants=True)
    ).all()
    if not doc_ids:
        return False
    return (
        db.scalar(
            select(DocumentChunk.id)
            .where(DocumentChunk.document_id.in_(doc_ids))
            .limit(1)
            .execution_options(include_all_tenants=True)
        )
        is not None
    )
