"""Database metrics endpoint for monitoring pool stats and disk usage."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from app.core.config import get_settings
from app.core.database import engine, get_db
from app.core.tenancy import session_tenant_id
from app.services.owner_destination import owner_tenant_id

router = APIRouter(tags=["admin"])
logger = logging.getLogger(__name__)


def _collection_error(section: str, exc: Exception) -> dict[str, str]:
    # Driver messages may contain connection details, SQL or parameters.
    # Keep the section and exception class for operators, not the raw text.
    error = type(exc).__name__
    logger.warning("%s: %s", section, error)
    return {"error": error}


def _get_pool_stats() -> dict[str, Any]:
    """Get connection pool statistics.
    
    Returns metrics about the connection pool state including active connections,
    idle connections, and pool configuration.
    """
    try:
        pool = engine.pool
        if not isinstance(pool, QueuePool):
            return {"error": "Unsupported pool"}
        # QueuePool starts empty; capacity is not the number of idle
        # connections, and overflow() is negative while filling base slots.
        size = pool.size()
        return {
            "size": size,
            "checked_out": pool.checkedout(),
            "overflow": max(0, pool.overflow()),
            "checked_in": pool.checkedin(),
            "max_overflow": getattr(pool, "_max_overflow", None),
            "pool_size": size,
            "timeout": pool.timeout(),
        }
    except Exception as exc:  # noqa: BLE001
        return _collection_error("Failed to collect pool stats", exc)


def _get_disk_usage(db: Session) -> dict[str, Any]:
    """Get database disk usage metrics.
    
    For PostgreSQL: returns database size and table sizes.
    For SQLite: returns database file size.
    """
    try:
        dialect = db.bind.dialect.name if db.bind else "unknown"
        
        if dialect == "postgresql":
            # Get database size
            db_size_result = db.execute(
                text("SELECT pg_database_size(current_database()) as size")
            ).first()
            db_size_bytes = db_size_result[0] if db_size_result else 0
            
            # Get table sizes (top 10 largest)
            table_sizes = db.execute(
                text("""
                    SELECT 
                        schemaname || '.' || tablename as table_name,
                        pg_total_relation_size(schemaname||'.'||tablename) as total_bytes,
                        pg_relation_size(schemaname||'.'||tablename) as table_bytes,
                        pg_total_relation_size(schemaname||'.'||tablename) - pg_relation_size(schemaname||'.'||tablename) as index_bytes
                    FROM pg_tables
                    WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
                    ORDER BY total_bytes DESC
                    LIMIT 10
                """)
            ).fetchall()
            
            return {
                "dialect": dialect,
                "database_size_bytes": db_size_bytes,
                "database_size_mb": round(db_size_bytes / (1024 * 1024), 2),
                "top_tables": [
                    {
                        "table": row[0],
                        "total_bytes": row[1],
                        "total_mb": round(row[1] / (1024 * 1024), 2),
                        "table_bytes": row[2],
                        "index_bytes": row[3],
                    }
                    for row in table_sizes
                ],
            }
        elif dialect == "sqlite":
            # Get page count and page size
            page_count = db.execute(text("PRAGMA page_count")).scalar()
            page_size = db.execute(text("PRAGMA page_size")).scalar()
            size_bytes = (page_count or 0) * (page_size or 0)
            
            return {
                "dialect": dialect,
                "database_size_bytes": size_bytes,
                "database_size_mb": round(size_bytes / (1024 * 1024), 2),
                "page_count": page_count,
                "page_size": page_size,
            }
        else:
            return {
                "dialect": dialect,
                "error": "Unsupported dialect for disk usage metrics",
            }
    except Exception as exc:  # noqa: BLE001
        return _collection_error("Failed to collect disk usage", exc)


def _get_table_bloat(db: Session) -> dict[str, Any]:
    """Detect table bloat in PostgreSQL.
    
    Table bloat occurs when deleted or updated rows leave unused space.
    This is PostgreSQL-specific.
    """
    try:
        dialect = db.bind.dialect.name if db.bind else "unknown"
        
        if dialect != "postgresql":
            return {"dialect": dialect, "note": "Table bloat detection only available for PostgreSQL"}
        
        # Simplified bloat detection query
        bloat_results = db.execute(
            text("""
                SELECT
                    schemaname || '.' || relname as table_name,
                    pg_total_relation_size(relid) as total_bytes,
                    n_dead_tup,
                    n_live_tup,
                    CASE WHEN n_live_tup > 0
                        THEN round(100.0 * n_dead_tup / (n_live_tup + n_dead_tup), 2)
                        ELSE 0
                    END as dead_tuple_percent
                FROM pg_stat_user_tables
                WHERE n_dead_tup > 1000
                ORDER BY n_dead_tup DESC
                LIMIT 10
            """)
        ).fetchall()
        
        return {
            "dialect": dialect,
            "bloated_tables": [
                {
                    "table": row[0],
                    "total_bytes": row[1],
                    "total_mb": round(row[1] / (1024 * 1024), 2),
                    "dead_tuples": row[2],
                    "live_tuples": row[3],
                    "dead_tuple_percent": float(row[4]),
                }
                for row in bloat_results
            ],
        }
    except Exception as exc:  # noqa: BLE001
        return _collection_error("Failed to detect table bloat", exc)


async def _collect_metrics(db: Session) -> dict[str, Any]:
    """Collect all database metrics in parallel."""
    # Only the bind crosses threads. Each collector opens and closes its own
    # Session in the thread that runs its SQL, not in the request dependency.
    bind = db.get_bind()

    def collect_storage(collector):
        with Session(bind=bind) as worker_db:
            return collector(worker_db)

    pool_stats, disk_usage, table_bloat = await asyncio.gather(
        asyncio.to_thread(_get_pool_stats),
        asyncio.to_thread(collect_storage, _get_disk_usage),
        asyncio.to_thread(collect_storage, _get_table_bloat),
        return_exceptions=True,
    )
    
    # Handle exceptions from gather
    if isinstance(pool_stats, Exception):
        pool_stats = {"error": type(pool_stats).__name__}
    if isinstance(disk_usage, Exception):
        disk_usage = {"error": type(disk_usage).__name__}
    if isinstance(table_bloat, Exception):
        table_bloat = {"error": type(table_bloat).__name__}
    
    return {
        "pool": pool_stats,
        "disk_usage": disk_usage,
        "table_bloat": table_bloat,
    }


@router.get("/admin/db-metrics")
async def db_metrics(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Get database performance metrics.

    Metadatos operativos de TODA la base: solo con el gate de ops abierto
    (mismo flag que las invalidaciones globales). En producción es un script
    de operación, no una ruta que cualquier tenant pueda leer.

    Returns:
        - Connection pool statistics (active, idle, max connections)
        - Disk usage (database size, table sizes)
        - Table bloat detection (PostgreSQL only)

    This endpoint requires authentication and is intended for monitoring
    and operational visibility.
    """
    settings = get_settings()
    if not settings.cache_global_invalidation_allowed:
        raise HTTPException(status_code=404, detail="Not found")
    # El flag de operaciones no concede privilegios. No usar aquí el
    # fallback de destinos de alertas a la primera cuenta registrada.
    owner = (settings.global_alert_owner_user_id or "").strip()
    tenant_id = session_tenant_id(db)
    if not owner or tenant_id is None or db.info.get("user_id") != owner:
        raise HTTPException(status_code=403, detail="Solo el propietario")

    bind = db.get_bind()

    def matches_owner() -> bool:
        with Session(bind=bind) as owner_db:
            return owner_tenant_id(owner_db, settings) == tenant_id

    if not await asyncio.to_thread(matches_owner):
        raise HTTPException(status_code=403, detail="Solo el propietario")
    return await _collect_metrics(db)
