import logging
import re
import sys
import threading
import time
import weakref
from collections import OrderedDict
from collections.abc import Generator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import create_engine, event, false, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker, with_loader_criteria

from app.core.auth import MSG_IDENTITY_REQUIRED, ResearchPrincipal, get_research_principal
from app.core.config import Settings, get_settings
from app.core.db_admission import AdmissionLease, admit_database_request, is_read_request

logger = logging.getLogger(__name__)

# Forward-compat migration failures recorded by init_db(). Empty means the
# schema is fully migrated. A non-empty list means at least one optional
# ALTER / back-fill did NOT run: the schema is half-migrated and every query
# touching the missing column will 500 with no hint that startup was the
# cause. Surfaced by `schema_migration_issues()` for the health payload.
_SCHEMA_MIGRATION_ERRORS: list[dict[str, str]] = []


def schema_migration_issues() -> list[dict[str, str]]:
    """Forward-compat migration failures recorded by the last `init_db()`.

    Each entry is `{"statement": <sql or label>, "error": "<ExceptionClass>"}`.
    Never raises, never blocks: a failed optional alter is a degraded schema,
    not a dead process.
    """
    return [dict(item) for item in _SCHEMA_MIGRATION_ERRORS]


def _record_schema_migration_error(statement: str, exc: BaseException) -> None:
    """Log an optional migration failure at ERROR and keep it for /api/health.

    Only the exception TYPE is recorded, never its message: an init failure
    can carry SQL fragments and host paths, and this is surfaced by a public
    endpoint.
    """
    _SCHEMA_MIGRATION_ERRORS.append(
        {"statement": statement, "error": type(exc).__name__}
    )
    logger.error(
        "Optional schema migration failed (statement=%r, error=%s). "
        "The schema is degraded: queries touching the missing column will fail.",
        statement,
        type(exc).__name__,
        exc_info=exc,
    )


def _execute_optional(statement: str, sql: str) -> bool:
    """Run ONE optional forward-compat statement, isolated from its siblings.

    The previous shape wrapped all 30+ ALTERs and the tenant_id back-fill in a
    single `except Exception: pass`: one failure (locked DB, read-only volume)
    left a half-migrated schema with no log, no metric and no startup failure.
    Each statement is now attempted on its own so a failure is reported with
    the statement that caused it and the remaining migrations still run.
    """
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
    except Exception as exc:  # noqa: BLE001 — never block startup on optional alter
        _record_schema_migration_error(statement, exc)
        return False
    return True


class Base(DeclarativeBase):
    pass


def _engine_connect_args(
    database_url: str,
    idle_timeout_ms: int,
    statement_timeout_ms: int = 0,
    application_name: str | None = None,
) -> dict:
    """connect_args por motor.

    Los timeouts de sesion son SOLO Postgres (parametros via `options`,
    validos en psycopg2 y psycopg3):
    - idle-in-transaction: una transaccion abierta y olvidada (worker
      colgado entre queries) no bloquea UPDATEs durante minutos.
    - statement_timeout (A14, leccion A11): una sola consulta lenta no
      puede retener una conexion del pool sin limite (en A11 una retencion
      de 278 s tumbo el motor con 92x503; el idle-in-transaction no la
      corta porque la consulta esta ACTIVA, no idle). Solo lo activa el
      backend HTTP via compose (60 s, el presupuesto de pagina); los
      workers lo dejan a 0 porque sus backfills legitimos duran mas.
      0 = desactivado (defecto en codigo y en workers).
    sqlite lleva check_same_thread y el resto de motores no recibe nada.
    """
    if database_url.startswith("sqlite"):
        return {"check_same_thread": False}
    scheme = database_url.split(":", 1)[0].lower()
    if not scheme.startswith("postgresql"):
        return {}
    options = []
    if idle_timeout_ms > 0:
        options.append(
            f"-c idle_in_transaction_session_timeout={int(idle_timeout_ms)}"
        )
    if statement_timeout_ms > 0:
        options.append(f"-c statement_timeout={int(statement_timeout_ms)}")
    if application_name:
        # Sin application_name, pg_stat_activity no atribuye ninguna
        # conexion a su servicio (medido 2026-12-15: 46 backends con
        # application_name vacio e idle-in-transaction sin dueno).
        safe = re.sub(r"[^a-z0-9-]", "-", application_name.lower())[:63].strip("-")
        if safe:
            options.append(f"-c application_name={safe}")
    return {"options": " ".join(options)} if options else {}


def _application_name(settings: Settings, argv: list[str] | None = None) -> str:
    """Nombre del servicio para pg_stat_activity (sin datos del usuario).

    HTTP si WORKERS_ENABLED=false; si no, la cola dramatiq (-Q) o el
    scheduler segun argv, para saber que contenedor retiene conexiones.
    """
    if not settings.workers_enabled:
        return "gerarai-http"
    args = list(sys.argv if argv is None else argv)
    if any("scheduler" in arg for arg in args):
        return "gerarai-scheduler"
    for index, arg in enumerate(args):
        queue = None
        if arg in {"-Q", "--queues"} and index + 1 < len(args):
            queue = args[index + 1]
        elif arg.startswith("--queues="):
            queue = arg.split("=", 1)[1]
        if queue:
            return f"gerarai-worker-{queue.split(',')[0]}"
    return "gerarai-worker"


def _engine_pool_kwargs(database_url: str, settings: Settings) -> dict:
    """Parametros de pool SOLO para Postgres.

    sqlite (tests y desarrollo local) conserva su pool por defecto: pasarle
    pool_size/max_overflow no aporta y cambia su semantica de conexiones.
    Los valores llegan de DB_POOL_SIZE / DB_MAX_OVERFLOW / DB_POOL_TIMEOUT /
    DB_POOL_RECYCLE; el compose fija 20+10 en el backend y 4+2 en los workers.
    """
    scheme = database_url.split(":", 1)[0].lower().split("+", 1)[0]
    if scheme not in {"postgres", "postgresql"}:
        return {}
    return {
        "pool_size": settings.db_pool_size,
        "max_overflow": settings.db_max_overflow,
        "pool_timeout": settings.db_pool_timeout,
        "pool_recycle": settings.db_pool_recycle,
    }


def _engine_isolation_kwargs(database_url: str) -> dict:
    """Nivel de aislamiento transaccional para Postgres (READ COMMITTED)."""
    scheme = database_url.split(":", 1)[0].lower().split("+", 1)[0]
    if scheme in {"postgres", "postgresql"}:
        return {"isolation_level": "READ COMMITTED"}
    return {}


settings = get_settings()
engine = create_engine(
    settings.database_url,
    connect_args=_engine_connect_args(
        settings.database_url,
        settings.idle_in_transaction_session_timeout_ms,
        settings.db_statement_timeout_ms,
        _application_name(settings),
    ),
    pool_pre_ping=True,
    **_engine_pool_kwargs(settings.database_url, settings),
    **_engine_isolation_kwargs(settings.database_url),
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

_HEALTH_ENGINE = None
_HEALTH_ENGINE_LOCK = threading.Lock()
# Capacidad del pool de salud: hay TRES consumidores legitimos que pueden
# pedir conexion a la vez -- la sonda database y la sonda schema de
# /health/ready corren en paralelo, y /api/backend-status cruza
# /api/health (tercera sonda) con /health/ready en un Promise.all. Con el
# 1+1 anterior el tercer checkout esperaba el pool_timeout (0,5 s) y, si
# las dos primeras sondas retenian mas que eso bajo carga (pre_ping,
# reconexion, CPU saturada), salia error:TimeoutError y readiness
# degradaba la BD (503 si el que perdia era database) con Postgres sano:
# la misma clase de falso degradado que el engine dedicado vino a evitar,
# recreada dentro del propio pool de salud. 3 conexiones base cubren a
# los tres consumidores y el overflow absorbe hilos que vencieron su
# deadline de 1 s en asyncio.wait_for (cancela la espera, no el hilo) y
# siguen reteniendo hasta el statement_timeout de servidor. Techo total
# 5, despreciable frente a max_connections=200.
_HEALTH_POOL_SIZE = 3
_HEALTH_MAX_OVERFLOW = 2


def health_engine():
    """Engine dedicado y minimo para las sondas de salud (SELECT 1).

    La sonda de BD de readiness es hard-required (503 si falla), pero si
    saca conexion del pool de peticiones, un pool saturado por trafico la
    deja esperando el pool_timeout (5 s) muy por encima de su deadline de
    1 s: database=TimeoutError y contenedor unhealthy con Postgres sano
    (2026-12-15: readiness en 503 y backend-status down mientras Postgres
    iba al 2,5 % de CPU). La presion del pool de peticiones ya se reporta
    aparte como degraded sin 503 (_probe_pool); la sonda de BD debe medir
    la BD, no la cola del pool. Pool propio 3+2 (ver _HEALTH_POOL_SIZE) con checkout fail-fast
    (0,5 s) y statement_timeout de servidor de 1 s. Perezoso: solo el
    proceso HTTP que sondea lo crea; los workers no pagan conexiones.
    En sqlite (tests/dev) se reutiliza el engine principal.
    """
    global _HEALTH_ENGINE
    if _HEALTH_ENGINE is not None:
        return _HEALTH_ENGINE
    with _HEALTH_ENGINE_LOCK:
        if _HEALTH_ENGINE is None:
            scheme = settings.database_url.split(":", 1)[0].split("+", 1)[0]
            if scheme not in {"postgres", "postgresql"}:
                _HEALTH_ENGINE = engine
            else:
                connect_args = _engine_connect_args(
                    settings.database_url, 0, 1000, "gerarai-health"
                )
                connect_args["connect_timeout"] = 1
                _HEALTH_ENGINE = create_engine(
                    settings.database_url,
                    connect_args=connect_args,
                    pool_pre_ping=True,
                    pool_size=_HEALTH_POOL_SIZE,
                    max_overflow=_HEALTH_MAX_OVERFLOW,
                    pool_timeout=0.5,
                    pool_recycle=settings.db_pool_recycle,
                )
    return _HEALTH_ENGINE


@event.listens_for(Session, "do_orm_execute")
def _scope_tenant_queries(execute_state) -> None:
    # El criteria acota todos los selects ORM con contexto de tenant:
    # entity loads y tambien column selects, agregados, GROUP BY, joins,
    # subqueries IN y window functions (medido en SQLAlchemy 2.1.6, rango
    # fijado >=2.0.32,<2.2). Los predicados explicitos de
    # app/core/tenancy.py siguen siendo obligatorios como segunda capa:
    # defensa en profundidad, fail-closed sin contexto y ejecuciones
    # no-ORM (Core/text()), que nunca pasan por aqui.
    if execute_state.execution_options.get("include_all_tenants"):
        return
    tenant_id = execute_state.session.info.get("tenant_id")
    from app.models.entities import InferredInput, TenantOwnedMixin

    # Inferences are private even in unscoped background/test sessions. NULL
    # authors are quarantined, never a public fallback. Maintenance reads use
    # the explicit include_all_tenants escape hatch above.
    if tenant_id is None:
        if execute_state.is_select:
            execute_state.statement = execute_state.statement.options(
                with_loader_criteria(InferredInput, lambda model: false(), include_aliases=True)
            )
        elif (execute_state.is_update or execute_state.is_delete) and (
            getattr(getattr(execute_state.statement, "table", None), "name", None)
            == "inferred_inputs"
        ):
            raise RuntimeError("Tenant context is required for inferred input writes")
        return

    if execute_state.is_select:
        execute_state.statement = execute_state.statement.options(
            with_loader_criteria(
                TenantOwnedMixin,
                lambda model: model.tenant_id == tenant_id,
                include_aliases=True,
            )
        )
        return
    if execute_state.is_update or execute_state.is_delete:
        # Bulk UPDATE/DELETE Core: sin este filtro una sentencia sin WHERE de
        # tenant barria todas las filas de todos los tenants.
        _scope_tenant_dml(execute_state, tenant_id)


def _scope_tenant_dml(execute_state, tenant_id) -> None:
    statement = execute_state.statement
    table = getattr(statement, "table", None)
    if table is None or "tenant_id" not in table.c:
        return
    if execute_state.is_update:
        values = getattr(statement, "_values", None) or {}
        ordered_values = getattr(statement, "_ordered_values", None) or ()
        keys = [*values, *(column for column, _ in ordered_values)]
        # Core updates retain string keys, while ORM updates use Columns.
        # ordered_values() and execute(update(table), parameters) are also
        # SET assignments; neither is guaranteed to populate _values.
        parameters = execute_state.parameters
        batches = parameters if isinstance(parameters, (list, tuple)) else [parameters]
        keys.extend(
            key for batch in batches if isinstance(batch, dict) for key in batch
        )
        if any(
            (column if isinstance(column, str) else getattr(column, "key", ""))
            == "tenant_id"
            for column in keys
        ):
            raise RuntimeError(
                "Changing tenant_id through bulk updates is not allowed"
            )
    execute_state.statement = statement.where(table.c.tenant_id == tenant_id)


@event.listens_for(Session, "before_flush")
def _assign_tenant_to_new_rows(session: Session, _flush_context, _instances) -> None:
    tenant_id = session.info.get("tenant_id")
    from sqlalchemy import inspect as sa_inspect

    from app.models.entities import AuditLog, InferredInput, TenantOwnedMixin

    # AuditLog es append-only: nunca se permite modificar ni borrar registros de auditoria.
    for instance in [*session.dirty, *session.deleted]:
        if isinstance(instance, AuditLog):
            raise RuntimeError("AuditLog is append-only and cannot be updated or deleted")

    # Also reject attached/privileged-loaded cross-tenant mutations and deletes.
    # Do not rely only on SELECT filters to protect an already-loaded object.
    for instance in [*session.new, *session.dirty, *session.deleted]:
        if not isinstance(instance, InferredInput):
            continue
        if tenant_id is None:
            raise RuntimeError("Tenant context is required for inferred input writes")
        if instance.tenant_id is not None and instance.tenant_id != tenant_id:
            raise RuntimeError("Cross-tenant writes are not allowed")
        if instance not in session.new and instance.tenant_id is None:
            raise RuntimeError("Legacy inferred input ownership requires audited recovery")

    # P1-5: tenant_id es inmutable en filas persistentes. Reasignarlo (o
    # vaciarlo) via session.dirty no debe poder hacer commit.
    for instance in session.dirty:
        if not isinstance(instance, TenantOwnedMixin):
            continue
        history = sa_inspect(instance).attrs.tenant_id.history
        if history.has_changes() and list(history.deleted) != list(history.added):
            raise RuntimeError(
                "Cross-tenant writes are not allowed: tenant_id is immutable"
            )

    tenant_rows = [instance for instance in session.new if isinstance(instance, TenantOwnedMixin)]
    if tenant_id is None:
        if settings.research_auth_required and tenant_rows:
            raise RuntimeError("Tenant context is required for tenant-owned writes")
        return

    for instance in tenant_rows:
        if instance.tenant_id is None:
            instance.tenant_id = tenant_id
        elif instance.tenant_id != tenant_id:
            raise RuntimeError("Cross-tenant writes are not allowed")


def _rollback_quietly(db: Session) -> None:
    """Rollback que nunca explota ni enmascara el resultado de la petición.

    Si Postgres mató la sesión por idle-in-transaction (>30 s en HTTP,
    p. ej. cálculo Python largo entre consultas bajo saturación CPU del
    host), el rollback de limpieza lanza OperationalError: en el
    ``finally`` de get_db eso sustituía la respuesta ya calculada por
    un 500 y además saltaba el ``db.close()``, reteniendo la conexión
    muerta fuera del pool hasta el GC. La conexión inválida se descarta
    al cerrar; aquí solo se registra la clase del fallo.
    """
    try:
        db.rollback()
    except Exception as exc:  # noqa: BLE001 — limpieza, nunca enmascarar
        logger.warning(
            "rollback de limpieza falló (%s); la sesión se cierra igual",
            type(exc).__name__,
        )


_TENANT_CACHE_TTL_SECONDS = 60.0
_TENANT_CACHE_MAX_ENTRIES = 1024
_TENANT_CACHE_LOCK = threading.Lock()
_TENANT_CACHES: weakref.WeakKeyDictionary[
    object, OrderedDict[str, tuple[int, str, str | None, float]]
] = weakref.WeakKeyDictionary()


def _tenant_cache_key_obj(db: Session) -> object | None:
    bind = db.get_bind()
    if bind is None:
        return None
    return getattr(bind, "engine", bind)


def _get_cached_tenant(
    db: Session, external_id: str
) -> tuple[int, str, str | None] | None:
    now = time.monotonic()
    try:
        key_obj = _tenant_cache_key_obj(db)
    except Exception:  # noqa: BLE001 - cache opcional
        return None
    if key_obj is None:
        return None
    with _TENANT_CACHE_LOCK:
        try:
            cache = _TENANT_CACHES.get(key_obj)
        except TypeError:
            return None
        if cache is None:
            return None
        entry = cache.get(external_id)
        if entry is None:
            return None
        tenant_id, tenant_status, language, expires_at = entry
        if expires_at <= now or tenant_status != "active":
            cache.pop(external_id, None)
            return None
        cache.move_to_end(external_id)
        return (tenant_id, tenant_status, language)


def _set_cached_tenant(
    db: Session,
    external_id: str,
    *,
    tenant_id: int,
    tenant_status: str,
    language: str | None,
) -> None:
    if tenant_status != "active":
        return
    try:
        key_obj = _tenant_cache_key_obj(db)
    except Exception:  # noqa: BLE001 - cache opcional
        return
    if key_obj is None:
        return
    expires_at = time.monotonic() + _TENANT_CACHE_TTL_SECONDS
    with _TENANT_CACHE_LOCK:
        try:
            cache = _TENANT_CACHES.get(key_obj)
            if cache is None:
                cache = OrderedDict()
                _TENANT_CACHES[key_obj] = cache
        except TypeError:
            return
        cache[external_id] = (tenant_id, tenant_status, language, expires_at)
        cache.move_to_end(external_id)
        while len(cache) > _TENANT_CACHE_MAX_ENTRIES:
            cache.popitem(last=False)


def invalidate_tenant_cache(
    db: Session | None = None,
    *,
    external_id: str | None = None,
    tenant_id: int | None = None,
) -> None:
    """Invalida la cache en proceso de resolucion de Tenant en get_db."""
    with _TENANT_CACHE_LOCK:
        if db is None and external_id is None and tenant_id is None:
            _TENANT_CACHES.clear()
            return
        if db is not None:
            try:
                key_obj = _tenant_cache_key_obj(db)
                targets = (
                    [_TENANT_CACHES[key_obj]]
                    if key_obj is not None and key_obj in _TENANT_CACHES
                    else []
                )
            except (TypeError, Exception):  # noqa: BLE001
                targets = list(_TENANT_CACHES.values())
        else:
            targets = list(_TENANT_CACHES.values())
        for cache in targets:
            if external_id is None and tenant_id is None:
                cache.clear()
                continue
            if external_id is not None:
                cache.pop(external_id, None)
            if tenant_id is not None:
                stale = [k for k, v in cache.items() if v[0] == tenant_id]
                for key in stale:
                    cache.pop(key, None)


def get_db(
    principal: ResearchPrincipal | None = Depends(get_research_principal),
    request: Request = None,
    _admission: AdmissionLease | None = Depends(admit_database_request),
) -> Generator[Session, None, None]:
    # Fail-closed: with research auth required there is never an anonymous
    # session. Writes without a tenant must be impossible, not just unscoped.
    #
    # La condicion incluye is_production a proposito. get_research_principal ya
    # es fail-closed en produccion, pero get_db decide por su cuenta y antes
    # solo miraba research_auth_required: con el flag a false, produccion
    # abria sesiones anonimas -> sin db.info["tenant_id"] -> los guards de
    # _scope_tenant_queries/_scope_tenant_dml/_assign_tenant_to_new_rows no
    # inyectan nada y TODAS las consultas quedan sin scope de tenant.
    if principal is None and (
        settings.research_auth_required or settings.is_production
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=MSG_IDENTITY_REQUIRED,
        )
    db = SessionLocal()
    tenant = None
    used_cache = False
    try:
        from app.core.i18n import (
            DEFAULT_LANGUAGE,
            current_language,
            extract_tenant_language,
            language_enabled,
            tenant_stored_language,
        )

        if principal:
            principal_email = getattr(principal, "email", None)
            principal_username = getattr(principal, "username", None)
            cached_tenant = _get_cached_tenant(db, principal.tenant_external_id)
            email_cached = False
            if cached_tenant is not None and principal_email:
                from app.services.email_alerts import is_binding_cached

                email_cached = is_binding_cached(
                    db, cached_tenant[0], principal.user_id, principal_email
                )
            if cached_tenant is not None and (not principal_email or email_cached):
                cached_tenant_id, _cached_status, cached_language = cached_tenant
                db.info["tenant_id"] = cached_tenant_id
                db.info["user_id"] = principal.user_id
                if principal_email:
                    db.info["user_email"] = principal_email
                if principal_username:
                    db.info["username"] = principal_username
                if request is not None:
                    request.state.tenant_id = cached_tenant_id
                language = current_language()
                if language == DEFAULT_LANGUAGE and language_enabled():
                    language = cached_language or DEFAULT_LANGUAGE
                db.info["language"] = language
                used_cache = True
            else:
                from app.models import Tenant

                tenant = db.scalar(
                    select(Tenant).where(
                        Tenant.external_id == principal.tenant_external_id
                    )
                )
                if tenant is None:
                    tenant = Tenant(
                        external_id=principal.tenant_external_id,
                        name=f"Workspace {principal.tenant_external_id[:80]}",
                        metadata_={"created_by": principal.user_id},
                    )
                    db.add(tenant)
                    try:
                        db.commit()
                    except IntegrityError:
                        # Race: otra peticion concurrente creo el mismo tenant primero.
                        db.rollback()
                        tenant = db.scalar(
                            select(Tenant).where(
                                Tenant.external_id == principal.tenant_external_id
                            )
                        )
                        if tenant is None:
                            raise
                    db.refresh(tenant)
                # Tombstone: un tenant ``deleted`` nunca se materializa de nuevo
                # (la fila sigue existiendo por external_id). La unica excepcion
                # es el propio DELETE de privacidad, que solo devuelve la
                # respuesta idempotente ``already_deleted`` sin leer ni escribir
                # datos del tenant. Cualquier otro endpoint recibe 403.
                deleted_retry = (
                    tenant.status == "deleted"
                    and request is not None
                    and request.method == "DELETE"
                    and request.url.path.rstrip("/") == "/api/privacy/account"
                )
                if tenant.status != "active" and not deleted_retry:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail="Tenant access is not active",
                    )
                tenant_language = extract_tenant_language(tenant)
                if tenant.status == "active":
                    _set_cached_tenant(
                        db,
                        principal.tenant_external_id,
                        tenant_id=tenant.id,
                        tenant_status=tenant.status,
                        language=tenant_language,
                    )
                db.info["tenant_id"] = tenant.id
                db.info["user_id"] = principal.user_id
                if principal_email:
                    db.info["user_email"] = principal_email
                    # La direccion llega firmada con la identidad: es la de la
                    # sesion, no un dato del cliente. Se guarda como destino
                    # propio para los avisos por correo del usuario.
                    from app.services.email_alerts import (
                        clear_binding_cache,
                        is_binding_cached,
                        sync_binding,
                    )

                    if not is_binding_cached(db, tenant.id, principal.user_id, principal_email):
                        try:
                            sync_binding(db, tenant.id, principal.user_id, principal_email)
                            if db.new or db.dirty or db.deleted:
                                db.commit()
                        except IntegrityError:
                            # Carrera con otra peticion del mismo usuario: la fila ya
                            # existe; la siguiente peticion la actualiza si hace falta.
                            db.rollback()
                            clear_binding_cache(db, tenant_id=tenant.id, user_id=principal.user_id)
                # Nombre público firmado (fase 3): lo exige comentar en la
                # comunidad (thesis_comments.create_comment). Fuera del bloque de
                # correo: son datos independientes.
                if principal_username:
                    db.info["username"] = principal_username
                # #E5: el middleware de latencia por endpoint tiene que particionar
                # sus filas por tenant, y el id interno del tenant SOLO se resuelve
                # aqui (la identidad firmada lleva el external_id). request.state
                # vive en scope["state"], que el middleware ya tiene del mismo
                # request, asi que no hace falta resolver el tenant dos veces ni
                # leer cabeceras de autenticacion fuera de get_research_principal.
                if request is not None:
                    request.state.tenant_id = tenant.id
        if not used_cache:
            # Idioma de generacion de la peticion (i18n): los servicios que
            # puentean hilos propios (chat) copian db.info, no el contextvar.
            language = current_language()
            if language == DEFAULT_LANGUAGE and language_enabled():
                if tenant is not None:
                    language = extract_tenant_language(tenant) or DEFAULT_LANGUAGE
                else:
                    language = tenant_stored_language(db) or DEFAULT_LANGUAGE
            db.info["language"] = language
            # Preflight writes (new tenant/email binding) were committed above.
            # Release the read transaction before an endpoint queues for a worker
            # thread or waits on external I/O. Session.info survives rollback; the
            # endpoint lazily acquires a connection only when it actually uses DB.
            _rollback_quietly(db)
        # Read endpoints spend most of their budget on external I/O (NASDAQ,
        # EDGAR, Yahoo, LLM), which must not consume admission capacity. Release
        # the slot with the preflight connection; the SQLAlchemy pool
        # (pool_size + max_overflow) stays the hard bound on live connections.
        # Mutations keep the slot until the response so write bursts remain
        # bounded by the same tenant/global caps.
        if is_read_request(request):
            release = getattr(_admission, "release", None)
            if callable(release):
                release()
        yield db
    finally:
        _rollback_quietly(db)
        db.close()


def _quote_identifiers(names: list[str]) -> list[str]:
    """Identificadores SQL entrecomillados con escape de comillas internas.

    Los nombres salen de PRAGMA table_info (la propia DB), pero un nombre con
    '"' no debe poder romper el literal: sqlite escapa la comilla como "".
    """
    return ['"{}"'.format(name.replace('"', '""')) for name in names]


def init_db() -> None:
    import re

    from sqlalchemy import inspect

    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)

    # The record describes THIS run: a previous degraded startup must not keep
    # a stale entry forever, and a healthy re-run must clear it.
    _SCHEMA_MIGRATION_ERRORS.clear()

    # Lightweight forward-compat for SQLite/dev DBs created before new columns.
    # Every statement is attempted independently through `_execute_optional`
    # (or `_record_schema_migration_error` for the structural rebuild), so one
    # failure is logged at ERROR with the offending statement and the rest of
    # the forward-compat still runs. Nothing here ever blocks startup.
    try:
        inspector = inspect(engine)
        if settings.database_url.startswith("sqlite") and "investment_principles" in (
            inspector.get_table_names()
        ):
            principle_columns = {
                column["name"]
                for column in inspector.get_columns("investment_principles")
            }
            principle_additions = {
                "principle_fingerprint": "VARCHAR(64)",
                "semantic_duplicate_of_id": "INTEGER",
                "canonical_principle_id": "INTEGER",
                "version": "INTEGER NOT NULL DEFAULT 1",
                "superseded_by_id": "INTEGER",
            }
            for column, definition in principle_additions.items():
                if column in principle_columns:
                    continue
                _execute_optional(
                    f"ALTER TABLE investment_principles ADD COLUMN {column}",
                    "ALTER TABLE investment_principles "
                    f"ADD COLUMN {column} {definition}",
                )
            _execute_optional(
                "UPDATE investment_principles SET principle_fingerprint",
                "UPDATE investment_principles "
                "SET principle_fingerprint = lower(hex(randomblob(32))) "
                "WHERE principle_fingerprint IS NULL",
            )
        if "thesis_versions" in inspector.get_table_names():
            columns = {col["name"] for col in inspector.get_columns("thesis_versions")}
            if "input_fingerprint" not in columns:
                _execute_optional(
                    "ALTER TABLE thesis_versions ADD COLUMN input_fingerprint",
                    "ALTER TABLE thesis_versions ADD COLUMN input_fingerprint VARCHAR(64)",
                )
        if "news_events" in inspector.get_table_names():
            columns = {col["name"] for col in inspector.get_columns("news_events")}
            if "metadata" not in columns:
                _execute_optional(
                    "ALTER TABLE news_events ADD COLUMN metadata",
                    "ALTER TABLE news_events ADD COLUMN metadata JSON",
                )
        if settings.database_url.startswith("sqlite"):
            thesis_columns = {
                column["name"]: column
                for column in inspector.get_columns("thesis_versions")
            }
            nullable_thesis_values = (
                "current_price",
                "bear_value",
                "base_value",
                "bull_value",
                "expected_value",
                "margin_of_safety",
            )
            if any(
                not thesis_columns[column]["nullable"]
                for column in nullable_thesis_values
                if column in thesis_columns
            ):
                # SQLite cannot drop NOT NULL in place. Rebuild only this table,
                # preserving its constraints, data and explicit indexes.
                try:
                    with engine.connect() as conn:
                        create_sql = conn.execute(
                            text(
                                "SELECT sql FROM sqlite_master "
                                "WHERE type='table' AND name='thesis_versions'"
                            )
                        ).scalar_one()
                        index_sql = [
                            row[0]
                            for row in conn.execute(
                                text(
                                    "SELECT sql FROM sqlite_master WHERE type='index' "
                                    "AND tbl_name='thesis_versions' AND sql IS NOT NULL"
                                )
                            ).all()
                        ]
                        conn.commit()
                        conn.exec_driver_sql("PRAGMA foreign_keys=OFF")
                        conn.commit()
                        try:
                            with conn.begin():
                                rebuilt = create_sql.replace(
                                    "CREATE TABLE thesis_versions",
                                    "CREATE TABLE thesis_versions__nullable",
                                    1,
                                )
                                for column in nullable_thesis_values:
                                    rebuilt = re.sub(
                                        rf"(\b{column}\b\s+NUMERIC\([^)]+\))\s+NOT NULL",
                                        r"\1",
                                        rebuilt,
                                        count=1,
                                        flags=re.IGNORECASE,
                                    )
                                conn.exec_driver_sql(rebuilt)
                                names = [
                                    row[1]
                                    for row in conn.exec_driver_sql(
                                        "PRAGMA table_info(thesis_versions)"
                                    ).all()
                                ]
                                quoted = ", ".join(_quote_identifiers(names))
                                conn.exec_driver_sql(
                                    f"INSERT INTO thesis_versions__nullable ({quoted}) "  # nosec B608 -- identificadores de PRAGMA table_info (introspeccion) escapados con _quote_identifiers; sin input externo
                                    f"SELECT {quoted} FROM thesis_versions"
                                )
                                conn.exec_driver_sql("DROP TABLE thesis_versions")
                                conn.exec_driver_sql(
                                    "ALTER TABLE thesis_versions__nullable "
                                    "RENAME TO thesis_versions"
                                )
                                for statement in index_sql:
                                    conn.exec_driver_sql(statement)
                        finally:
                            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
                            conn.commit()
                except Exception as exc:  # noqa: BLE001 — one table, keep migrating
                    _record_schema_migration_error(
                        "REBUILD thesis_versions (drop NOT NULL on "
                        + ", ".join(nullable_thesis_values)
                        + ")",
                        exc,
                    )
                else:
                    inspector = inspect(engine)
            sqlite_forward_columns = {
                "positions": {
                    "portfolio_id": "INTEGER",
                    "base_currency": "VARCHAR(10) NOT NULL DEFAULT 'EUR'",
                    "market_value_native": "NUMERIC(24, 6)",
                    "market_value_base": "NUMERIC(24, 6)",
                    "cost_basis_native": "NUMERIC(24, 6)",
                    "cost_basis_base": "NUMERIC(24, 6)",
                    "unrealized_pnl_base": "NUMERIC(24, 6)",
                    "realized_pnl_base": "NUMERIC(24, 6)",
                    "fx_rate": "NUMERIC(20, 10)",
                },
                "transactions": {"portfolio_id": "INTEGER"},
                "fundamental_model_versions": {
                    "algorithm_version": "VARCHAR(160) NOT NULL DEFAULT 'unknown'",
                    "forecast_fingerprint": "VARCHAR(64) NOT NULL DEFAULT 'unknown'",
                    "market_snapshot_fingerprint": "VARCHAR(64) NOT NULL DEFAULT 'unknown'",
                    "valuation_snapshot_fingerprint": "VARCHAR(64) NOT NULL DEFAULT 'unknown'",
                    "code_commit_sha": "VARCHAR(80) NOT NULL DEFAULT 'unknown'",
                },
                "expectation_reviews": {
                    "actual_metric_id": "INTEGER",
                    "actual_source_type": "VARCHAR(40)",
                    "semantics": "VARCHAR(40) NOT NULL DEFAULT 'higher_is_better'",
                },
                "fundamental_drivers": {
                    "currency": "VARCHAR(10) NOT NULL DEFAULT 'N/A'",
                    "time_basis": "VARCHAR(40) NOT NULL DEFAULT 'point_in_time'",
                    "geography": "VARCHAR(120) NOT NULL DEFAULT 'global'",
                    "segment": "VARCHAR(160) NOT NULL DEFAULT 'consolidated'",
                    "period": "VARCHAR(40) NOT NULL DEFAULT 'unknown'",
                    "source": "VARCHAR(240) NOT NULL DEFAULT 'financial_fact'",
                },
            }
            table_names = set(inspector.get_table_names())
            for table_name, definitions in sqlite_forward_columns.items():
                if table_name not in table_names:
                    continue
                existing = {
                    column["name"] for column in inspector.get_columns(table_name)
                }
                for column_name, definition in definitions.items():
                    if column_name in existing:
                        continue
                    _execute_optional(
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}"',
                        f'ALTER TABLE "{table_name}" ADD COLUMN '
                        f'"{column_name}" {definition}',
                    )
                inspector = inspect(engine)
            tenant_tables = [
                table.name
                for table in Base.metadata.sorted_tables
                if "tenant_id" in table.columns
                and table.name in inspector.get_table_names()
            ]
            for table_name in tenant_tables:
                columns = {
                    col["name"]
                    for col in inspector.get_columns(table_name)
                }
                if "tenant_id" not in columns:
                    _execute_optional(
                        f'ALTER TABLE "{table_name}" ADD COLUMN tenant_id',
                        f'ALTER TABLE "{table_name}" ADD COLUMN tenant_id INTEGER',
                    )
                    inspector = inspect(engine)
    except Exception as exc:  # noqa: BLE001 — never block startup on optional alter
        # A structural failure (inspection itself, driver refusal) is still not
        # a reason to kill the process, but it is NEVER silent: an unlogged
        # half-migrated schema is how a missing column turns into an unexplained
        # 500 in every query that touches it.
        _record_schema_migration_error("init_db forward-compat block", exc)


def batch_refresh(db: Session, objects: list) -> None:
    """Reload many persistent instances of one model with a single SELECT.

    Equivalent to calling db.refresh on each object, but issues one query
    instead of one per object. All objects must share the same mapped class
    and already be persistent in the session.
    """
    if not objects:
        return
    model = type(objects[0])
    ids = [obj.id for obj in objects]
    db.scalars(
        select(model)
        .where(model.id.in_(ids))
        .execution_options(populate_existing=True)
    ).all()
