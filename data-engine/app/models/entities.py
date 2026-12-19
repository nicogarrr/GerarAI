from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

# Alias para las columnas llamadas `date`. Dentro del cuerpo de una clase,
# `date: Mapped[date]` hace que el anotado se refiera a la propia columna
# mientras se evalua, y pyright lo rechaza con "Type of 'date' could not be
# determined because it refers to itself".
_DateT = date
from decimal import Decimal

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    desc,
    event,
    func,
    text,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship, validates
from sqlalchemy.sql.elements import TextClause

from app.core.database import Base

if TYPE_CHECKING:
    from app.services.fact_anchor import FactAnchorSpec


def utcnow() -> datetime:
    return datetime.now(UTC)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ModelAlias(Base, TimestampMixin):
    """Stable internal model name mapped to a real provider identifier."""

    __tablename__ = "model_aliases"
    __table_args__ = (
        UniqueConstraint(
            "internal_alias", "provider", name="uq_model_alias_provider"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    internal_alias: Mapped[str] = mapped_column(String(120), index=True)
    provider: Mapped[str] = mapped_column(String(40), index=True)
    provider_model_id: Mapped[str] = mapped_column(String(240))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    context_window: Mapped[int] = mapped_column(Integer)
    input_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    output_cost: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    supported_capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)


class TenantOwnedMixin:
    """Marks rows that must be isolated by the active Research OS tenant."""

    tenant_id: Mapped[int | None] = mapped_column(
        ForeignKey("tenants.id"), nullable=True, index=True
    )


class Tenant(Base, TimestampMixin):
    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), default="Research workspace")
    status: Mapped[str] = mapped_column(String(40), default="active")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class Portfolio(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "portfolios"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_portfolio_tenant_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), default="Main")
    base_currency: Mapped[str] = mapped_column(String(10), default="EUR")
    is_default: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    positions: Mapped[list["Position"]] = relationship(
        "Position", back_populates="portfolio", cascade="all, delete-orphan"
    )
    transactions: Mapped[list["Transaction"]] = relationship(
        "Transaction", back_populates="portfolio", cascade="all, delete-orphan"
    )
    daily_snapshots: Mapped[list["PortfolioDailySnapshot"]] = relationship(
        "PortfolioDailySnapshot", back_populates="portfolio", cascade="all, delete-orphan"
    )
    tax_reports: Mapped[list["TaxReport"]] = relationship(
        "TaxReport", back_populates="portfolio", cascade="all, delete-orphan"
    )
    investment_plans: Mapped[list["InvestmentPlan"]] = relationship(
        "InvestmentPlan", back_populates="portfolio", cascade="all, delete-orphan"
    )


class WatchItem(TenantOwnedMixin, Base, TimestampMixin):
    """A symbol the tenant is following (research watchlist)."""

    __tablename__ = "watch_items"
    __table_args__ = (
        UniqueConstraint("tenant_id", "symbol", name="uq_watch_item_tenant_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    company: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Pauses future automatic thesis scheduling, not jobs already in flight.
    auto_analysis_enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true", nullable=False)


class DcaSignalState(TenantOwnedMixin, Base, TimestampMixin):
    """Ultimo veredicto DCA por ticker seguido (watchlist y/o cartera).

    Una fila por (tenant, simbolo). ``level`` usa los codigos del motor
    (4..1 compra, -1/-2 recorte). ``last_alerted_*`` es la memoria del aviso:
    el mismo nivel en el mismo mes nunca vuelve a avisar.
    """

    __tablename__ = "dca_signal_states"
    __table_args__ = (
        UniqueConstraint("tenant_id", "symbol", name="uq_dca_signal_state_tenant_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    level: Mapped[int] = mapped_column(Integer)
    previous_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20))
    period: Mapped[str] = mapped_column(String(7))
    signal_date: Mapped[_DateT] = mapped_column(Date)
    # SIEMPRE el cierre asentado: el precio actual nunca se guarda aqui.
    close: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    # "close": el nivel sale solo de cierres. "live": el nivel del periodo en
    # formacion se calculo con el precio actual descrito en live_*.
    close_kind: Mapped[str] = mapped_column(String(8), default="close", server_default="close")
    live_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    live_session: Mapped[str | None] = mapped_column(String(8), nullable=True)  # pre | regular | post
    live_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    level_prices: Mapped[dict] = mapped_column(JSON, default=dict)
    sources: Mapped[list[str]] = mapped_column(JSON, default=list)
    # "¿Cuantas veces estaba mas arriba?" (dca_signal_engine.hit_rates) de la
    # ultima evaluacion; NULL = aun sin calcular.
    hit_rates: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    params_version: Mapped[str] = mapped_column(String(40))
    last_alerted_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_alerted_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data_source: Mapped[str] = mapped_column(String(40))


class DcaEvaluationRun(TenantOwnedMixin, Base, TimestampMixin):
    """Una ejecucion de la evaluacion DCA (job diario o boton manual).

    Existe para que la UI distinga "nunca se ha ejecutado" de "la ultima
    ejecucion fallo": sin esta fila ambos casos salian como "Sin evaluar".
    Solo guarda el resumen que ya devuelve ``evaluate_watchlist``; no cambia
    como se calcula ningun nivel.
    """

    __tablename__ = "dca_evaluation_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    trigger: Mapped[str] = mapped_column(String(16))  # scheduler | manual
    status: Mapped[str] = mapped_column(String(16))  # running | ok | error
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tracked: Mapped[int] = mapped_column(Integer, default=0)
    evaluated: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    errors_count: Mapped[int] = mapped_column(Integer, default=0)
    alerted_count: Mapped[int] = mapped_column(Integer, default=0)
    # Simbolos omitidos/fallidos con su motivo (acotado), sin datos de usuario.
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    params_version: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ValuationLevelState(TenantOwnedMixin, Base, TimestampMixin):
    """Ultimo nivel por valoracion (margen de seguridad) por ticker seguido.

    Una fila por (tenant, simbolo). Es el estado que alimenta al esqueleto
    ``entry_level_alerts``: sin ella cada pasada avisaria del mismo nivel.
    ``level`` 1..4 es el del proveedor de valoracion (nunca el DCA: son dos
    proveedores distintos sobre la misma costura). ``margin`` es (V - P) / V
    en tanto por uno; ``fair_value`` el valor justo canonico que lo produjo.
    """

    __tablename__ = "valuation_level_states"
    __table_args__ = (
        UniqueConstraint("tenant_id", "symbol", name="uq_valuation_level_state_tenant_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    level: Mapped[int] = mapped_column(Integer)
    previous_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(20))  # provisional | confirmed
    period: Mapped[str] = mapped_column(String(7))  # YYYY-MM de la senal
    signal_date: Mapped[_DateT] = mapped_column(Date)
    # SIEMPRE el ultimo cierre asentado usado para el margen.
    close: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    fair_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    margin: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    fair_value_source: Mapped[str | None] = mapped_column(String(20), nullable=True)  # tesis | motor | ...
    params_version: Mapped[str] = mapped_column(String(40))
    last_alerted_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_alerted_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data_source: Mapped[str] = mapped_column(String(40))


class DcaAlertOverride(TenantOwnedMixin, Base, TimestampMixin):
    """Nivel minimo de aviso DCA por ticker (watchlist o cartera).

    Sin fila = se usa el global (DCA_ALERT_MIN_LEVEL). ``min_level`` 1-4 =
    nivel de compra minimo que avisa; 0 = avisos apagados para ese ticker.
    Tabla propia (y no columna en watch_items) para cubrir tambien los
    tickers que solo estan en cartera.
    """

    __tablename__ = "dca_alert_overrides"
    __table_args__ = (
        UniqueConstraint("tenant_id", "symbol", name="uq_dca_alert_override_tenant_symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(20), index=True)
    min_level: Mapped[int] = mapped_column(Integer)


class MigrationAddedColumn(Base):
    """Registro de que columna añadio que migracion a que tabla.

    Infraestructura de migraciones (la escribe 0132 y las futuras que la
    necesiten): el downgrade de cada revision borra SOLO las columnas que
    registro aqui, en vez de inferir propiedad. Vive en Base.metadata para
    que una base arrancada con ``create_all`` tenga exactamente el mismo
    esquema que una migrada por Alembic (ratchet de deriva de
    tests/test_alembic_chain.py); las migraciones la crean solo si falta y
    ninguna la borra en downgrade: es compartida entre revisiones.
    """

    __tablename__ = "migration_added_columns"

    revision: Mapped[str] = mapped_column(String(64), primary_key=True)
    table_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    column_name: Mapped[str] = mapped_column(String(128), primary_key=True)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EarningsDate(Base, TimestampMixin):
    """Fecha de resultados de un ticker (dato de mercado, no del tenant).

    ``confirmed`` es tri-estado: True = el proveedor la da por confirmada,
    False = el proveedor la marca estimada, None = la fuente no lo dice.
    ``session`` solo guarda la franja que publica la fuente (pre/after market);
    nunca una hora inventada. Las filas ``source='manual'`` las escribe una
    persona con enlace a la fuente y el refresco automatico no las toca.
    """

    __tablename__ = "earnings_dates"
    __table_args__ = (
        UniqueConstraint("ticker", "event_date", "source", name="uq_earnings_date_ticker_day_source"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20), index=True)
    event_date: Mapped[date] = mapped_column(Date, index=True)
    session: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fiscal_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confirmed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    source_label: Mapped[str] = mapped_column(String(160))
    source_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))


class CalendarFeedToken(TenantOwnedMixin, Base, TimestampMixin):
    """Token publico (solo su hash) de la suscripcion ICS del calendario de resultados.

    El token en claro se muestra una unica vez al crearlo; aqui solo vive el
    SHA-256. Revocar = ``revoked_at``. Una suscripcion activa por tenant: crear
    una nueva revoca la anterior.
    """

    __tablename__ = "calendar_feed_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    scope: Mapped[str] = mapped_column(String(20), default="followed")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThesisShareLink(TenantOwnedMixin, Base, TimestampMixin):
    """Enlace publico revocable a una tesis publicada.

    La URL es un secreto portador (256 bits) y solo se guarda su SHA-256. El
    token en claro se devuelve una vez al crearlo. No incluye cartera,
    watchlist, notas ni alertas: solo el documento publicado.
    """

    __tablename__ = "thesis_share_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FXRate(TenantOwnedMixin, Base, TimestampMixin):
    """Historical conversion where quote amount × rate = base amount."""

    __tablename__ = "fx_rates"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "base_currency",
            "quote_currency",
            "rate_date",
            name="uq_fx_rate_tenant_pair_date",
        ),
        Index("ix_fx_rates_base_quote_date", "base_currency", "quote_currency", "rate_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    base_currency: Mapped[str] = mapped_column(String(10), index=True)
    quote_currency: Mapped[str] = mapped_column(String(10), index=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(20, 10))
    rate_date: Mapped[date] = mapped_column(Date, index=True)
    source: Mapped[str] = mapped_column(String(80), default="manual")


class Company(Base, TimestampMixin):
    __tablename__ = "companies"
    __table_args__ = (
        # Baja probada del listado (0134): consulta barata en el refresco de
        # precios; parcial porque casi todas las filas son NULL.
        Index(
            "ix_companies_delisted_at",
            "delisted_at",
            postgresql_where=text("delisted_at IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    exchange: Mapped[str] = mapped_column(String(50))
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    sector: Mapped[str] = mapped_column(String(120), default="Unknown")
    industry: Mapped[str] = mapped_column(String(160), default="Unknown")
    cik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    ir_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    domicile_country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # ISIN del valor (12 caracteres), capturado del Flex XML de IBKR; lo
    # necesita el Modelo 720 y verifica el país emisor por prefijo.
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    # Baja del listado SOLO con evidencia primaria (comunicado del emisor o
    # de la bolsa; 0134). N sesiones sin barra NO son una baja: son ausencia
    # de datos (suspension, proveedor caido) y se derivan sin persistirse
    # (listing_delisting.listing_data_state). NULL = listado vivo.
    # Caso real: SES.TO, adquisicion cerrada por GFL el 1-sep-2026.
    delisted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Referencia de la evidencia primaria de la baja (o del relistado si se
    # limpio y se volvio a fijar). La escribe mark_delisted; nunca se borra
    # ningun otro dato de la empresa.
    listing_note: Mapped[str | None] = mapped_column(String(200), nullable=True)
    company_type: Mapped[str] = mapped_column(String(80))
    valuation_model: Mapped[str] = mapped_column(String(120))
    special_sources: Mapped[list[str]] = mapped_column(JSON, default=list)
    special_risks: Mapped[list[str]] = mapped_column(JSON, default=list)
    factor_tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Ultimo intento de enriquecimiento Finnhub (haya o no cambiado nada):
    # /companies/ensure no reintenta dentro del enfriamiento (antes llamaba
    # a Finnhub en cada ensure de una ficha con industria no mapeada,
    # indefinidamente). El barrido manual lo ignora y fuerza.
    enrichment_attempted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    positions: Mapped[list["Position"]] = relationship(back_populates="company")
    thesis_versions: Mapped[list["ThesisVersion"]] = relationship(back_populates="company")
    claims: Mapped[list["Claim"]] = relationship(back_populates="company")
    memory_items: Mapped[list["MemoryItem"]] = relationship(back_populates="company")
    transactions: Mapped[list["Transaction"]] = relationship("Transaction", foreign_keys="[Transaction.company_id]")


class Position(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "positions"
    __table_args__ = (
        Index("ix_positions_portfolio_company", "portfolio_id", "company_id"),
        # Sin CHECK de quantity >= 0 (0108 la puso y 0111 la retira): el dominio
        # admite cortos (quantity < 0) — tax_modelo720, historical_stress y
        # portfolio_reconstruction los modelan, y un import IBKR con corto
        # reventaba contra la restriccion.
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int | None] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=True, index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    average_cost: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    market_price: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    market_value: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    unrealized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    realized_pnl: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    base_currency: Mapped[str] = mapped_column(String(10), default="EUR")
    market_value_native: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    market_value_base: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    cost_basis_native: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    cost_basis_base: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    unrealized_pnl_base: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    realized_pnl_base: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 10), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="manual")
    as_of: Mapped[date] = mapped_column(Date, default=date.today)
    # Fecha del extracto del broker que fijo cantidad y coste. Distinta de as_of
    # (fecha de la cotizacion): un refresco de precios adelanta as_of sin tocar
    # el coste. NULL = filas anteriores a esta columna: la conciliacion usa as_of.
    statement_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    # Valoracion en suspenso (p. ej. tras un split aplicado sin precio post-split
    # verificado). NULL = sin suspension. Mientras haya motivo, market_price /
    # market_value / unrealized_* NO son una cotizacion: ningun refresco ni rebuild
    # los repone; solo release_valuation_hold con un precio verificado.
    valuation_hold_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    valuation_hold_effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    valuation_hold_since: Mapped[date | None] = mapped_column(Date, nullable=True)

    company: Mapped[Company] = relationship(back_populates="positions")
    portfolio: Mapped["Portfolio | None"] = relationship("Portfolio", back_populates="positions")


class CashBalance(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "cash_balances"

    id: Mapped[int] = mapped_column(primary_key=True)
    currency: Mapped[str] = mapped_column(String(10), index=True)
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    settled_cash: Mapped[Decimal] = mapped_column(Numeric(20, 2), default=0)
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(10, 6), default=0)
    source: Mapped[str] = mapped_column(String(80), default="manual")
    as_of: Mapped[date] = mapped_column(Date, default=date.today)


class ManualNetWorthItem(TenantOwnedMixin, Base, TimestampMixin):
    """Patrimonio fuera de la cartera declarado a mano por el usuario.

    Deuda, inmueble o cripto: ``amount`` es siempre la magnitud declarada
    (>= 0) en ``currency`` a fecha ``as_of``; el signo lo pone ``kind``
    (la deuda resta). Nada de esto esta verificado ni valorado en vivo:
    ``source`` es siempre "manual" y la UI lo declara tal cual. No entra
    en el valor, la rentabilidad ni el riesgo de la cartera de valores.
    """

    __tablename__ = "manual_net_worth_items"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('debt', 'real_estate', 'crypto')",
            name="ck_manual_net_worth_kind",
        ),
        CheckConstraint("amount >= 0", name="ck_manual_net_worth_amount_non_negative"),
        CheckConstraint(
            "quantity IS NULL OR quantity > 0",
            name="ck_manual_net_worth_quantity_positive",
        ),
        Index("ix_manual_net_worth_tenant_kind", "tenant_id", "kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    label: Mapped[str] = mapped_column(String(120))
    currency: Mapped[str] = mapped_column(String(10), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    # Solo cripto: cantidad y simbolo declarados. El importe sigue siendo el
    # valor declarado a ``as_of``, no cantidad x precio en vivo.
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(28, 10), nullable=True)
    symbol: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="manual")
    as_of: Mapped[date] = mapped_column(Date, default=date.today)


class Transaction(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_id", name="uq_transaction_tenant_external"),
        Index("ix_transactions_portfolio_trade_date", "portfolio_id", "trade_date"),
        Index("ix_transactions_company_action", "company_id", "action"),
        CheckConstraint("quantity >= 0", name="ck_transactions_quantity_non_negative"),
        # El signo solo es ilegal en las patas de compraventa: las filas de caja
        # (withholding/fee/interest/cash_misc) llevan la direccion en el signo
        # (IBKR Flex trae la retencion con importe NEGATIVO; ver
        # test_xirr_withholding_and_fee_negative_amounts_are_outflows).
        CheckConstraint(
            "price >= 0 OR action NOT IN ('buy', 'sell')",
            name="ck_transactions_price_non_negative",
        ),
        CheckConstraint("fees >= 0", name="ck_transactions_fees_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int | None] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=True, index=True
    )
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    action: Mapped[str] = mapped_column(String(40))
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    price: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    # 4 decimales: IBKR cobra fracciones de céntimo (0,355 USD); con 2 se redondeaban.
    fees: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=0)
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    # Una venta manual suma su neto a la caja en la misma transacción. Se
    # persiste para poder revertir el crédito al editar o borrar la venta.
    credit_cash: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    raw_payload: Mapped[dict] = mapped_column(JSON, default=dict)

    company: Mapped["Company"] = relationship("Company", foreign_keys=[company_id], overlaps="transactions")
    portfolio: Mapped["Portfolio | None"] = relationship("Portfolio", back_populates="transactions")


class IbkrRawRow(TenantOwnedMixin, Base, TimestampMixin):
    """Fila cruda de un Flex de IBKR, con TODOS sus atributos, se use o no todavia.

    Un valor corregido es una fila nueva (hash distinto); nada se sobrescribe.
    """

    __tablename__ = "ibkr_raw_rows"
    __table_args__ = (
        UniqueConstraint("tenant_id", "row_hash", name="uq_ibkr_raw_row_tenant_hash"),
        Index("ix_ibkr_raw_rows_section", "section"),
        Index("ix_ibkr_raw_rows_snapshot", "tenant_id", "report_date", "symbol"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    section: Mapped[str] = mapped_column(String(80))
    path: Mapped[str] = mapped_column(String(200))
    row_hash: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # Copias indexadas de payload (symbol, reportDate/asOfDate) para leer solo
    # el extracto del dia de cada posicion; el payload sigue intacto.
    symbol: Mapped[str | None] = mapped_column(String(64), nullable=True)
    report_date: Mapped[date | None] = mapped_column(Date, nullable=True)


def ibkr_raw_row_keys(payload: dict | None) -> tuple[str | None, date | None]:
    """(symbol, fecha de informe) de una fila cruda, con el mismo parseo que la
    conciliacion de costes; lo que no se puede leer queda en None."""
    payload = payload or {}
    symbol = payload.get("symbol")
    symbol = symbol if isinstance(symbol, str) and 0 < len(symbol) <= 64 else None
    day = str(payload.get("reportDate") or payload.get("asOfDate") or "").split(";", 1)[0]
    try:
        report_date = datetime.strptime(day.replace("-", ""), "%Y%m%d").date()
    except ValueError:
        report_date = None
    return symbol, report_date


@event.listens_for(IbkrRawRow, "before_insert")
def _fill_ibkr_raw_row_keys(_mapper, _connection, row: IbkrRawRow) -> None:
    symbol, report_date = ibkr_raw_row_keys(row.payload)
    if row.symbol is None:
        row.symbol = symbol
    if row.report_date is None:
        row.report_date = report_date


class FxConversion(TenantOwnedMixin, Base, TimestampMixin):
    """Cambio de divisa real (Flex Trades con assetCategory CASH, p. ej. EUR.USD).

    No es una compra de valores: no entra en el FIFO de acciones. Alimenta el
    libro de divisas (``currency_ledger``). Importes siempre positivos.
    """

    __tablename__ = "fx_conversions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "external_id", name="uq_fx_conversion_tenant_external"),
        Index("ix_fx_conversions_trade_date", "trade_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date)
    disposed_currency: Mapped[str] = mapped_column(String(10))
    disposed_amount: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    acquired_currency: Mapped[str] = mapped_column(String(10))
    acquired_amount: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    raw_payload: Mapped[dict] = mapped_column(JSON, default=dict)


class PortfolioDailySnapshot(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "portfolio_daily_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "portfolio_id",
            "snapshot_date",
            name="uq_portfolio_daily_snapshot_tenant_date",
        ),
        Index("ix_portfolio_snapshots_portfolio_date", "portfolio_id", "snapshot_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    base_currency: Mapped[str] = mapped_column(String(10))
    positions_value_base: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    cash_value_base: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    total_value_base: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    net_external_flow_base: Mapped[Decimal] = mapped_column(
        Numeric(24, 6), default=Decimal("0")
    )
    daily_return: Mapped[Decimal | None] = mapped_column(Numeric(18, 10), nullable=True)
    cumulative_twr: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 10), nullable=True
    )
    pricing_coverage: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), default=Decimal("0")
    )
    source: Mapped[str] = mapped_column(String(80), default="market_refresh")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    portfolio: Mapped["Portfolio"] = relationship("Portfolio", back_populates="daily_snapshots")


class PositionDailySnapshot(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "position_daily_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "portfolio_snapshot_id",
            "company_id",
            name="uq_position_daily_snapshot_company",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_daily_snapshots.id", ondelete="CASCADE"), index=True
    )
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    quantity: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    market_price_native: Mapped[Decimal] = mapped_column(Numeric(20, 6))
    currency: Mapped[str] = mapped_column(String(10))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 10), nullable=True)
    market_value_native: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    market_value_base: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 6), nullable=True
    )
    weight: Mapped[Decimal | None] = mapped_column(Numeric(18, 10), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="market_refresh")


class CashDailySnapshot(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "cash_daily_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "portfolio_snapshot_id",
            "currency",
            name="uq_cash_daily_snapshot_currency",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("portfolio_daily_snapshots.id", ondelete="CASCADE"), index=True
    )
    portfolio_id: Mapped[int] = mapped_column(ForeignKey("portfolios.id", ondelete="CASCADE"), index=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    currency: Mapped[str] = mapped_column(String(10), index=True)
    balance_native: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    fx_rate: Mapped[Decimal | None] = mapped_column(Numeric(20, 10), nullable=True)
    balance_base: Mapped[Decimal | None] = mapped_column(Numeric(24, 6), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="market_refresh")


class InsiderFiling(TenantOwnedMixin, Base, TimestampMixin):
    """Persisted SEC Form 4/4-A filing envelope (provenance, never overwritten).

    One row per accession number. Amendments (4/A) get their own immutable
    row; they never mutate the filing they amend.
    """

    __tablename__ = "insider_filings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "accession_number", name="uq_insider_filings_tenant_accession"),
        Index("ix_insider_filings_issuer", "issuer_cik"),
        # /api/insider/filings lista y cuenta por issuer_ticker ordenando por
        # filing_date DESC; sin este indice era Seq Scan por peticion.
        Index(
            "ix_insider_filings_tenant_ticker_date",
            "tenant_id",
            "issuer_ticker",
            "filing_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    accession_number: Mapped[str] = mapped_column(String(40))
    form: Mapped[str] = mapped_column(String(10))
    is_amendment: Mapped[bool] = mapped_column(Boolean, default=False)
    amends_accession: Mapped[str | None] = mapped_column(String(40), nullable=True)
    issuer_cik: Mapped[str] = mapped_column(String(20))
    issuer_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    issuer_name: Mapped[str | None] = mapped_column(String(250), nullable=True)
    filing_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    report_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    period_of_report: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    index_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="parsed")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)

    transactions: Mapped[list["InsiderTransaction"]] = relationship(back_populates="filing")


class InsiderTransaction(TenantOwnedMixin, Base, TimestampMixin):
    """One persisted Form 4 transaction row, keyed by a stable fingerprint.

    The fingerprint (accession + row ordinal + raw fields) makes re-ingestion
    idempotent: the same SEC row is never stored twice, and an amendment adds
    new rows instead of mutating the original ones.
    """

    __tablename__ = "insider_transactions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_insider_transactions_tenant_fingerprint"),
        Index("ix_insider_transactions_filing", "filing_id"),
        Index("ix_insider_transactions_ticker_date", "issuer_ticker", "tx_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    filing_id: Mapped[int] = mapped_column(ForeignKey("insider_filings.id", ondelete="CASCADE"))
    accession_number: Mapped[str] = mapped_column(String(40))
    form: Mapped[str] = mapped_column(String(10))
    issuer_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    insider: Mapped[str | None] = mapped_column(String(500), nullable=True)
    insider_cik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    role: Mapped[str | None] = mapped_column(String(300), nullable=True)
    officer_title: Mapped[str | None] = mapped_column(String(300), nullable=True)
    multi_reporter: Mapped[bool] = mapped_column(Boolean, default=False)
    attribution: Mapped[str | None] = mapped_column(String(30), nullable=True)
    code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    acquired_disposed: Mapped[str | None] = mapped_column(String(5), nullable=True)
    shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    tx_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_derivative: Mapped[bool] = mapped_column(Boolean, default=False)
    rule_10b5_1: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    data_quality: Mapped[dict] = mapped_column(JSON, default=dict)

    filing: Mapped["InsiderFiling"] = relationship(back_populates="transactions")


class Schedule13DGFiling(TenantOwnedMixin, Base, TimestampMixin):
    """Persisted SC 13D/13G filing (titular >5%), fuente primaria de propiedad.

    One immutable row per accession number (tenant-scoped), igual que
    ``InsiderFiling``: las enmiendas (…/A) crean su propia fila y nunca
    sobrescriben el filing que corrigen. Los campos que el parser no pudo
    leer quedan NULL: la UI muestra N/D, nunca una cifra inventada.
    """

    __tablename__ = "schedule_13dg_filings"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "accession_number", name="uq_schedule13dg_tenant_accession"
        ),
        Index("ix_schedule13dg_issuer", "issuer_cik"),
        Index("ix_schedule13dg_ticker", "issuer_ticker"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    accession_number: Mapped[str] = mapped_column(String(40))
    form: Mapped[str] = mapped_column(String(30))
    is_amendment: Mapped[bool] = mapped_column(Boolean, default=False)
    issuer_cik: Mapped[str] = mapped_column(String(20))
    issuer_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    issuer_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    filer_cik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    holder_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    aggregate_shares: Mapped[float | None] = mapped_column(Float, nullable=True)
    percent_of_class: Mapped[float | None] = mapped_column(Float, nullable=True)
    sole_voting_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    shared_voting_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    sole_dispositive_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    shared_dispositive_power: Mapped[float | None] = mapped_column(Float, nullable=True)
    holders: Mapped[list] = mapped_column(JSON, default=list)
    securities_class_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    snapshot_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    filing_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    report_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    signature_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    index_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="parsed")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class Form144Notice(TenantOwnedMixin, Base, TimestampMixin):
    """Aviso SEC Form 144 de venta PROPUESTA (Rule 144), fuente primaria.

    Una fila inmutable por (tenant, accession), igual que ``InsiderFiling``:
    las enmiendas (144/A) crean su propia fila y nunca sobrescriben el aviso
    que corrigen. Un Form 144 es un AVISO de venta propuesta, NO una venta
    ejecutada: nunca se agrega a las operaciones P/S del feed insider ni a
    totales de venta. ``approx_sale_date`` es la fecha aproximada declarada
    por el filer, no una fecha confirmada. Los campos que el parser no pudo
    leer quedan NULL: la UI muestra N/D, nunca una cifra inventada.
    """

    __tablename__ = "form144_notices"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "accession_number", name="uq_form144_tenant_accession"
        ),
        Index("ix_form144_issuer", "issuer_cik"),
        # El feed insider lista por tenant+ticker ordenando por filing_date.
        Index(
            "ix_form144_tenant_ticker_date",
            "tenant_id",
            "issuer_ticker",
            "filing_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    accession_number: Mapped[str] = mapped_column(String(40))
    form: Mapped[str] = mapped_column(String(10))
    is_amendment: Mapped[bool] = mapped_column(Boolean, default=False)
    issuer_cik: Mapped[str] = mapped_column(String(20))
    issuer_ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    issuer_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    seller_cik: Mapped[str | None] = mapped_column(String(20), nullable=True)
    seller_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Relacion(es) declarada(s) con el emisor: ["Director"], ["Officer"], ...
    relationships: Mapped[list] = mapped_column(JSON, default=list)
    broker_name: Mapped[str | None] = mapped_column(String(300), nullable=True)
    securities_class_title: Mapped[str | None] = mapped_column(String(160), nullable=True)
    # Totales derivados de los bloques securitiesInformation: NULL si falta
    # cualquier bloque (un subtotal no se publica como total).
    shares_to_sell: Mapped[float | None] = mapped_column(Float, nullable=True)
    aggregate_market_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    shares_outstanding: Mapped[float | None] = mapped_column(Float, nullable=True)
    approx_sale_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(60), nullable=True)
    # Detalle completo declarado: bloques securitiesInformation,
    # adquisiciones (como obtuvo los titulos) y ventas de los ultimos 3 meses.
    securities: Mapped[list] = mapped_column(JSON, default=list)
    acquisitions: Mapped[list] = mapped_column(JSON, default=list)
    sales_past_3m: Mapped[list] = mapped_column(JSON, default=list)
    nothing_to_report_past_3m: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notice_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Fechas de adopcion de planes 10b5-1 declaradas en la firma del aviso.
    plan_adoption_dates: Mapped[list] = mapped_column(JSON, default=list)
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    filing_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    index_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    raw_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    parser_version: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="parsed")
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class MigrationTableProvenance(Base):
    """Marca create/adopt de migraciones con adopcion de tablas pre-creadas.

    La escribe el upgrade de las migraciones con adopcion (0137 es la
    primera) para que su downgrade sea no destructivo: solo retira la tabla
    cuando consta que la migracion la creo. Debe estar en Base.metadata:
    fuera de el, compare_metadata la proponia como remove_table (deriva).
    """

    __tablename__ = "migration_table_provenance"

    revision: Mapped[str] = mapped_column(String(40), primary_key=True)
    table_name: Mapped[str] = mapped_column(String(120), primary_key=True)
    mode: Mapped[str] = mapped_column(String(10), nullable=False)


class Document(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_company_id", "company_id"),
        # Migracion 0152: conteos de snapshots (tenant, empresa) sin leer otros tenants.
        Index("ix_documents_tenant_company", "tenant_id", "company_id"),
        # 0122: barrido perezoso (skip scan) del panel data-health.
        Index(
            "ix_docs_health_src_cid",
            "tenant_id", "source_type", "company_id",
            postgresql_where=text("source_type NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0122: barrido perezoso (skip scan) del panel data-health.
        Index(
            "ix_docs_health_src_upd",
            "tenant_id", "source_type", "updated_at",
            postgresql_where=text("source_type NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0131: dedup del camino caliente de ingesta (URL exacta pre-descarga
        # y archive_url); sin el, cada process_document hacia seq scan.
        Index(
            "ix_documents_tenant_source_url",
            "tenant_id", "source_url",
            postgresql_where=text("source_url IS NOT NULL"),
        ),
        # 0131: dedup por contenido (company_id, checksum) de ingest_bytes.
        Index(
            "ix_documents_company_checksum",
            "company_id", "checksum",
            postgresql_where=text("checksum IS NOT NULL"),
        ),
        # 0150: backfill_document_kpis (cada 5 min por tenant) busca los pocos
        # documentos con metadata->'kpi_deferred'; sin indice detosteaba la
        # metadata de ~42k filas por tenant. Mismo predicado que la migracion.
        Index(
            "ix_documents_kpi_deferred",
            "tenant_id", "created_at",
            postgresql_where=text("CAST(metadata ->> 'kpi_deferred' AS VARCHAR) IS NOT NULL"),
        ),
        # Migracion 0151: SubPlan NOT IN del donante de hechos (shared_public_fundamentals).
        Index(
            "ix_documents_private",
            "id",
            postgresql_where=text(
                "retention_tombstoned_at IS NOT NULL OR lower(source_type) IN ("
                "'chat', 'dummy', 'external_thesis', 'inferred', 'manual', 'manual_transcript', "
                "'manual_upload', 'own_thesis', 'personal_note', 'placeholder', 'seed', 'test', 'user')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(400))
    source_type: Mapped[str] = mapped_column(String(80), index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # Retencion: fecha en que se borro el original y los chunks y la fila
    # quedo como tombstone auditable. NULL = documento vivo. Se indexa para
    # que la purga no vuelva a examinar tombstones en cada corrida.
    retention_tombstoned_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    @validates("title")
    def _clip_title(self, _key: str, value: str | None) -> str:
        """La columna es VARCHAR(400): un titular de noticia mas largo

        tumbaba el INSERT entero (HON/INSG, 3-dic-2026: StringDataRightTruncation)
        y dejaba la sesion en PendingRollback. Se recorta en la frontera del
        modelo, para todas las rutas de ingesta, con elipsis visible.
        """
        text = str(value or "")
        return text if len(text) <= 400 else text[:399] + "…"

    chunks: Mapped[list["DocumentChunk"]] = relationship(back_populates="document")


class DocumentChunk(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "document_chunks"
    __table_args__ = (
        Index("ix_document_chunks_doc_idx", "document_id", "chunk_index"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(
        ForeignKey("documents.id", ondelete="CASCADE"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    qdrant_point_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    document: Mapped[Document] = relationship(back_populates="chunks")


class PrimarySourceRecord(TenantOwnedMixin, Base, TimestampMixin):
    """Tenant-bound news-to-official-document link, versioned by URL and bytes."""

    __tablename__ = "primary_source_records"
    __table_args__ = (
        UniqueConstraint("tenant_id", "news_event_id", "final_url", "checksum",
                         name="uq_primary_source_event_url_hash"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    news_event_id: Mapped[int] = mapped_column(ForeignKey("news_events.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    requested_url: Mapped[str] = mapped_column(String(2000))
    final_url: Mapped[str] = mapped_column(String(2000))
    checksum: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reference_kind: Mapped[str] = mapped_column(String(80))


class AlertAnalysis(TenantOwnedMixin, Base, TimestampMixin):
    """Immutable result versions per alert; status moves pending to a final state."""

    __tablename__ = "alert_analyses"
    __table_args__ = (
        UniqueConstraint("tenant_id", "alert_id", "version", name="uq_alert_analysis_version"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(ForeignKey("research_alerts.id", ondelete="CASCADE"), index=True)
    news_event_id: Mapped[int] = mapped_column(ForeignKey("news_events.id"), index=True)
    version: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(40))
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class ITUNotice(TenantOwnedMixin, Base, TimestampMixin):
    """Unassigned official registry candidate, never a company mapping by name."""

    __tablename__ = "itu_notices"
    __table_args__ = (
        UniqueConstraint("tenant_id", "submission_id", name="uq_itu_notice_submission"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    submission_id: Mapped[str] = mapped_column(String(20))
    reference: Mapped[str] = mapped_column(String(40))
    notice_id: Mapped[str] = mapped_column(String(40))
    satellite_name: Mapped[str] = mapped_column(String(500))
    br_registry_date: Mapped[str] = mapped_column(String(20))
    submission_type: Mapped[str] = mapped_column(String(120))
    act_code: Mapped[str] = mapped_column(String(10))
    detail_url: Mapped[str] = mapped_column(String(1000))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class FinancialFact(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "financial_facts"
    __table_args__ = (
        Index("ix_financial_facts_company_metric_year", "company_id", "metric", "fiscal_year"),
        # 0138: general snapshot counts by tenant and company.
        Index("ix_facts_tenant_company_count", "tenant_id", "company_id"),
        # 0122: barrido perezoso (skip scan) del panel data-health / metric-coverage.
        Index(
            "ix_facts_health_src_cid",
            "tenant_id", "source_type", "company_id",
            postgresql_where=text("is_reported AND source_type NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0122: barrido perezoso (skip scan) del panel data-health / metric-coverage.
        Index(
            "ix_facts_health_src_upd",
            "tenant_id", "source_type", "updated_at",
            postgresql_where=text("is_reported AND source_type NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0122: barrido perezoso (skip scan) del panel data-health / metric-coverage.
        Index(
            "ix_facts_tenant_metric",
            "tenant_id", "metric"
        ),
        # 0171: ventana ultimo-hecho por (empresa, metrica) del funnel
        # (_annual_fact_rows), Joyas (_latest_fcf_and_shares) y screener
        # (_facts_by_company): 43 s por corrida sin indice que cubra
        # (metric, company, fiscal_year, created_at). Mismo orden que la
        # migracion 0171 para que el rachet de deriva no crezca.
        Index(
            "ix_facts_tenant_metric_company_fy_created",
            "tenant_id", "metric", "company_id",
            text("fiscal_year DESC"), text("created_at DESC"),
        ),
        # 0155: max(updated_at) por empresa (frescura de tesis, context_read del screener).
        Index("ix_facts_tenant_company_upd", "tenant_id", "company_id", text("updated_at DESC")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    metric: Mapped[str] = mapped_column(String(120), index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    unit: Mapped[str] = mapped_column(String(40), default="USD")
    period: Mapped[str] = mapped_column(String(40))
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fiscal_quarter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_type: Mapped[str] = mapped_column(String(80), default="seed")
    is_reported: Mapped[bool] = mapped_column(Boolean, default=True)
    is_adjusted: Mapped[bool] = mapped_column(Boolean, default=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.80"))
    # Filing SEC (accn) del que salio el hecho reportado: la ingesta lo conoce
    # al anclar cada fila a su filing y lo persiste para que la procedencia
    # OFICIAL sea auditable por accession. NULL en derivadas y no-SEC.
    accession_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    # Fecha en que se PUBLICO el filing del que sale la cifra guardada (campo
    # `filed` de SEC companyfacts). Es el eje "cuando lo supo el mercado": una
    # cifra del FY2019 reexpresada en un 10-K de 2021 no era conocible en 2020.
    # La ingesta guarda la ultima cifra (reexpresada) con SU fecha de filing;
    # la primera version publicada no se conserva. NULL en no-SEC, en filas
    # anteriores a la migracion 0082 y en derivadas sin entradas fechadas.
    filed: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Procedencia del dato: el documento (filing SEC/ESEF, pagina del proveedor)
    # del que salio la cifra. La carga eager se pide SOLO en el endpoint de
    # facts (selectinload alli); el resto de consultas masivas (screener,
    # valuation) no arrastra el join.
    source: Mapped["Document | None"] = relationship(foreign_keys=[source_id])

    @property
    def source_url(self) -> str | None:
        from app.core.source_urls import linkable_source_url

        if self.source is None:
            return None
        # A merged ESEF snapshot lists candidate filings, not the exact source
        # for this concept/unit/period/dimensions. Never infer it from dates.
        return linkable_source_url(self.source.source_url)

    @property
    def source_title(self) -> str | None:
        return self.source.title if self.source is not None else None

    @property
    def source_published_at(self) -> datetime | None:
        return self.source.published_at if self.source is not None else None


class CompanyKPI(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "company_kpis"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "metric_key", name="uq_company_kpi_metric"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    metric_key: Mapped[str] = mapped_column(String(120), index=True)
    display_name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    canonical_unit: Mapped[str] = mapped_column(String(40), default="unknown")
    period_type: Mapped[str] = mapped_column(String(40), default="annual_or_quarterly")
    driver_type: Mapped[str] = mapped_column(String(60), default="kpi")
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    registry_version: Mapped[str] = mapped_column(String(80), default="framework-v1")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class KPIExtractionCandidate(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "kpi_extraction_candidates"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "document_id",
            "document_chunk_id",
            "metric_key",
            "period",
            "raw_value",
            name="uq_kpi_candidate_observation",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    company_kpi_id: Mapped[int] = mapped_column(ForeignKey("company_kpis.id"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"), index=True)
    document_chunk_id: Mapped[int] = mapped_column(ForeignKey("document_chunks.id"), index=True)
    metric_key: Mapped[str] = mapped_column(String(120), index=True)
    raw_label: Mapped[str] = mapped_column(String(240))
    raw_value: Mapped[str] = mapped_column(String(160))
    raw_unit: Mapped[str] = mapped_column(String(80), default="unknown")
    normalized_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    canonical_unit: Mapped[str] = mapped_column(String(40), default="unknown")
    period: Mapped[str] = mapped_column(String(40), index=True)
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    fiscal_quarter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source_locator: Mapped[dict] = mapped_column(JSON, default=dict)
    reconciliation_status: Mapped[str] = mapped_column(String(60), default="pending")
    status: Mapped[str] = mapped_column(String(40), default="pending_approval", index=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.50"))
    extraction_model: Mapped[str] = mapped_column(String(160), default="unknown")
    prompt_version: Mapped[str] = mapped_column(String(120), default="kpi-extraction-v1")
    approved_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    canonical_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class _DescNullsLast(TextClause):
    """'col DESC NULLS LAST' en Postgres; 'col DESC' en sqlite.

    sqlite no acepta NULLS LAST dentro de CREATE INDEX ("unsupported use"),
    asi que la variante sqlite lo omite: mismo orden de filas no nulas,
    que es lo unico que recorren las consultas. El texto base es el DDL
    fiel de Postgres para que el rachet de deriva (compare_metadata contra
    la BD reflejada) coincida.
    """

    def __init__(self, columna: str) -> None:
        super().__init__(f"{columna} DESC NULLS LAST")
        self.columna = columna


@compiles(_DescNullsLast, "sqlite")
def _desc_nulls_last_sqlite(element, compiler, **kw):  # noqa: ANN001, ANN202, ARG001
    return f"{element.columna} DESC"


class CalculatedMetric(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "calculated_metrics"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "company_id",
            "metric",
            "period",
            "definition_version",
            name="uq_calculated_metric_definition_period",
        ),
        Index("ix_calculated_metrics_company_metric", "company_id", "metric"),
        # 0173 (A22): salto por metrica de la busqueda universal sin filtrar
        # por status; el parcial de abajo no puede servir ese recorrido.
        Index("ix_calc_metrics_tenant_metric", "tenant_id", "metric"),
        # metric-coverage (0119): distinct metric filtrado por status/value.
        Index(
            "ix_calc_metrics_tenant_metric_ok",
            "tenant_id",
            "metric",
            postgresql_where=text("status = 'ok' AND value IS NOT NULL"),
        ),
        # 0120: la ventana row_number del screener (particion company+metric,
        # orden fiscal_year DESC NULLS LAST, id DESC) la recorre sin sort.
        # Variante por dialecto como la propia migracion 0120: el texto del
        # modelo es el DDL fiel de PG (lo que compara el rachet de deriva
        # contra la BD reflejada) y sqlite emite la misma columna sin NULLS
        # LAST, que no acepta en CREATE INDEX.
        Index(
            "ix_calc_metrics_screener_window",
            "tenant_id",
            "company_id",
            "metric",
            _DescNullsLast("fiscal_year"),
            text("id DESC"),
            postgresql_where=text("status = 'ok' AND value IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    metric: Mapped[str] = mapped_column(String(120), index=True)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    unit: Mapped[str] = mapped_column(String(40), default="decimal")
    period: Mapped[str] = mapped_column(String(40), index=True)
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fiscal_quarter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="ok")
    definition_version: Mapped[str] = mapped_column(String(80), default="v1")
    formula: Mapped[str] = mapped_column(Text)
    numerator: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    denominator: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    source_fact_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    calculation_trace: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.70"))


class FinancialStatement(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "financial_statements"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    statement_type: Mapped[str] = mapped_column(String(40))
    period: Mapped[str] = mapped_column(String(40))
    fiscal_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fiscal_quarter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    facts: Mapped[dict] = mapped_column(JSON, default=dict)


class MarketObservation(Base, TimestampMixin):
    """Public observation with immutable source/date/vintage."""

    __tablename__ = "market_observations"
    __table_args__ = (
        UniqueConstraint(
            "metric_key",
            "geography",
            "observation_date",
            "source",
            "vintage",
            name="uq_market_observation_vintage",
        ),
        Index("ix_market_observations_metric_date", "metric_key", "observation_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    metric_key: Mapped[str] = mapped_column(String(120))
    geography: Mapped[str] = mapped_column(String(80))
    observation_date: Mapped[date] = mapped_column(Date)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    unit: Mapped[str] = mapped_column(String(80))
    source: Mapped[str] = mapped_column(String(80))
    source_url: Mapped[str] = mapped_column(String(1000))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    vintage: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(40))


class MarketRegimeSnapshot(Base, TimestampMixin):
    __tablename__ = "market_regime_snapshots"
    __table_args__ = (
        UniqueConstraint("snapshot_date", "model_version", "input_hash", name="uq_market_regime_inputs"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_date: Mapped[date] = mapped_column(Date, index=True)
    model_version: Mapped[str] = mapped_column(String(120))
    input_hash: Mapped[str] = mapped_column(String(64))
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    probabilities: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    coverage: Mapped[str] = mapped_column(String(40))
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PortfolioMoveDigest(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "portfolio_move_digests"
    __table_args__ = (
        UniqueConstraint("tenant_id", "digest_date", "version", "input_hash", name="uq_portfolio_move_digest_version"),
        Index("ix_portfolio_move_digests_tenant_date", "tenant_id", "digest_date"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    digest_date: Mapped[date] = mapped_column(Date, index=True)
    version: Mapped[str] = mapped_column(String(80))
    input_hash: Mapped[str] = mapped_column(String(64))
    items: Mapped[list[dict]] = mapped_column(JSON, default=list)
    coverage: Mapped[str] = mapped_column(String(40))
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketPrice(Base, TimestampMixin):
    __tablename__ = "market_prices"
    __table_args__ = (
        UniqueConstraint("company_id", "date", name="uq_market_price_company_date"),
        # data-health (0119): group by source con close > 0 era Seq Scan con
        # spill; market_prices es global, sin ix_tenant_id de 0117.
        Index(
            "ix_market_prices_source_cov",
            "source",
            "company_id",
            "updated_at",
            postgresql_where=text("close > 0"),
        ),
        # 0122: max(updated_at) por fuente en una sonda hacia atras.
        Index(
            "ix_prices_source_upd",
            "source",
            "updated_at",
            postgresql_where=text("close > 0"),
        ),
        CheckConstraint("close >= 0", name="ck_market_prices_close_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    date: Mapped[_DateT] = mapped_column(Date, index=True)
    open: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    high: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    low: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    close: Mapped[Decimal] = mapped_column(Numeric(20, 6), default=0)
    # NULL = la fuente dio un spot, no una serie ajustada por splits/dividendos.
    # Copiar close afirmaria un ajuste nunca realizado y un 0 fabricado hundia
    # a cero los retornos compuestos; los consumidores tratan falsy como
    # "sin dato ajustado" y lo saltan.
    adj_close: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    # NULL = la fuente no da el volumen (spot sin dato); un 0 fabricado
    # coronaba al ticker como el menos activo con un dato inexistente.
    # BIGINT: sesiones con volumen > 2^31 son datos reales de la fuente
    # (backfill 0139); INTEGER abortaba el INSERT.
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Exact unit supplied by the provider: GBP != GBp/GBX. NULL is legacy
    # or an upstream response without a verifiable quote unit, never guessed.
    quote_currency: Mapped[str | None] = mapped_column(String(12), nullable=True)
    source: Mapped[str] = mapped_column(String(80), default="seed")


_FROM_SPEC_TOKEN = object()


class FactAnchor(TenantOwnedMixin, Base, TimestampMixin):
    """Dato extraido anclado a la frase exacta del filing (provenance a nivel dato).

    Persistencia verificada: la UNICA via de creacion es `from_spec`, que
    re-verifica el spec contra el body original justo antes de persistir; el
    constructor directo esta bloqueado. Append-only: eventos ORM bloquean
    UPDATE/DELETE por fila y DML masivo del ORM (update()/delete() en lote);
    si el dato se re-extrae, se inserta otra fila y la anterior queda como
    historico. Limites declarados: (1) SQL crudo Core sobre la conexion,
    fuera de la sesion ORM, no pasa por esas guardias; (2) INFERIDO exige
    derivacion no vacia, pero no prueba el calculo (trazabilidad, no
    validacion del metodo); (3) codigo hostil ejecutandose dentro del proceso
    puede manipular atributos privados o guards - estas defensas cubren la
    API normal, no un adversario con ejecucion arbitraria.
    """

    __tablename__ = "fact_anchors"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "accession_number",
            "filename",
            "field",
            "quote_offset",
            "body_sha256",
            name="uq_fact_anchors_tenant_point",
        ),
        Index("ix_fact_anchors_company", "company_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    accession_number: Mapped[str] = mapped_column(String(40), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    body_sha256: Mapped[str] = mapped_column(String(64))
    field: Mapped[str] = mapped_column(String(80))
    value_text: Mapped[str] = mapped_column(String(2000))
    label: Mapped[str] = mapped_column(String(10))
    quote: Mapped[str] = mapped_column(Text)
    quote_offset: Mapped[int] = mapped_column(Integer)
    item: Mapped[str | None] = mapped_column(String(40), nullable=True)
    extractor: Mapped[str] = mapped_column(String(120))
    derivation: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True
    )

    def __init__(self, *_args: object, _token: object = None, **kwargs: object) -> None:
        # Cerrado a cal y canto: la unica construccion valida pasa por
        # from_spec, que es quien verifica. SQLAlchemy no llama a __init__
        # al cargar filas, asi que la lectura no se ve afectada.
        from app.services.fact_anchor import FactAnchorError

        if _token is not _FROM_SPEC_TOKEN:
            raise FactAnchorError(
                "FactAnchor solo se crea con FactAnchor.from_spec(spec, body=...): "
                "el constructor directo no esta verificado"
            )
        super().__init__(**kwargs)

    @classmethod
    def from_spec(
        cls,
        spec: "FactAnchorSpec",
        *,
        body: str,
        tenant_id: int | None,
        company_id: int | None = None,
    ) -> "FactAnchor":
        """Unica via verificada de persistir un ancla.

        Re-verifica el spec contra el body ORIGINAL en el momento de
        persistir: un spec manipulado (dataclasses.replace o construido a
        mano) que no ancla el valor en el filing no llega a la base de datos.
        """
        from app.services.fact_anchor import FactAnchorError, verify_anchor

        if not verify_anchor(body, spec):
            raise FactAnchorError(
                "el spec no verifica contra el body del filing: no se persiste"
            )
        anchor = cls(
            _token=_FROM_SPEC_TOKEN,
            tenant_id=tenant_id,
            company_id=company_id,
            accession_number=spec.accession,
            filename=spec.filename,
            body_sha256=spec.body_sha256,
            field=spec.field,
            value_text=spec.value_text,
            label=spec.label,
            quote=spec.quote,
            quote_offset=spec.quote_offset,
            item=spec.item,
            extractor=spec.extractor,
            derivation=spec.derivation,
        )
        # El body verificado queda retenido en memoria (transitorio, nunca se
        # persiste): before_insert re-verifica la fila ACTUAL contra el con
        # verify_anchor. Una huella recalculable de la propia fila no vale:
        # la misma instancia podria rehacerla tras mutarla.
        anchor._verified_body = body
        return anchor


@event.listens_for(FactAnchor, "before_update", propagate=True)
def _fact_anchor_no_update(mapper, connection, target):  # noqa: ANN001, ANN202
    from app.services.fact_anchor import FactAnchorError

    raise FactAnchorError("fact_anchors es append-only: UPDATE prohibido")


@event.listens_for(FactAnchor, "before_delete", propagate=True)
def _fact_anchor_no_delete(mapper, connection, target):  # noqa: ANN001, ANN202
    from app.services.fact_anchor import FactAnchorError

    raise FactAnchorError("fact_anchors es append-only: DELETE prohibido")


@event.listens_for(FactAnchor, "before_insert", propagate=True)
def _fact_anchor_revalidate_on_insert(mapper, connection, target):  # noqa: ANN001, ANN202
    """Al persistir se RE-VERIFICA la fila actual contra el body retenido
    desde from_spec (verify_anchor completo, no un checksum): mutar
    value/quote/hash/label/item entre construccion y flush no persiste.

    Limite honesto: esto defiende la API normal de la aplicacion. Python
    hostil con ejecucion arbitraria dentro del proceso puede tocar atributos
    privados o desactivar guards; contra eso no se promete defensa.
    """
    from app.services.fact_anchor import (
        FactAnchorError,
        FactAnchorSpec,
        verify_anchor,
    )

    body = getattr(target, "_verified_body", None)
    if body is None:
        raise FactAnchorError(
            "fact_anchors: fila sin body verificado; reconstruye con from_spec"
        )
    current = FactAnchorSpec(
        accession=target.accession_number,
        filename=target.filename,
        body_sha256=target.body_sha256,
        field=target.field,
        value_text=target.value_text,
        label=target.label,
        quote=target.quote,
        quote_offset=target.quote_offset,
        item=target.item,
        extractor=target.extractor,
        derivation=target.derivation,
    )
    if not verify_anchor(body, current):
        raise FactAnchorError(
            "fact_anchors: la fila fue modificada tras la verificacion; "
            "reconstruye con from_spec"
        )


@event.listens_for(Session, "do_orm_execute")
def _fact_anchor_no_bulk_dml(orm_execute_state):  # noqa: ANN001, ANN202
    """El DML masivo del ORM (update()/delete() en lote) salta los eventos por
    fila; aqui se bloquea para fact_anchors. Limite declarado: SQL Core crudo
    fuera de la sesion ORM."""
    from sqlalchemy import Delete, Update

    statement = orm_execute_state.statement
    if not isinstance(statement, (Update, Delete)):
        return
    table = getattr(statement, "table", None)
    if table is not None and getattr(table, "name", None) == FactAnchor.__table__.name:
        from app.services.fact_anchor import FactAnchorError

        raise FactAnchorError(
            "fact_anchors es append-only: DML masivo del ORM prohibido"
        )


class NewsEvent(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "news_events"
    __table_args__ = (
        Index("ix_news_events_company_date", "company_id", "date"),
        # 0125: gobierno; macro usa el indice existente de 0120. El literal replica
        # _NEWS_LANES_INDEXADOS de app/api/routes/news.py: tiene que ir en
        # linea para matchear el predicado de la consulta (sin bind).
        Index(
            "ix_news_lane_gobierno", desc("date"), desc("id"),
            postgresql_where=text("(metadata ->> 'news_lane') = 'gobierno'"),
        ),
        # 0122: barrido perezoso (skip scan) del panel data-health.
        Index(
            "ix_news_health_src_cid",
            "tenant_id", "source", "company_id",
            postgresql_where=text("source NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0122: barrido perezoso (skip scan) del panel data-health.
        Index(
            "ix_news_health_src_upd",
            "tenant_id", "source", "updated_at",
            postgresql_where=text("source NOT IN ('seed', 'manual', 'test', 'dummy', 'placeholder') AND company_id IS NOT NULL"),
        ),
        # 0120: portada del feed ordena por (date DESC, id DESC) y para al
        # llenar la pagina; antes era Seq Scan + sort de toda la tabla.
        Index("ix_news_events_date_id", desc("date"), desc("id")),
        # 0120: carril macro (lane + frescura 72h) sondea este parcial.
        Index(
            "ix_news_events_macro_date_id",
            desc("date"),
            desc("id"),
            postgresql_where=text("(metadata ->> 'news_lane') = 'macro'"),
        ),
        # 0140: dedup por url exacta (news_identity / news_service); sin indice era
        # Seq Scan sobre toda la tabla por cada consulta.
        Index("ix_news_events_url", "url"),
        # 0175: dedup por URL normalizada busca lower(url) LIKE '%host/path%'
        # (comodin inicial: el btree de arriba no sirve y el plan era escaneo
        # paralelo de toda la tabla por tanda, carga 2026-12-12). Trigram GIN
        # sobre la misma expresion que usa la consulta. Cuando dedup_key
        # (0172) tenga backfill completo, la busqueda puede pasar a igualdad
        # y este indice sobraria.
        Index(
            "ix_news_events_url_trgm",
            func.lower(text("url")).label("lower_url"),
            postgresql_using="gin",
            postgresql_ops={"lower_url": "gin_trgm_ops"},
        ),
        # 0146: feed por empresa en orden de fecha. La consulta filtra por
        # tenant + company y ordena por (date DESC, id DESC); sin este indice
        # leia miles de filas y ordenaba en memoria.
        Index(
            "ix_news_events_tenant_company_date_id",
            "tenant_id", "company_id", desc("date"), desc("id"),
        ),
        UniqueConstraint("sec_filing_identity", name="uq_news_sec_filing_identity"),
        # 0172: dedup en origen. La ingesta ya deduplicaba en memoria
        # (news_identity), pero check-then-insert entre workers en paralelo
        # dejaba pasar duplicados (news_events volvió a >1 M filas en ~21 h
        # tras la limpieza del 11-dic-2026). Clave natural persistida
        # (u:<host/path> o t:<company_id>:<titular>) con único parcial por
        # tenant: las filas sin identidad (NULL: manuales/privadas y
        # escritores con identidad propia, p.ej. sec_filing_identity) quedan
        # fuera. tenant_id NULL (legacy) no colisiona en Postgres: esas
        # filas las sigue cubriendo el chequeo en memoria.
        Index(
            "uq_news_events_tenant_dedup_key",
            "tenant_id", "dedup_key",
            unique=True,
            postgresql_where=text("dedup_key IS NOT NULL"),
            sqlite_where=text("dedup_key IS NOT NULL"),
        ),
    )

    sec_filing_identity: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dedup_key: Mapped[str | None] = mapped_column(String(1100), nullable=True)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    # VARCHAR(500): prod guarda titulos de hasta 467 caracteres (MEDIDO
    # 2026-10-31); la reduccion a 400 de 0105 se retiro para no perderlos.
    title: Mapped[str] = mapped_column(String(500))
    source: Mapped[str] = mapped_column(String(120), default="manual")
    url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    event_type: Mapped[str] = mapped_column(String(80), default="unknown")
    materiality_score: Mapped[int] = mapped_column(Integer, default=0)
    impact_direction: Mapped[str] = mapped_column(String(40), default="neutral")
    affected_thesis: Mapped[bool] = mapped_column(Boolean, default=False)
    affected_assumptions: Mapped[list[str]] = mapped_column(JSON, default=list)
    requires_update: Mapped[bool] = mapped_column(Boolean, default=False)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ExternalClaim(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "external_claims"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    claim: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(80))
    metric: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.80"))
    used_in_model: Mapped[bool] = mapped_column(Boolean, default=False)


class Transcript(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    title: Mapped[str] = mapped_column(String(500))
    period: Mapped[str] = mapped_column(String(40))
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    transcript_text: Mapped[str] = mapped_column(Text, default="")


class CallClaim(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "call_claims"

    id: Mapped[int] = mapped_column(primary_key=True)
    transcript_id: Mapped[int] = mapped_column(ForeignKey("transcripts.id", ondelete="CASCADE"), index=True)
    speaker: Mapped[str] = mapped_column(String(160))
    speaker_role: Mapped[str] = mapped_column(String(120))
    claim: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(80))
    metric: Mapped[str | None] = mapped_column(String(120), nullable=True)
    period: Mapped[str | None] = mapped_column(String(40), nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.80"))
    follow_up_required: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), default="open")
    later_verified: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    linked_result_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True, index=True
    )


class Catalyst(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "catalysts"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    title: Mapped[str] = mapped_column(String(300))
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    catalyst_type: Mapped[str] = mapped_column(String(80))
    materiality_score: Mapped[int] = mapped_column(Integer, default=5)
    status: Mapped[str] = mapped_column(String(40), default="open")
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )


class ValuationModel(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "valuation_models"
    __table_args__ = (
        Index("ix_valuation_models_company_version", "company_id", "version"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    model_type: Mapped[str] = mapped_column(String(120))
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(40), default="draft")
    calculation_trace: Mapped[dict] = mapped_column(JSON, default=dict)


class ValuationAssumption(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "valuation_assumptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    valuation_model_id: Mapped[int] = mapped_column(
        ForeignKey("valuation_models.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    unit: Mapped[str] = mapped_column(String(40), default="decimal")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scenario: Mapped[str] = mapped_column(String(40), default="base")
    source_type: Mapped[str] = mapped_column(String(80), default="user")
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assumption_type: Mapped[str] = mapped_column(String(80), default="model")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.70"))
    is_user_override: Mapped[bool] = mapped_column(Boolean, default=False)


class ValuationOutput(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "valuation_outputs"
    __table_args__ = (
        # 0124: candidatos a margen de seguridad para _any_margin_of_safety
        # (screener_context_metrics). El literal del convenio replica
        # MARGIN_OF_SAFETY_CONVENTION (app/valuation/margin_convention.py):
        # tiene que ir en linea para matchear el predicado del indice.
        Index(
            "ix_val_outputs_margin_candidate",
            "tenant_id", "valuation_model_id",
            postgresql_where=text(
                "(output_payload -> 'trace' ->> 'margin_of_safety_convention')"
                " = 'discount_to_value_v1'"
                " AND json_typeof(output_payload -> 'margin_of_safety')"
                " NOT IN ('boolean', 'null')"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    valuation_model_id: Mapped[int] = mapped_column(
        ForeignKey("valuation_models.id", ondelete="CASCADE"), index=True
    )
    scenario: Mapped[str] = mapped_column(String(40), default="base")
    equity_value: Mapped[Decimal] = mapped_column(Numeric(24, 2), default=0)
    value_per_share: Mapped[Decimal] = mapped_column(Numeric(20, 4), default=0)
    margin_of_safety: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    output_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # 0136: database trigger owns the projection; do not fetch it on ORM loads.
    peer_rank_inputs: Mapped[list | None] = mapped_column(JSON, nullable=True, deferred=True)


class ThesisVersion(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "version", name="uq_thesis_tenant_company_version"
        ),
        Index("ix_thesis_versions_company_version", "company_id", "version"),
        # Migracion 0153: tesis publicada compartida (snapshots) sin leer versiones no publicadas.
        Index("ix_thesis_versions_company_status", "company_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(40), default="draft")
    thesis_markdown: Mapped[str] = mapped_column(Text)
    executive_summary: Mapped[str] = mapped_column(Text)
    rating: Mapped[str] = mapped_column(String(40), default="watch")
    current_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    bear_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    base_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    bull_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    expected_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    margin_of_safety: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    data_confidence_score: Mapped[int] = mapped_column(Integer, default=0)
    source_coverage_score: Mapped[int] = mapped_column(Integer, default=0)
    red_team_score: Mapped[int] = mapped_column(Integer, default=0)
    valuation_risk_score: Mapped[int] = mapped_column(Integer, default=0)
    input_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # Tesis profesional: hipotesis explicita, catalizadores con fecha,
    # criterios de invalidacion y probabilidades por escenario.
    hypothesis: Mapped[str | None] = mapped_column(Text, nullable=True)
    catalysts: Mapped[list | None] = mapped_column(JSON, nullable=True)
    invalidation_criteria: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Criterios de invalidacion ESTRUCTURADOS y opcionales: lista de
    # {metric, operator, threshold, description}. A diferencia del texto libre
    # de arriba, se evaluan: el evaluador de alertas los comprueba en cada
    # pasada (app/services/thesis_invalidation_rules.py). None = sin criterios.
    invalidation_rules: Mapped[list | None] = mapped_column(JSON, nullable=True)
    scenario_probabilities: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # Analisis narrativo (capa LLM opcional): secciones compuestas por
    # seleccion de plantillas con slots deterministicos. Null en versiones
    # anteriores a la capa o cuando la capa no produjo seleccion valida.
    narrative_sections: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # Base por acción de los escenarios al generar la tesis (F394): ADR ratio y
    # valores ya convertidos. None = tesis anterior, sin evidencia de base.
    valuation_basis: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    company: Mapped[Company] = relationship(back_populates="thesis_versions")


class ThesisOfficialFactSnapshot(TenantOwnedMixin, Base, TimestampMixin):
    """Foto de los hechos oficiales reportados al generar una version.

    Es la base de «que cambio y por que» antes de regenerar: sin esta foto
    (versiones anteriores) la vista previa declara «no registrada» y no
    reconstruye la base con datos actuales. Solo un tipo de dato oficial:
    FinancialFact reportado de SEC/ESEF/CNMV.
    """

    __tablename__ = "thesis_official_fact_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "thesis_version_id", "metric", "period", "unit", "source_type",
            name="uq_thesis_fact_snapshot_key",
        ),
        Index("ix_thesis_fact_snapshot_version", "thesis_version_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    metric: Mapped[str] = mapped_column(String(120))
    period: Mapped[str] = mapped_column(String(40))
    unit: Mapped[str] = mapped_column(String(40))
    value: Mapped[Decimal] = mapped_column(Numeric(24, 6))
    source_type: Mapped[str] = mapped_column(String(80))
    source_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    accession_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    filed: Mapped[date | None] = mapped_column(Date, nullable=True)


class ThesisDiff(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_diffs"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    from_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    to_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    change_summary: Mapped[str] = mapped_column(Text)
    affected_assumptions: Mapped[list[str]] = mapped_column(JSON, default=list)
    rating_changed: Mapped[bool] = mapped_column(Boolean, default=False)


class ThesisSection(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_sections"
    __table_args__ = (
        UniqueConstraint("thesis_version_id", "section_key", name="uq_thesis_section_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    section_key: Mapped[str] = mapped_column(String(80))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(40), default="draft")
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.70"))
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class Claim(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "claims"
    __table_args__ = (
        Index("ix_claims_company_status", "company_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    statement: Mapped[str] = mapped_column(Text)
    claim_type: Mapped[str] = mapped_column(String(80), default="thesis")
    status: Mapped[str] = mapped_column(String(40), default="unverified")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.50"))
    materiality_score: Mapped[int] = mapped_column(Integer, default=5)
    source_quality: Mapped[str] = mapped_column(String(40), default="unknown")
    created_by: Mapped[str] = mapped_column(String(80), default="system")
    last_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    company: Mapped[Company | None] = relationship(back_populates="claims")
    evidence: Mapped[list["ClaimEvidence"]] = relationship(
        back_populates="claim", cascade="all, delete-orphan"
    )


class ClaimEvidence(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "claim_evidence"

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_id: Mapped[int] = mapped_column(ForeignKey("claims.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_chunk_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    evidence_type: Mapped[str] = mapped_column(String(40), default="supports")
    summary: Mapped[str] = mapped_column(Text)
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.70"))
    source_tier: Mapped[str] = mapped_column(String(40), default="secondary")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    claim: Mapped[Claim] = relationship(back_populates="evidence")


class ThesisChange(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_changes"
    __table_args__ = (
        Index("ix_thesis_changes_company_created", "company_id", "created_at"),
        # /api/attention-thesis: sondas del nestloop por (tenant, company, id);
        # sin el id en el indice cada sonda leia ~64 filas y descartaba 63.
        Index("ix_thesis_changes_tenant_company_id", "tenant_id", "company_id", "id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    from_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    to_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    change_type: Mapped[str] = mapped_column(String(80), default="update")
    impact_direction: Mapped[str] = mapped_column(String(40), default="neutral")
    materiality_score: Mapped[int] = mapped_column(Integer, default=5)
    summary: Mapped[str] = mapped_column(Text)
    affected_claim_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    affected_metrics: Mapped[list[str]] = mapped_column(JSON, default=list)
    requires_review: Mapped[bool] = mapped_column(Boolean, default=False)


class ThesisWatchItem(TenantOwnedMixin, Base, TimestampMixin):
    """Hito operativo declarado por una tesis publicada (tesis viva al dia).

    Generico para cualquier empresa: el kind sale de lo que la propia tesis
    declara (claims/catalizadores/reglas), nunca de una plantilla por ticker.
    Sin hitos declarados no se crea ninguna fila: no se inventan supuestos.
    """

    __tablename__ = "thesis_watch_items"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "thesis_version_id", "watch_key",
            name="uq_thesis_watch_item_version_key",
        ),
        Index("ix_thesis_watch_items_company_state", "company_id", "state"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True
    )
    watch_key: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(40), default="otro", index=True)
    label: Mapped[str] = mapped_column(String(300))
    expected_window: Mapped[str | None] = mapped_column(String(300), nullable=True)
    state: Mapped[str] = mapped_column(String(40), default="sin_datos", index=True)
    claim_id: Mapped[int | None] = mapped_column(
        ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True
    )
    driver_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    depends_on_watch_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    source_quote: Mapped[str] = mapped_column(Text, default="")
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    materiality_score: Mapped[int] = mapped_column(Integer, default=5)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ThesisWatchEvent(TenantOwnedMixin, Base, TimestampMixin):
    """Evidencia nueva contrastada contra un hito, con cita exacta.

    La unicidad (tenant, item, evidence_identity) es la que hace terminal el
    aviso cerrado en todas las vias: la misma evidencia reingerida (otra URL
    sindicada, documento + noticia) no crea segundo evento ni reabre aviso;
    solo una evidencia distinta crea evento nuevo.
    """

    __tablename__ = "thesis_watch_events"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "watch_item_id", "evidence_identity",
            name="uq_thesis_watch_event_identity",
        ),
        Index("ix_thesis_watch_events_company_created", "company_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    watch_item_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_watch_items.id", ondelete="CASCADE"), index=True
    )
    evidence_identity: Mapped[str] = mapped_column(String(200), index=True)
    relation: Mapped[str] = mapped_column(String(40), default="actualiza")
    quote: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    news_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("news_events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    financial_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    thesis_change_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_changes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_reviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    alert_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_alerts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    observed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    observed_value: Mapped[str | None] = mapped_column(String(300), nullable=True)
    state_before: Mapped[str] = mapped_column(String(40), default="sin_datos")
    state_after: Mapped[str] = mapped_column(String(40), default="sin_datos")
    decision: Mapped[str | None] = mapped_column(String(40), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    decided_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ResearchSession(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "research_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    question: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="open")
    summary: Mapped[str] = mapped_column(Text, default="")
    source_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    claim_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    memory_item_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class MemoryItem(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "memory_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    research_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    scope: Mapped[str] = mapped_column(String(80), default="portfolio")
    memory_type: Mapped[str] = mapped_column(String(80), default="note")
    importance: Mapped[int] = mapped_column(Integer, default=5)
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(40), default="active")
    source_type: Mapped[str] = mapped_column(String(80), default="user")
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

    company: Mapped[Company | None] = relationship(back_populates="memory_items")


class SourceAudit(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "source_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    source_coverage_score: Mapped[int] = mapped_column(Integer, default=0)
    unsupported_claims: Mapped[list[str]] = mapped_column(JSON, default=list)
    weak_claims: Mapped[list[str]] = mapped_column(JSON, default=list)
    data_conflicts: Mapped[list[str]] = mapped_column(JSON, default=list)
    required_fixes: Mapped[list[str]] = mapped_column(JSON, default=list)


class RiskEvent(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "risk_events"
    __table_args__ = (
        Index("ix_risk_events_company_status", "company_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    severity: Mapped[str] = mapped_column(String(40), default="info")
    event_type: Mapped[str] = mapped_column(String(80))
    message: Mapped[str] = mapped_column(Text)
    metric_value: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    threshold: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="open")


class DailyBrief(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "daily_briefs"
    __table_args__ = (
        UniqueConstraint("tenant_id", "brief_date", name="uq_daily_brief_tenant_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    brief_date: Mapped[date] = mapped_column(Date)
    markdown: Mapped[str] = mapped_column(Text)
    alerts: Mapped[list[dict]] = mapped_column(JSON, default=list)
    source_count: Mapped[int] = mapped_column(Integer, default=0)


class ChatSession(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "chat_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300), default="Research chat")
    scope: Mapped[str] = mapped_column(String(80), default="portfolio")
    messages: Mapped[list[dict]] = mapped_column(JSON, default=list)
    source_ids: Mapped[list[int]] = mapped_column(JSON, default=list)


class ModelRun(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "model_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow: Mapped[str] = mapped_column(String(120), index=True)
    ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str] = mapped_column(String(160))
    prompt_version: Mapped[str] = mapped_column(String(120), default="unknown")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ChatTelemetryEvent(TenantOwnedMixin, Base, TimestampMixin):
    """Telemetría propia de /api/chat (€0, sin Langfuse): pregunta, ruta
    (LLM/determinista), latencia y error, por tenant."""

    __tablename__ = "chat_telemetry_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    question: Mapped[str] = mapped_column(String(500))
    route: Mapped[str] = mapped_column(String(60), index=True)
    used_llm: Mapped[bool] = mapped_column(Boolean, default=False)
    model: Mapped[str | None] = mapped_column(String(160), nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class ProductEvent(TenantOwnedMixin, Base, TimestampMixin):
    """Evento de producto propio (recurrencia): allowlist cerrada, actor
    seudonimizado, props solo enumeradas. Ver services/product_metrics."""

    __tablename__ = "product_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    actor_key: Mapped[str] = mapped_column(String(32), index=True)
    event: Mapped[str] = mapped_column(String(60), index=True)
    props: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class BudgetUsage(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "budget_usage"

    id: Mapped[int] = mapped_column(primary_key=True)
    usage_date: Mapped[date] = mapped_column(Date, index=True)
    model: Mapped[str] = mapped_column(String(160))
    workflow: Mapped[str] = mapped_column(String(120))
    cost_eur: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    token_count: Mapped[int] = mapped_column(Integer, default=0)


class EvidenceSuggestion(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "evidence_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    document_chunk_id: Mapped[int | None] = mapped_column(
        ForeignKey("document_chunks.id", ondelete="SET NULL"), nullable=True, index=True
    )
    suggested_claim_id: Mapped[int | None] = mapped_column(
        ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True
    )
    suggestion_type: Mapped[str] = mapped_column(String(80), default="create_claim")
    statement: Mapped[str] = mapped_column(Text)
    relation: Mapped[str] = mapped_column(String(40), default="uncertain")
    rationale: Mapped[str] = mapped_column(Text, default="")
    quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.50"))
    status: Mapped[str] = mapped_column(String(40), default="pending")
    model: Mapped[str | None] = mapped_column(String(160), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(120), default="evidence-suggestion-v1")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ResearchReview(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "research_reviews"
    __table_args__ = (
        Index("ix_research_reviews_company_status", "company_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    review_type: Mapped[str] = mapped_column(String(80), index=True)
    status: Mapped[str] = mapped_column(String(40), default="open", index=True)
    priority: Mapped[str] = mapped_column(String(40), default="medium")
    title: Mapped[str] = mapped_column(String(300))
    summary: Mapped[str] = mapped_column(Text, default="")
    thesis_change_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_changes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    claim_id: Mapped[int | None] = mapped_column(
        ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True
    )
    news_event_id: Mapped[int | None] = mapped_column(
        ForeignKey("news_events.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assigned_to: Mapped[str | None] = mapped_column(String(160), nullable=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ThesisNode(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_nodes"
    __table_args__ = (
        UniqueConstraint(
            "thesis_version_id", "node_key", name="uq_thesis_node_version_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True
    )
    node_key: Mapped[str] = mapped_column(String(160))
    node_type: Mapped[str] = mapped_column(String(80), default="assumption")
    label: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(40), default="active")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.50"))
    materiality_score: Mapped[int] = mapped_column(Integer, default=5)
    claim_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    invalidation_conditions: Mapped[list[str]] = mapped_column(JSON, default=list)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ThesisEdge(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "thesis_edges"
    __table_args__ = (
        UniqueConstraint(
            "from_node_id", "to_node_id", "edge_type", name="uq_thesis_edge"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_node_id: Mapped[int] = mapped_column(ForeignKey("thesis_nodes.id", ondelete="CASCADE"), index=True)
    to_node_id: Mapped[int] = mapped_column(ForeignKey("thesis_nodes.id", ondelete="CASCADE"), index=True)
    edge_type: Mapped[str] = mapped_column(String(80), default="depends_on")
    strength: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1.0"))
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ResearchAlert(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "research_alerts"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fingerprint", name="uq_research_alert_fingerprint"),
        Index("ix_research_alerts_company_status", "company_id", "status"),
        # 0121: el feed del inicio ordena por ultimo disparo real
        # (coalesce(last_triggered_at, created_at) DESC, id DESC) con scope
        # de tenant; antes era Seq Scan + sort para devolver 3 filas.
        Index(
            "ix_research_alerts_home_feed",
            "tenant_id",
            text("coalesce(last_triggered_at, created_at) DESC"),
            desc("id"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id"), nullable=True, index=True)
    review_id: Mapped[int | None] = mapped_column(
        ForeignKey("research_reviews.id", ondelete="SET NULL"), nullable=True, index=True
    )
    severity: Mapped[str] = mapped_column(String(40), default="medium", index=True)
    status: Mapped[str] = mapped_column(String(40), default="open", index=True)
    alert_type: Mapped[str] = mapped_column(String(80), index=True)
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[str] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(160))
    channels: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["in_app"])
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acknowledged_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Hora del ultimo disparo: la fila se reutiliza por fingerprint en
    # disparos repetidos y created_at queda en el primero.
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class TelegramLinkChallenge(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "telegram_link_challenges"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    candidate_chat_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)


class TelegramChatBinding(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "telegram_chat_bindings"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_telegram_binding_owner"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    chat_id: Mapped[str] = mapped_column(String(32), unique=True)


class TelegramPreference(TenantOwnedMixin, Base, TimestampMixin):
    """Preferencias del bot por usuario: silencio nocturno y techo horario.

    Los tipos de aviso (incl. resumen diario) viven en AlertSubscription;
    aqui solo va lo transversal al canal. Sin fila = sin silencio y techo
    por defecto del servicio (nunca envio ilimitado).
    """

    __tablename__ = "telegram_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_telegram_preference_owner"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    # "HH:MM" local; ambos o ninguno. start > end = cruza medianoche.
    quiet_start: Mapped[str | None] = mapped_column(String(5), nullable=True)
    quiet_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/Madrid")
    max_per_hour: Mapped[int] = mapped_column(Integer, default=20)


class SessionBriefingPreference(TenantOwnedMixin, Base, TimestampMixin):
    """Opt-in del usuario a los briefings de sesión y al resumen del lunes.

    Sin fila, o con ``enabled`` falso, no se genera nada aunque el flag de
    despliegue esté encendido. El flag apagado ignora esta fila.
    """

    __tablename__ = "session_briefing_preferences"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_session_briefing_preference_owner"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class AlertSubscription(TenantOwnedMixin, Base, TimestampMixin):
    """One Telegram destination per authenticated personal workspace/type."""

    __tablename__ = "alert_subscriptions"
    __table_args__ = (UniqueConstraint("tenant_id", "event_type", name="uq_alert_subscription_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    event_type: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    chat_id: Mapped[str] = mapped_column(String(32))
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PushSubscription(TenantOwnedMixin, Base, TimestampMixin):
    """Dispositivo con Web Push (PWA) de un usuario. El endpoint es una
    capacidad: quien lo conoce puede enviar al dispositivo, por eso no se
    exporta ni se registra."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (UniqueConstraint("tenant_id", "endpoint_hash", name="uq_push_subscription_endpoint"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    endpoint: Mapped[str] = mapped_column(Text)
    endpoint_hash: Mapped[str] = mapped_column(String(64))
    p256dh: Mapped[str] = mapped_column(String(200))
    auth_secret: Mapped[str] = mapped_column(String(100))
    user_agent: Mapped[str | None] = mapped_column(String(200), nullable=True)


class PushPreference(TenantOwnedMixin, Base, TimestampMixin):
    """Opt-in de Web Push por usuario y tipo de evento (como Telegram)."""

    __tablename__ = "push_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "event_type", name="uq_push_preference_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    event_type: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class UserEmailBinding(TenantOwnedMixin, Base, TimestampMixin):
    """Correo del usuario, firmado por el frontend con la identidad de sesion.

    La direccion NUNCA viene del cuerpo de una peticion: el frontend la firma
    con el mismo secreto que la identidad, asi que el motor confia en ella
    tanto como en el user_id. Las alertas de un usuario solo pueden salir a
    SU direccion: nunca a la de otro usuario ni a la lista global.
    """

    __tablename__ = "user_email_bindings"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_user_email_binding_owner"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    address: Mapped[str] = mapped_column(String(320))


class EmailPreference(TenantOwnedMixin, Base, TimestampMixin):
    """Opt-in de correo por usuario y tipo de evento (como Telegram/push).

    Consentimiento: cada usuario activa los tipos que quiere recibir por
    correo y los apaga cuando quiera (opt-out). ``enabled_at`` marca el alta:
    una alerta creada antes no se envia aunque el tipo este activo ahora.
    """

    __tablename__ = "email_preferences"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", "event_type", name="uq_email_preference_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    event_type: Mapped[str] = mapped_column(String(40))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AlertDelivery(TenantOwnedMixin, Base, TimestampMixin):
    """Outbox de entrega por canal con claim atomico.

    Una fila por (alerta, canal). El claim es un unico UPDATE ... WHERE
    status elegible RETURNING: dos workers no pueden reclamar la misma
    fila a la vez. Un commit fallido tras el envio deja la fila en
    'sending' y un retry inmediato NO la reclama (no hay reenvio); solo
    un claim expirado (> STALE_CLAIM_SECONDS) vuelve a ser elegible.
    Resultados ambiguos ('unknown': timeout/5xx, el proveedor pudo
    entregar) tampoco se reclaman de inmediato; los inequivocos
    ('failed': conexion no establecida o rechazo 4xx) si.
    """

    __tablename__ = "alert_deliveries"
    __table_args__ = (
        UniqueConstraint("alert_id", "channel", name="uq_alert_delivery_channel"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(
        ForeignKey("research_alerts.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class AlertRule(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "alert_rules"
    __table_args__ = (
        UniqueConstraint("tenant_id", "company_id", "name", name="uq_alert_rule_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    name: Mapped[str] = mapped_column(String(300))
    rule_type: Mapped[str] = mapped_column(String(80), index=True)
    condition: Mapped[dict] = mapped_column(JSON, default=dict)
    target: Mapped[dict] = mapped_column(JSON, default=dict)
    severity: Mapped[str] = mapped_column(String(40), default="medium")
    channels: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["in_app"])
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    last_evaluated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    trigger_count: Mapped[int] = mapped_column(Integer, default=0)
    last_value: Mapped[str | None] = mapped_column(String(160), nullable=True)
    last_result: Mapped[dict] = mapped_column(JSON, default=dict)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class TypeSafeStatus(Base):
    """Singleton global para el estado de facturación de JEV."""

    __tablename__ = "typesafe_status"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_billing_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ConnectorState(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "connector_states"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "connector", "company_id", "feed_url", name="uq_connector_state"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    connector: Mapped[str] = mapped_column(String(80), index=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    feed_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    cursor: Mapped[str | None] = mapped_column(String(500), nullable=True)
    etag: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_modified: Mapped[str | None] = mapped_column(String(300), nullable=True)
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    consecutive_errors: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class EarningsRun(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "earnings_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer)
    fiscal_quarter: Mapped[str] = mapped_column(String(10), default="FY")
    status: Mapped[str] = mapped_column(String(40), default="queued", index=True)
    document_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    extracted_metrics: Mapped[list[dict]] = mapped_column(JSON, default=list)
    guidance_changes: Mapped[list[dict]] = mapped_column(JSON, default=list)
    comparisons: Mapped[dict] = mapped_column(JSON, default=dict)
    management_tone: Mapped[dict] = mapped_column(JSON, default=dict)
    promise_tracking: Mapped[list[dict]] = mapped_column(JSON, default=list)
    risk_updates: Mapped[list[dict]] = mapped_column(JSON, default=list)
    catalyst_updates: Mapped[list[dict]] = mapped_column(JSON, default=list)
    claim_changes: Mapped[list[dict]] = mapped_column(JSON, default=list)
    thesis_change_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_changes.id", ondelete="SET NULL"), nullable=True, index=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class MoatAssessment(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "moat_assessments"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "moat_type", name="uq_tenant_company_moat_type"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    moat_type: Mapped[str] = mapped_column(String(80))
    strength: Mapped[int] = mapped_column(Integer, default=0)
    trend: Mapped[str] = mapped_column(String(40), default="uncertain")
    persistence: Mapped[str] = mapped_column(String(80), default="unknown")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0.0"))
    status: Mapped[str] = mapped_column(String(40), default="insufficient_evidence")
    supporting_claim_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    contradicting_claim_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    assessment_trace: Mapped[dict] = mapped_column(JSON, default=dict)


class PeerRelationship(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "peer_relationships"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "company_id",
            "peer_company_id",
            name="uq_tenant_company_peer_relationship",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    peer_company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    score: Mapped[Decimal] = mapped_column(Numeric(6, 4), default=Decimal("0"))
    source: Mapped[str] = mapped_column(String(80), default="automatic")
    rationale: Mapped[list[str]] = mapped_column(JSON, default=list)
    selected: Mapped[bool] = mapped_column(Boolean, default=True)
    selection_trace: Mapped[dict] = mapped_column(JSON, default=dict)


class RedTeamRun(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "red_team_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(40), default="completed")
    score: Mapped[int] = mapped_column(Integer, default=0)
    strongest_bear_case: Mapped[str] = mapped_column(Text, default="")
    findings: Mapped[list[dict]] = mapped_column(JSON, default=list)
    broken_assumptions: Mapped[list[str]] = mapped_column(JSON, default=list)
    missing_risks: Mapped[list[str]] = mapped_column(JSON, default=list)
    falsification_tests: Mapped[list[str]] = mapped_column(JSON, default=list)
    model: Mapped[str | None] = mapped_column(String(160), nullable=True)
    prompt_version: Mapped[str] = mapped_column(String(120), default="red-team-v1")
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class FundamentalModelVersion(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fundamental_model_versions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "version", name="uq_fundamental_model_tenant_version"
        ),
        UniqueConstraint(
            "tenant_id", "company_id", "input_fingerprint", name="uq_fundamental_model_fingerprint"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    engine_version: Mapped[str] = mapped_column(String(160))
    algorithm_version: Mapped[str] = mapped_column(String(160))
    framework_key: Mapped[str] = mapped_column(String(80), index=True)
    horizon_years: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(40), index=True)
    publishable: Mapped[bool] = mapped_column(Boolean, default=False)
    input_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    forecast_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    market_snapshot_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    valuation_snapshot_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    code_commit_sha: Mapped[str] = mapped_column(String(80), default="unknown")
    scenario_probabilities: Mapped[dict] = mapped_column(JSON, default=dict)
    model_snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class FundamentalValuationSnapshot(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fundamental_valuation_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "model_version_id",
            "market_snapshot_fingerprint",
            name="uq_fundamental_valuation_market_snapshot",
        ),
        # MEDIDO: el nombre autogenerado (ix_<tabla>_<columna>, 65 chars) supera
        # el limite de identificadores de PostgreSQL (63); nombre explicito.
        Index(
            "ix_fundamental_valuation_snapshots_valuation_fp",
            "valuation_snapshot_fingerprint",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    current_price: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    market_snapshot_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    valuation_snapshot_fingerprint: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)


class FundamentalDriver(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fundamental_drivers"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "model_version_id", "driver_key", name="uq_fundamental_driver_version_key"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    driver_key: Mapped[str] = mapped_column(String(160), index=True)
    driver_type: Mapped[str] = mapped_column(String(40))
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    unit: Mapped[str] = mapped_column(String(40), default="unknown")
    currency: Mapped[str] = mapped_column(String(10), default="N/A")
    time_basis: Mapped[str] = mapped_column(String(40), default="point_in_time")
    geography: Mapped[str] = mapped_column(String(120), default="global")
    segment: Mapped[str] = mapped_column(String(160), default="consolidated")
    period: Mapped[str] = mapped_column(String(40), default="unknown")
    source: Mapped[str] = mapped_column(String(240), default="financial_fact")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0"))
    source_fact_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class FundamentalAssumption(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fundamental_assumptions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "model_version_id",
            "scenario",
            "assumption_key",
            name="uq_fundamental_assumption_version_scenario_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    assumption_key: Mapped[str] = mapped_column(String(160), index=True)
    scenario: Mapped[str] = mapped_column(String(40), default="base")
    value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    unit: Mapped[str] = mapped_column(String(40), default="decimal")
    source_type: Mapped[str] = mapped_column(String(80))
    basis: Mapped[str] = mapped_column(Text)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0"))
    source_fact_ids: Mapped[list[int]] = mapped_column(JSON, default=list)


class FundamentalForecast(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fundamental_forecasts"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "model_version_id",
            "scenario",
            "fiscal_year",
            "metric",
            name="uq_fundamental_forecast_point",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    scenario: Mapped[str] = mapped_column(String(40), index=True)
    probability: Mapped[Decimal] = mapped_column(Numeric(7, 6))
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    metric: Mapped[str] = mapped_column(String(160), index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    unit: Mapped[str] = mapped_column(String(40), default="USD")
    source_fact_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class DecisionJournalEntry(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "decision_journal_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    model_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    decision_date: Mapped[date] = mapped_column(Date, default=date.today)
    decision: Mapped[str] = mapped_column(String(40), index=True)
    rationale: Mapped[str] = mapped_column(Text)
    what_must_be_true: Mapped[list[str]] = mapped_column(JSON, default=list)
    price: Mapped[Decimal | None] = mapped_column(Numeric(20, 4), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="open", index=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)
    # Operacion real (compra/venta importada de IBKR o manual) que ejecuto esta
    # decision. Opcional: una decision de "vigilar" no tiene operacion. Si se
    # borra la operacion, la entrada del diario se conserva (SET NULL).
    transaction_id: Mapped[int | None] = mapped_column(
        ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True, index=True
    )


class ExpectationReview(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "expectation_reviews"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "forecast_id", name="uq_expectation_review_forecast"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    model_version_id: Mapped[int] = mapped_column(
        ForeignKey("fundamental_model_versions.id", ondelete="CASCADE"), index=True
    )
    forecast_id: Mapped[int] = mapped_column(ForeignKey("fundamental_forecasts.id"), index=True)
    actual_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actual_metric_id: Mapped[int | None] = mapped_column(
        ForeignKey("calculated_metrics.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actual_source_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    semantics: Mapped[str] = mapped_column(String(40), default="higher_is_better")
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    metric: Mapped[str] = mapped_column(String(160), index=True)
    expected_value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    actual_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    variance: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    variance_percent: Mapped[Decimal | None] = mapped_column(Numeric(12, 8), nullable=True)
    status: Mapped[str] = mapped_column(String(40), index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trace: Mapped[dict] = mapped_column(JSON, default=dict)


class KnowledgeCollection(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "knowledge_collections"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "slug", name="uq_knowledge_collection_tenant_slug"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(240))
    slug: Mapped[str] = mapped_column(String(160), index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    collection_type: Mapped[str] = mapped_column(String(80), default="custom")
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class KnowledgeDocument(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "knowledge_documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_collections.id"), nullable=True, index=True
    )
    source_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id"), nullable=True, unique=True
    )
    title: Mapped[str] = mapped_column(String(400))
    author: Mapped[str | None] = mapped_column(String(240), nullable=True, index=True)
    document_type: Mapped[str] = mapped_column(String(80), index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    publication_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    language: Mapped[str] = mapped_column(String(20), default="en")
    status: Mapped[str] = mapped_column(String(40), default="ready", index=True)
    checksum: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    # Empresa a la que se refiere el documento (opcional, normalizado strip +
    # upper). Lo usa la ficha /research/[ticker] para listar sus lecturas.
    ticker: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class KnowledgeChunk(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (
        UniqueConstraint(
            "knowledge_document_id",
            "chunk_index",
            name="uq_knowledge_chunk_document_index",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    knowledge_document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id"), index=True
    )
    chunk_index: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    section_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    token_count: Mapped[int] = mapped_column(Integer, default=0)
    source_locator: Mapped[dict] = mapped_column(JSON, default=dict)
    qdrant_point_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class InvestmentPrinciple(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "investment_principles"

    id: Mapped[int] = mapped_column(primary_key=True)
    knowledge_document_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_documents.id"), index=True
    )
    knowledge_chunk_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_chunks.id"), nullable=True, index=True
    )
    collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_collections.id"), nullable=True, index=True
    )
    principle: Mapped[str] = mapped_column(Text)
    principle_fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    semantic_duplicate_of_id: Mapped[int | None] = mapped_column(
        ForeignKey("investment_principles.id"), nullable=True, index=True
    )
    canonical_principle_id: Mapped[int | None] = mapped_column(
        ForeignKey("investment_principles.id"), nullable=True, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1)
    superseded_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("investment_principles.id"), nullable=True, index=True
    )
    category: Mapped[str] = mapped_column(String(120), index=True)
    application_conditions: Mapped[list[str]] = mapped_column(JSON, default=list)
    exceptions: Mapped[list[str]] = mapped_column(JSON, default=list)
    applies_to_company_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    exact_fragment: Mapped[str] = mapped_column(Text)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author: Mapped[str | None] = mapped_column(String(240), nullable=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0"))
    status: Mapped[str] = mapped_column(String(40), default="proposed", index=True)
    approved_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class ProcessingJob(TenantOwnedMixin, Base, TimestampMixin):
    """Durable status and progress for asynchronous Research OS work."""

    __tablename__ = "processing_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str] = mapped_column(String(120), index=True)
    entity_type: Mapped[str] = mapped_column(String(80), index=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(40), default="queued", index=True)
    progress_current: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class InvestmentCaseStudy(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "investment_case_studies"

    id: Mapped[int] = mapped_column(primary_key=True)
    knowledge_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_documents.id"), nullable=True, index=True
    )
    collection_id: Mapped[int | None] = mapped_column(
        ForeignKey("knowledge_collections.id"), nullable=True, index=True
    )
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str] = mapped_column(Text)
    period: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(Text, default="")
    lessons: Mapped[list[str]] = mapped_column(JSON, default=list)
    source_locator: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class DecisionLesson(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "decision_lessons"
    # MEDIDO: la migracion creo un CONSTRAINT unique (no indice) con este
    # nombre; el modelo lo declara igual para que la deriva sea cero. La
    # unicidad (y su indice de soporte en PG) es identica.
    __table_args__ = (
        UniqueConstraint("expectation_review_id", name="uq_decision_lesson_expectation_review"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    decision_journal_entry_id: Mapped[int | None] = mapped_column(
        ForeignKey("decision_journal_entries.id"), nullable=True, index=True
    )
    expectation_review_id: Mapped[int | None] = mapped_column(
        ForeignKey("expectation_reviews.id"), nullable=True
    )
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True, index=True
    )
    taxonomy: Mapped[str] = mapped_column(String(120), index=True)
    expectation: Mapped[str] = mapped_column(Text, default="")
    outcome: Mapped[str] = mapped_column(Text, default="")
    deviation: Mapped[str] = mapped_column(Text, default="")
    cause: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    lesson: Mapped[str] = mapped_column(Text)
    future_application: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(40), default="draft", index=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class FactRevision(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "fact_revisions"
    __table_args__ = (
        UniqueConstraint(
            "financial_fact_id",
            "canonical_version",
            name="uq_fact_revision_canonical_version",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    financial_fact_id: Mapped[int] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="CASCADE"), index=True
    )
    candidate_id: Mapped[int | None] = mapped_column(
        ForeignKey("kpi_extraction_candidates.id"), nullable=True, index=True
    )
    previous_value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    new_value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    reason: Mapped[str] = mapped_column(Text)
    source: Mapped[dict] = mapped_column(JSON, default=dict)
    approved_by: Mapped[str | None] = mapped_column(String(160), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    canonical_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(40), default="pending", index=True)


class DriverAssumptionVersion(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "driver_assumption_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    driver_id: Mapped[int] = mapped_column(ForeignKey("fundamental_drivers.id"), index=True)
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    scenario: Mapped[str] = mapped_column(String(40), index=True)
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    source: Mapped[str] = mapped_column(String(240))
    user_override: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("0"))
    rationale: Mapped[str] = mapped_column(Text, default="")
    previous_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("driver_assumption_versions.id"), nullable=True, index=True
    )


class CustomMetricDefinition(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "custom_metric_definitions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "metric_key", "version", name="uq_custom_metric_key_version"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    metric_key: Mapped[str] = mapped_column(String(160), index=True)
    name: Mapped[str] = mapped_column(String(240))
    formula: Mapped[str] = mapped_column(Text)
    unit: Mapped[str] = mapped_column(String(40), default="decimal")
    description: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class SavedScreen(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "saved_screens"
    __table_args__ = (
        UniqueConstraint("tenant_id", "name", name="uq_saved_screen_tenant_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text, default="")
    criteria: Mapped[list[dict]] = mapped_column(JSON, default=list)
    ranking_formula: Mapped[str | None] = mapped_column(Text, nullable=True)
    ranking_direction: Mapped[str] = mapped_column(String(10), default="desc")
    alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)


class SavedScreenMatch(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "saved_screen_matches"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "saved_screen_id", "company_id", name="uq_screen_match_company"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    saved_screen_id: Mapped[int] = mapped_column(
        ForeignKey("saved_screens.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    first_matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    result: Mapped[dict] = mapped_column(JSON, default=dict)


class KnowledgeGraphNode(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "knowledge_graph_nodes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "node_key", name="uq_knowledge_graph_node_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    node_key: Mapped[str] = mapped_column(String(240), index=True)
    node_type: Mapped[str] = mapped_column(String(80), index=True)
    label: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(Text, default="")
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id"), nullable=True, index=True
    )
    entity_type: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1"))
    status: Mapped[str] = mapped_column(String(40), default="active", index=True)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)


class KnowledgeGraphEdge(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "knowledge_graph_edges"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "from_node_id",
            "to_node_id",
            "edge_type",
            name="uq_knowledge_graph_edge",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    from_node_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_graph_nodes.id"), index=True
    )
    to_node_id: Mapped[int] = mapped_column(
        ForeignKey("knowledge_graph_nodes.id"), index=True
    )
    edge_type: Mapped[str] = mapped_column(String(120), index=True)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1"))
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), default=Decimal("1"))
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    provenance: Mapped[str] = mapped_column(String(160), default="deterministic_sync")
    status: Mapped[str] = mapped_column(String(40), default="active", index=True)
    attributes: Mapped[dict] = mapped_column(JSON, default=dict)


class ManagementPromise(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "management_promises"
    # MEDIDO: la BD tiene el unique como constraint con nombre automatico de
    # PG (columna UNIQUE en el CREATE TABLE); el modelo lo declara igual.
    __table_args__ = (
        UniqueConstraint("call_claim_id", name="management_promises_call_claim_id_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    source_document_id: Mapped[int | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL"), nullable=True, index=True
    )
    call_claim_id: Mapped[int | None] = mapped_column(
        ForeignKey("call_claims.id", ondelete="SET NULL"), nullable=True
    )
    promise: Mapped[str] = mapped_column(Text)
    promise_date: Mapped[date] = mapped_column(Date, index=True)
    expected_period: Mapped[str] = mapped_column(String(80), index=True)
    metric: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    operator: Mapped[str | None] = mapped_column(String(10), nullable=True)
    target_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(40), nullable=True)
    actual_fact_id: Mapped[int | None] = mapped_column(
        ForeignKey("financial_facts.id", ondelete="SET NULL"), nullable=True, index=True
    )
    actual_value: Mapped[Decimal | None] = mapped_column(Numeric(24, 8), nullable=True)
    status: Mapped[str] = mapped_column(String(40), default="open", index=True)
    management_explanation: Mapped[str] = mapped_column(Text, default="")
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    evidence: Mapped[list[dict]] = mapped_column(JSON, default=list)
    metadata_: Mapped[dict] = mapped_column("metadata", JSON, default=dict)

class TaxReport(TenantOwnedMixin, Base, TimestampMixin):
    """Persisted fiscal-year tax snapshot (IRPF-style) for the private portfolio."""

    __tablename__ = "tax_reports"
    __table_args__ = (
        UniqueConstraint("tenant_id", "fiscal_year", name="uq_tax_report_tenant_year"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int | None] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=True, index=True
    )
    fiscal_year: Mapped[int] = mapped_column(Integer, index=True)
    base_currency: Mapped[str] = mapped_column(String(10), default="EUR")
    summary: Mapped[dict] = mapped_column(JSON, default=dict)
    dividends: Mapped[list[dict]] = mapped_column(JSON, default=list)
    realized: Mapped[list[dict]] = mapped_column(JSON, default=list)
    misc: Mapped[list[dict]] = mapped_column(JSON, default=list)
    # Huella de las operaciones/caja/dividendos con los que se calculó. Al
    # leerla se compara con la actual; NULL/{ } (informe anterior) = stale.
    data_fingerprint: Mapped[dict] = mapped_column(JSON, default=dict)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    portfolio: Mapped["Portfolio | None"] = relationship("Portfolio", back_populates="tax_reports")


class InvestmentPlan(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "investment_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    portfolio_id: Mapped[int | None] = mapped_column(
        ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=True, index=True
    )
    monthly_contribution: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    # Divisa de la aportacion mensual. NULL = «divisa no registrada» (planes
    # legacy): NUNCA se reinterpreta como divisa base — los totales quedan en
    # estado desconocido explicito hasta que el usuario fija una divisa.
    monthly_contribution_currency: Mapped[str | None] = mapped_column(
        String(10), nullable=True
    )
    start_date: Mapped[date] = mapped_column(Date)
    horizon_years: Mapped[int] = mapped_column(Integer, default=30)
    target_allocations: Mapped[list[dict]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(40), default="active", index=True)

    portfolio: Mapped["Portfolio | None"] = relationship("Portfolio", back_populates="investment_plans")


class PlanContribution(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "plan_contributions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "plan_id", "external_id", name="uq_plan_contribution_tenant_external"
        ),
        CheckConstraint(
            "kind IN ('contribution', 'withdrawal')",
            name="ck_plan_contribution_kind",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("investment_plans.id", ondelete="CASCADE"), index=True)
    # Aportación al bróker o retirada de él (0196). Las filas anteriores a la
    # columna son aportaciones: el server default las deja como tal. El
    # importe es siempre positivo; el signo lo pone kind y el neto del plan
    # es aportaciones menos retiradas.
    kind: Mapped[str] = mapped_column(
        String(20), default="contribution", server_default="contribution"
    )
    date: Mapped[_DateT] = mapped_column(Date, index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(10), default="EUR")
    external_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str] = mapped_column(String(500), default="")


class PersonalFinanceSettings(TenantOwnedMixin, Base, TimestampMixin):
    """Saldo fuera del bróker y colchón objetivo, una fila por tenant.

    ``outside_broker_balance`` es el dinero declarado fuera del bróker a
    ``balance_date``: no es la caja del bróker (``cash_balances``) ni
    patrimonio manual (``manual_net_worth_items``) y no se suma a ninguno.
    El colchón objetivo es ``essential_monthly * cushion_months``; lo
    disponible para invertir es el saldo por encima de ese colchón.
    """

    __tablename__ = "personal_finance_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_personal_finance_settings_tenant"),
        CheckConstraint(
            "outside_broker_balance >= 0",
            name="ck_personal_finance_balance_non_negative",
        ),
        CheckConstraint(
            "essential_monthly >= 0",
            name="ck_personal_finance_essential_non_negative",
        ),
        CheckConstraint(
            "cushion_months >= 0 AND cushion_months <= 24",
            name="ck_personal_finance_cushion_months",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    outside_broker_balance: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    currency: Mapped[str] = mapped_column(String(10))
    balance_date: Mapped[_DateT] = mapped_column(Date)
    essential_monthly: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    cushion_months: Mapped[int] = mapped_column(Integer)
    pending_reviewed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class PersonalFinanceEntry(TenantOwnedMixin, Base, TimestampMixin):
    """Ingreso o gasto declarado por el usuario (importe siempre positivo).

    ``essential`` solo tiene sentido en gastos: un ingreso nunca es
    esencial. No es una transacción del bróker ni entra en la cartera;
    alimenta el resumen, la serie mensual y el Sankey de finanzas
    personales.
    """

    __tablename__ = "personal_finance_entries"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('income', 'expense')", name="ck_personal_finance_entry_kind"
        ),
        CheckConstraint(
            "amount > 0", name="ck_personal_finance_entry_amount_positive"
        ),
        CheckConstraint(
            "kind = 'expense' OR essential = false",
            name="ck_personal_finance_income_not_essential",
        ),
        Index("ix_personal_finance_entries_tenant_date", "tenant_id", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    category: Mapped[str] = mapped_column(String(80))
    essential: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false"
    )
    pending: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2))
    currency: Mapped[str] = mapped_column(String(10))
    date: Mapped[_DateT] = mapped_column(Date, index=True)
    note: Mapped[str] = mapped_column(String(500), default="", server_default="")


class CorporateAction(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    action_type: Mapped[str] = mapped_column(
        String(40), default="split", index=True
    )  # split | reverse_split | merger | spin_off | ticker_change
    effective_date: Mapped[date] = mapped_column(Date, index=True)
    ratio: Mapped[Decimal] = mapped_column(
        Numeric(24, 10), default=1
    )  # shares after / shares before
    description: Mapped[str] = mapped_column(String(500), default="")
    applied: Mapped[bool] = mapped_column(Boolean, default=False)
    applied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    source: Mapped[str] = mapped_column(String(40), default="manual")
    fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class DividendRecord(TenantOwnedMixin, Base, TimestampMixin):
    """Declared dividend ingested from a labeled data provider.

    Deduped per (company, ex_date, amount). Powers real dividend-yield
    analytics; dividend cash application to the ledger stays manual.
    """

    __tablename__ = "dividend_records"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "company_id", "ex_date", "amount", name="uq_dividend_record_tenant"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    ex_date: Mapped[date] = mapped_column(Date, index=True)
    pay_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    source: Mapped[str] = mapped_column(String(40), default="fmp")
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class FundManager(TenantOwnedMixin, Base, TimestampMixin):
    """Reviewed institutional manager tracked via SEC Form 13F (free, official).

    Only managers in the reviewed code table are ingested: exact CIK mapped
    to the official EDGAR name, never guessed.
    """

    __tablename__ = "fund_managers"
    __table_args__ = (UniqueConstraint("tenant_id", "cik", name="uq_fund_manager_tenant_cik"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    cik: Mapped[str] = mapped_column(String(10), index=True)
    name: Mapped[str] = mapped_column(String(200))
    last_report_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    coverage: Mapped[str] = mapped_column(String(20), default="ok")
    synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ManagerHolding(TenantOwnedMixin, Base, TimestampMixin):
    """One 13F information-table row, stored as filed (CUSIP + issuer name).

    Tickers are never inferred. Amendments (13F-HR/A) are separate immutable
    accessions; prior filings are never rewritten. 13F is quarterly with up
    to a 45-day lag and long-only - consumers must show these limits.
    """

    __tablename__ = "manager_holdings"
    __table_args__ = (
        UniqueConstraint(
            "manager_id",
            "accession_number",
            "cusip",
            "title_of_class",
            "put_call",
            name="uq_manager_holding",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    manager_id: Mapped[int] = mapped_column(ForeignKey("fund_managers.id"), index=True)
    accession_number: Mapped[str] = mapped_column(String(25), index=True)
    report_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_amendment: Mapped[bool] = mapped_column(Boolean, default=False)
    name_of_issuer: Mapped[str] = mapped_column(String(200), default="")
    title_of_class: Mapped[str] = mapped_column(String(150), default="")
    cusip: Mapped[str] = mapped_column(String(9))
    value_usd_thousands: Mapped[Decimal | None] = mapped_column(
        Numeric(20, 2), nullable=True
    )
    # Escala usada al guardar el valor (heuristica por filing, ver form13f.infer_value_scale):
    # "dollars_raw", "thousands_x1000" o NULL (fila anterior a este campo / periodo legacy).
    value_scale: Mapped[str | None] = mapped_column(String(24), nullable=True)
    shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    share_type: Mapped[str] = mapped_column(String(10), default="SH")
    put_call: Mapped[str] = mapped_column(String(10), default="")
    investment_discretion: Mapped[str] = mapped_column(String(10), default="")
    voting_sole: Mapped[Decimal | None] = mapped_column(Numeric(24, 0), nullable=True)
    voting_shared: Mapped[Decimal | None] = mapped_column(Numeric(24, 0), nullable=True)
    voting_none: Mapped[Decimal | None] = mapped_column(Numeric(24, 0), nullable=True)
    filing_url: Mapped[str] = mapped_column(String(500), default="")
    source: Mapped[str] = mapped_column(String(40), default="sec_edgar_13f")
    fetched_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class WorkflowRun(TenantOwnedMixin, Base, TimestampMixin):
    """Uniform execution envelope for every workflow run.

    One row per run attempt, whatever the underlying runtime (deterministic
    runner, MAF graph, or direct service call). Records the state machine
    (queued/running/succeeded/failed), the idempotency key, and the final
    result or classified error. Steps live in workflow_step_runs.
    """

    __tablename__ = "workflow_runs"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "workflow_name", "idempotency_key",
            name="uq_workflow_runs_idempotency",
        ),
        Index("ix_workflow_runs_name_status", "workflow_name", "status"),
        # 0123: tracked_statuses (watchlist/cartera) filtra por tenant + workflow
        # + ticker dentro del payload JSONB; sin índice de expresión era barrido
        # de toda la porción del tenant (medido en lab: 40 ms a 178k corridas).
        # sqlite >= 3.38 entiende ->> igual que PG.
        Index(
            "ix_workflow_runs_tracked_ticker",
            "tenant_id",
            "workflow_name",
            text("(input_payload ->> 'ticker')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workflow_name: Mapped[str] = mapped_column(String(120))
    execution_mode: Mapped[str | None] = mapped_column(String(40), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    input_payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    steps: Mapped[list["WorkflowStepRun"]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
        order_by="WorkflowStepRun.position",
    )


class WorkflowStepRun(TenantOwnedMixin, Base, TimestampMixin):
    """One executed step inside a workflow run."""

    __tablename__ = "workflow_step_runs"
    __table_args__ = (
        UniqueConstraint(
            "run_id", "position", "attempt", name="uq_workflow_step_runs_position_attempt"
        ),
        Index("ix_workflow_step_runs_run", "run_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("workflow_runs.id", ondelete="CASCADE"))
    step_name: Mapped[str] = mapped_column(String(200))
    position: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="running")
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    result_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_class: Mapped[str | None] = mapped_column(String(120), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    run: Mapped["WorkflowRun"] = relationship(back_populates="steps")


class ProPickRun(TenantOwnedMixin, Base, TimestampMixin):
    """One execution of the ProPicks deterministic funnel (big-data stage).

    Persists the full parameter set so every candidate row is reproducible
    and runs can be diffed (in/out) for the rebalance digest.
    """

    __tablename__ = "propick_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(40), default="completed", index=True)
    funnel_version: Mapped[str] = mapped_column(String(80))
    universe_size: Mapped[int] = mapped_column(Integer, default=0)
    passed_count: Mapped[int] = mapped_column(Integer, default=0)
    top_n: Mapped[int] = mapped_column(Integer, default=20)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    candidates: Mapped[list["ProPickCandidate"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class ProPickCandidate(TenantOwnedMixin, Base, TimestampMixin):
    """Per-company funnel outcome for one run (pass and fail rows both kept:
    the failed gates are product information, not noise)."""

    __tablename__ = "propick_candidates"
    __table_args__ = (
        UniqueConstraint("run_id", "company_id", name="uq_propick_candidates_run_company"),
        Index("ix_propick_candidates_run_score", "run_id", "score"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("propick_runs.id", ondelete="CASCADE"), index=True
    )
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    passed: Mapped[bool] = mapped_column(default=False)
    rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    failed_gates: Mapped[list[str]] = mapped_column(JSON, default=list)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    coverage: Mapped[dict] = mapped_column(JSON, default=dict)

    run: Mapped["ProPickRun"] = relationship(back_populates="candidates")


class InferredInput(TenantOwnedMixin, Base, TimestampMixin):
    """Input INFERIDO: estimacion con base explicita y URLs web.

    Nunca es un fact ni un dato oficial. El motor solo lo usa si trae base y al
    menos una URL https; lo validan el servicio y el motor.

    Estimacion privada del tenant creador. Una empresa sigue siendo global,
    pero sus inferencias no se comparten. Filas legacy sin autor se conservan
    para recuperacion auditada y no son visibles en sesiones normales.
    """

    __tablename__ = "inferred_inputs"
    __table_args__ = (
        Index("ix_inferred_inputs_company_key", "company_id", "input_key"),
        Index("ix_inferred_inputs_tenant_company_key", "tenant_id", "company_id", "input_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    input_key: Mapped[str] = mapped_column(String(80))
    value: Mapped[Decimal] = mapped_column(Numeric(24, 8))
    unit: Mapped[str] = mapped_column(String(40), default="decimal")
    base: Mapped[str] = mapped_column(Text)
    source_urls: Mapped[list[str]] = mapped_column(JSON, default=list)
    origin: Mapped[str] = mapped_column(String(20), default="llm")


class InstrumentReference(Base, TimestampMixin):
    """Referencia normalizada de instrumentos (ticker/FIGI/ISIN/sector).

    Seed idempotente desde FinanceDatabase (CSV comunitario, MIT) con
    normalizacion opcional via OpenFIGI. El resolver la consulta primero;
    si no hay fila, el fallback de sufijos funciona exacto igual que hoy.

    Honestidad: si FinanceDatabase no trae un campo, la columna es NULL
    (fuente sin dato), nunca "Unknown" ni cadena vacia. NULL significa
    "la fuente no lo declara"; los consumidores deben tratarlo como
    desconocido con motivo explicito, no inventar un sector.

    Unicidad: UNIQUE(ticker_normalized). FIGI/ISIN/composite llevan indices
    NO unicos a proposito: un FIGI agrupa varios venues (FIGIs distintos
    por bolsa comparten compositeFIGI) y un renombre por corporate action
    conserva el FIGI (fila vieja + fila nueva con el mismo FIGI). Un
    UNIQUE(figi) rechazaria justo el historial de renombres que esta tabla
    existe para soportar; la identidad estable se resuelve por igualdad de
    FIGI, no por unicidad.
    """

    __tablename__ = "instrument_references"
    __table_args__ = (
        UniqueConstraint("ticker_normalized", name="uq_instrument_ref_ticker"),
        Index("ix_instrument_ref_ticker", "ticker_normalized"),
        Index("ix_instrument_ref_figi", "figi"),
        Index("ix_instrument_ref_composite_figi", "composite_figi"),
        Index("ix_instrument_ref_isin", "isin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker_normalized: Mapped[str] = mapped_column(String(40))
    figi: Mapped[str | None] = mapped_column(String(12), nullable=True)
    composite_figi: Mapped[str | None] = mapped_column(String(12), nullable=True)
    shareclass_figi: Mapped[str | None] = mapped_column(String(12), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(12), nullable=True)
    cusip: Mapped[str | None] = mapped_column(String(9), nullable=True)
    sedol: Mapped[str | None] = mapped_column(String(7), nullable=True)
    name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    exchange: Mapped[str | None] = mapped_column(String(20), nullable=True)
    mic: Mapped[str | None] = mapped_column(String(4), nullable=True)
    sector: Mapped[str | None] = mapped_column(String(120), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(160), nullable=True)
    country: Mapped[str | None] = mapped_column(String(120), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    as_of: Mapped[_DateT] = mapped_column(Date, default=date.today)
    source: Mapped[str] = mapped_column(String(80), default="financedatabase")


class InvestorPosition(TenantOwnedMixin, Base, TimestampMixin):
    """Posicion de un inversor publico con fuente y fecha (no 13F: 13D, Form 3/4...).

    Cada dato lleva etiqueta OFICIAL / INFERIDO / SIN DATOS y su fecha. Los
    campos sin fuente quedan en NULL (= SIN DATOS); nunca se rellenan.
    """

    __tablename__ = "investor_positions"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "investor_slug", "issuer_cik", "security_title", "as_of",
            name="uq_investor_position",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    investor_slug: Mapped[str] = mapped_column(String(60), index=True)
    issuer_name: Mapped[str] = mapped_column(String(200))
    issuer_cik: Mapped[str] = mapped_column(String(10), default="")
    ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    security_title: Mapped[str] = mapped_column(String(150), default="")
    shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    ownership_pct: Mapped[Decimal | None] = mapped_column(Numeric(9, 4), nullable=True)
    value_usd: Mapped[Decimal | None] = mapped_column(Numeric(24, 2), nullable=True)
    label: Mapped[str] = mapped_column(String(12), default="OFICIAL")
    value_label: Mapped[str] = mapped_column(String(12), default="SIN_DATOS")
    as_of: Mapped[date] = mapped_column(Date)
    source_form: Mapped[str] = mapped_column(String(20), default="")
    accession_number: Mapped[str] = mapped_column(String(25), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class InvestorMovement(TenantOwnedMixin, Base, TimestampMixin):
    """Movimiento declarado (Form 4 / Form 3 / 13D) de un inversor publico."""

    __tablename__ = "investor_movements"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id", "investor_slug", "accession_number", "line_no",
            name="uq_investor_movement",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    investor_slug: Mapped[str] = mapped_column(String(60), index=True)
    accession_number: Mapped[str] = mapped_column(String(25))
    line_no: Mapped[int] = mapped_column(default=0)
    issuer_name: Mapped[str] = mapped_column(String(200))
    ticker: Mapped[str | None] = mapped_column(String(20), nullable=True)
    movement_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    filing_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    action: Mapped[str] = mapped_column(String(20), default="otro")
    transaction_code: Mapped[str] = mapped_column(String(4), default="")
    shares: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    price_usd: Mapped[Decimal | None] = mapped_column(Numeric(20, 6), nullable=True)
    shares_after: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    label: Mapped[str] = mapped_column(String(12), default="OFICIAL")
    source_form: Mapped[str] = mapped_column(String(20), default="")
    source_url: Mapped[str] = mapped_column(String(500), default="")
    note: Mapped[str] = mapped_column(Text, default="")


class EtfHolding(Base):
    """Posicion de un ETF tematico segun el fichero oficial de holdings del
    emisor (global, no por tenant). Solo tickers de renta variable con peso y
    fecha de corte (as_of) publicados por el emisor; nada inferido."""

    __tablename__ = "etf_holdings"
    __table_args__ = (UniqueConstraint("etf", "ticker", name="uq_etf_holding"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    etf: Mapped[str] = mapped_column(String(12), index=True)
    ticker: Mapped[str] = mapped_column(String(12), index=True)
    weight_pct: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    as_of: Mapped[_DateT] = mapped_column(Date)
    source_url: Mapped[str] = mapped_column(Text)


class TenantLLMSettings(TenantOwnedMixin, Base, TimestampMixin):
    """Proveedor/modelo/clave LLM propios de un tenant.

    ``tenant_id`` es unico: una fila por tenant, borrada en cascada con el
    tenant. La clave NUNCA se guarda en claro: solo el sobre cifrado y los
    ultimos cuatro caracteres para poder mostrarla en ajustes.

    Hereda ``TenantOwnedMixin``: la sesion filtra las SELECT de entidad por
    tenant, asigna el tenant a las filas nuevas y rechaza reasignarlo. La
    columna ``tenant_id`` se redeclara aqui (NOT NULL + ON DELETE CASCADE),
    por lo que el esquema de la migracion 0081 no cambia.
    """

    __tablename__ = "tenant_llm_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", name="uq_tenant_llm_settings_tenant"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(40), default="opencode-go")
    base_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    model: Mapped[str] = mapped_column(String(200), default="deepseek-v4.1-flash")
    fallback_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reasoning_effort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_last4: Mapped[str | None] = mapped_column(String(8), nullable=True)
    key_version: Mapped[int] = mapped_column(Integer, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)



class TenantProviderSettings(TenantOwnedMixin, Base, TimestampMixin):
    """Clave propia de un tenant para una fuente de DATOS (BYOK de fuentes).

    Una fila por (tenant, provider_id); ``provider_id`` pertenece al catalogo
    cerrado de ``app.services.provider_catalog``. La clave NUNCA se guarda en
    claro: solo el sobre cifrado (misma Fernet/MultiFernet que los ajustes
    LLM) y los ultimos cuatro caracteres para mostrarla en ajustes. La FK
    borra en cascada con el tenant. El conector sigue usando la clave global
    hasta que su fase de migracion lo cablee: guardar la clave no la activa.
    """

    __tablename__ = "tenant_provider_settings"
    __table_args__ = (
        UniqueConstraint("tenant_id", "provider_id", name="uq_tenant_provider_settings"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[str] = mapped_column(String(40), nullable=False)
    api_key_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_key_last4: Mapped[str | None] = mapped_column(String(8), nullable=True)
    # Par clave+secreto (Alpaca): el secreto va cifrado en su propia
    # columna con la misma Fernet; null en las fuentes de clave unica.
    api_secret_ciphertext: Mapped[str | None] = mapped_column(Text, nullable=True)
    api_secret_last4: Mapped[str | None] = mapped_column(String(8), nullable=True)
    key_version: Mapped[int] = mapped_column(Integer, default=1)

class PrivacyAuditEvent(Base):
    """Auditoria de operaciones de privacidad que debe sobrevivir al borrado.

    No es tenant-owned a proposito: el evento de ``account.delete`` tiene que
    seguir existiendo despues de eliminar la fila de ``tenants``. Solo guarda
    identificadores externos (nunca email, documentos ni contenido) y un
    detalle agregado sin datos personales.
    """

    __tablename__ = "privacy_audit_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_type: Mapped[str] = mapped_column(String(60), index=True)
    tenant_external_id: Mapped[str | None] = mapped_column(
        String(160), nullable=True, index=True
    )
    user_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class AuditLog(Base):
    """Registro inmutable de auditoria para operaciones criticas del sistema.

    Fulfills: VAL-DB-008
    Append-only: las filas nunca se actualizan ni se eliminan.
    """

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(
        ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True
    )
    user_id: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), index=True)
    resource_type: Mapped[str] = mapped_column(String(80), index=True)
    resource_id: Mapped[str | None] = mapped_column(String(160), nullable=True)
    before_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    after_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class ManagementAlignmentSnapshot(TenantOwnedMixin, Base, TimestampMixin):
    """Research-only evidence. Never an input to valuation, thesis or DCA."""
    __tablename__ = "management_alignment_snapshots"
    __table_args__ = (UniqueConstraint("tenant_id", "company_id", name="uq_alignment_tenant_company"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)


class ThesisVote(TenantOwnedMixin, Base, TimestampMixin):
    """«Me sirve» sobre una version PUBLICADA de tesis. Solo lectura de la tesis:
    nunca entra en valoracion, puerta de publicacion ni texto. ``holds_position``
    se calcula en servidor al votar; el cliente no lo envia."""
    __tablename__ = "thesis_votes"
    __table_args__ = (
        UniqueConstraint("thesis_version_id", "tenant_id", "user_id", name="uq_thesis_vote_voter"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int] = mapped_column(ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(160))
    holds_position: Mapped[bool] = mapped_column(Boolean, default=False)


class CompanyPost(TenantOwnedMixin, Base, TimestampMixin):
    """Opinión sobre una cotizada, no sobre una versión de tesis o una posición."""
    __tablename__ = "company_posts"
    __table_args__ = (
        Index("ix_company_posts_feed", "company_id", "id"),
        Index("ix_company_posts_actor", "tenant_id", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(160))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"))
    reply_to_id: Mapped[int | None] = mapped_column(ForeignKey("company_posts.id", ondelete="SET NULL"), index=True)
    # Un borrado de cuenta no debe borrar las respuestas de otros ni
    # presentarlas como opiniones sueltas. No se guarda una copia de la cita.
    is_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    author_username: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(String(280))
    status: Mapped[str] = mapped_column(String(20), default="visible")
    # P6: publicación vinculada a una tesis PUBLICADA de la misma empresa
    # (propia o compartida en solo lectura) y/o a una evidencia externa
    # https. Nunca a una posición ni a una tesis sin publicar: el servicio
    # lo valida al publicar y el borrado limpia ambos vínculos.
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    evidence_url: Mapped[str | None] = mapped_column(String(500), nullable=True)


class SharedList(TenantOwnedMixin, Base, TimestampMixin):
    """Lista compartible / cartera modelo (P6): foto congelada de símbolos
    y, en carteras modelo, pesos en porcentaje. Nunca importes, cantidades
    ni costes: el peso es lo único que sale de la cartera del autor.

    El enlace es un secreto portador como el de tesis: solo se guarda su
    SHA-256 y revocar deja la URL en 404. ``visibility=community`` la lista
    además en la biblioteca de Comunidad para miembros; ``link`` solo la
    abre quien tiene la URL. Copiarla añade símbolos a la watchlist de
    quien copia, nunca posiciones.
    """
    __tablename__ = "shared_lists"
    __table_args__ = (
        Index("ix_shared_lists_owner", "tenant_id", "user_id", "created_at"),
        Index("ix_shared_lists_community", "visibility", "revoked_at", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    author_username: Mapped[str] = mapped_column(String(20))
    kind: Mapped[str] = mapped_column(String(20))  # watchlist | model
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(280), default="")
    visibility: Mapped[str] = mapped_column(String(20), default="link")  # link | community
    items: Mapped[list] = mapped_column(JSON, default=list)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CommunityProfile(TenantOwnedMixin, Base, TimestampMixin):
    """Perfil inversor opt-in: privado por defecto, sin fila no hay perfil.

    La fila solo nace cuando el titular guarda sus ajustes de perfil y
    ambos interruptores nacen apagados: ``profile_public`` abre la pagina
    ``/comunidad/inversor/<username>`` (tesis publicadas y listas de
    comunidad enlazadas) y ``portfolio_public`` abre ademas la cartera en
    vivo reducida a simbolos y pesos en porcentaje, nunca importes,
    cantidades ni costes. Apagar cualquiera lo cierra al instante: la
    lectura exige el interruptor encendido en cada peticion. El username
    es el nombre publico firmado, congelado al guardar; si cambia, el
    siguiente guardado lo actualiza y el nombre anterior deja de resolver.
    """
    __tablename__ = "community_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", name="uq_community_profile_owner"),
        UniqueConstraint("username", name="uq_community_profile_username"),
        Index("ix_community_profiles_public", "profile_public", "updated_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    username: Mapped[str] = mapped_column(String(20), index=True)
    bio: Mapped[str] = mapped_column(String(280), default="")
    profile_public: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)
    portfolio_public: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default="false", nullable=False)



class CommunityAliasProjection(Base):
    """Sombra por perfil, nunca autoridad del nombre ni opt-in de publicación."""

    __tablename__ = "community_alias_projections"
    __table_args__ = (
        CheckConstraint("owner_revision >= 1", name="ck_community_alias_owner_revision"),
        CheckConstraint("(alias IS NULL AND slot_version IS NULL) OR "
                        "(alias IS NOT NULL AND slot_version IS NOT NULL AND slot_version >= 1)",
                        name="ck_community_alias_slot_version"),
    )

    profile_id: Mapped[int] = mapped_column(
        ForeignKey("community_profiles.id", ondelete="CASCADE"), primary_key=True,
    )
    alias: Mapped[str | None] = mapped_column(String(20))
    owner_revision: Mapped[int] = mapped_column(BigInteger)
    slot_version: Mapped[int | None] = mapped_column(BigInteger)


class FinancialGoal(TenantOwnedMixin, Base, TimestampMixin):
    """Objetivo financiero con progreso declarado (P6).

    ``current_amount`` lo declara el usuario: no se deduce de la cartera
    (una cartera puede financiar varios objetivos y fingir la asignación
    sería inventar). El progreso es current/target, acotado a [0, 1] solo
    para pintar; el importe real se muestra tal cual.
    """
    __tablename__ = "financial_goals"
    __table_args__ = (
        Index("ix_financial_goals_owner", "tenant_id", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(120))
    target_amount: Mapped[Decimal] = mapped_column(Numeric(24, 2))
    current_amount: Mapped[Decimal] = mapped_column(Numeric(24, 2), default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(10), default="EUR")
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)


class CompanyPostReport(TenantOwnedMixin, Base, TimestampMixin):
    __tablename__ = "company_post_reports"
    __table_args__ = (
        UniqueConstraint("post_id", "tenant_id", name="uq_company_report_tenant"),
        Index("ix_company_reports_actor", "tenant_id", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(160))
    post_id: Mapped[int] = mapped_column(ForeignKey("company_posts.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(20))
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)


class CompanyPostVote(TenantOwnedMixin, Base, TimestampMixin):
    """Voto «útil» de un miembro a una opinión ajena. La reputación del autor
    se deriva de estos votos sobre publicaciones visibles: no hay contador
    guardado que pueda desincronizarse al ocultar, retirar o borrar cuenta."""
    __tablename__ = "company_post_votes"
    __table_args__ = (
        UniqueConstraint("post_id", "tenant_id", name="uq_company_vote_tenant"),
        Index("ix_company_votes_actor", "tenant_id", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(160))
    post_id: Mapped[int] = mapped_column(ForeignKey("company_posts.id", ondelete="CASCADE"))


class CompanyForumSanction(Base, TimestampMixin):
    """Pausa temporal para publicar en el foro, impuesta por el propietario.

    Sin TenantOwnedMixin a propósito: la fila la crea el propietario sobre el
    tenant sancionado (tenant_id es el sujeto, no el autor de la fila) y el
    guard de escritura entre tenants la rechazaría. Toda lectura filtra por
    el par (tenant_id, user_id) sancionado de forma explícita. Viaja en el
    export del sancionado y su borrado de cuenta la purga por tenant_id.
    """
    __tablename__ = "company_forum_sanctions"
    __table_args__ = (
        Index("ix_company_sanctions_subject", "tenant_id", "user_id", "until"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String(160))
    post_id: Mapped[int | None] = mapped_column(
        ForeignKey("company_posts.id", ondelete="SET NULL"), nullable=True)
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str] = mapped_column(String(40), default="moderacion")


class ThesisComment(TenantOwnedMixin, Base, TimestampMixin):
    """Comentario corto de un titular sobre una tesis PUBLICADA. Opinion no
    verificada: nunca entra en valoracion, puerta de publicacion ni texto."""
    __tablename__ = "thesis_comments"
    __table_args__ = (
        UniqueConstraint("thesis_version_id", "tenant_id", "user_id", name="uq_thesis_comment_author"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    thesis_version_id: Mapped[int] = mapped_column(ForeignKey("thesis_versions.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    user_id: Mapped[str] = mapped_column(String(160))
    body: Mapped[str] = mapped_column(String(280))
    # Nombre publico congelado al crear (fase 3): NULL en comentarios antiguos,
    # que siguen mostrando el seudonimo por empresa.
    author_username: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="visible", index=True)  # visible|hidden|removed
    hidden_reason: Mapped[str | None] = mapped_column(String(40), nullable=True)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThesisCommentReport(TenantOwnedMixin, Base, TimestampMixin):
    """Reporte de un comentario. Uno por (comentario, tenant del que reporta):
    varias cuentas de un mismo tenant cuentan como un solo reporte."""
    __tablename__ = "thesis_comment_reports"
    __table_args__ = (
        UniqueConstraint("comment_id", "tenant_id", name="uq_thesis_comment_report_tenant"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    comment_id: Mapped[int] = mapped_column(ForeignKey("thesis_comments.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str] = mapped_column(String(160))
    reason: Mapped[str] = mapped_column(String(20))
    reporter_is_holder: Mapped[bool] = mapped_column(Boolean, default=False)


class ThesisInvestorFollow(TenantOwnedMixin, Base, TimestampMixin):
    """Seguimiento de un inversor con nombre publico (fase 3 comunidad). La
    identidad del seguido es el par (tenant, usuario), no el nombre: cambiar
    de nombre no rompe el follow. Sin notificaciones ni contadores."""
    __tablename__ = "thesis_investor_follows"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "followed_tenant_id", "followed_user_id",
                         name="uq_thesis_investor_follow_pair"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    followed_tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    followed_user_id: Mapped[str] = mapped_column(String(160))


class ThesisInvestorFollowEvent(TenantOwnedMixin, Base, TimestampMixin):
    """Alta de seguimiento (fase 3): cada follow nuevo queda registrado aunque
    luego se deshaga, para que el tope diario no se eluda con ciclos de
    follow/unfollow. Privacidad: NO guarda a quien se siguio; solo tenant,
    usuario y fecha, que es lo unico que el tope necesita."""
    __tablename__ = "thesis_investor_follow_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))


class ThesisCollection(TenantOwnedMixin, Base, TimestampMixin):
    """Coleccion personal de tesis publicadas (social). Privada por defecto;
    ``visibility=public`` la lista en Comunidad con solo ticker y version,
    nunca posiciones ni importes del autor."""
    __tablename__ = "thesis_collections"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "name", name="uq_thesis_collection_name"),
        Index("ix_thesis_collections_public", "visibility", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    name: Mapped[str] = mapped_column(String(80))
    description: Mapped[str] = mapped_column(String(280), default="")
    visibility: Mapped[str] = mapped_column(String(20), default="private")  # private|public
    author_username: Mapped[str | None] = mapped_column(String(20), nullable=True)


class ThesisCollectionItem(TenantOwnedMixin, Base, TimestampMixin):
    """Una empresa guardada en una coleccion, anclada a la version vista."""
    __tablename__ = "thesis_collection_items"
    __table_args__ = (
        UniqueConstraint("collection_id", "company_id", name="uq_thesis_collection_item_company"),
        Index("ix_thesis_collection_items_company", "company_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    collection_id: Mapped[int] = mapped_column(ForeignKey("thesis_collections.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True, index=True)
    saved_version: Mapped[int] = mapped_column(Integer, default=1)


class ThesisSubscription(TenantOwnedMixin, Base, TimestampMixin):
    """Seguir las actualizaciones de la tesis de una empresa. La linea base
    es la version publicada vista al suscribirse: solo se avisa de versiones
    publicadas posteriores, nunca de borradores ajenos."""
    __tablename__ = "thesis_subscriptions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "company_id", name="uq_thesis_subscription_company"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    baseline_thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True)
    baseline_version: Mapped[int] = mapped_column(Integer, default=0)
    last_notified_thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True)


class ThesisSocialNotification(TenantOwnedMixin, Base, TimestampMixin):
    """Aviso social en la propia bandeja. Se materializa al leer la bandeja
    (el destinatario crea sus filas): asi ningun evento escribe en el tenant
    de otro y ``dedup_key`` hace la materializacion idempotente."""
    __tablename__ = "thesis_social_notifications"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "dedup_key", name="uq_thesis_social_notification_dedup"),
        Index("ix_thesis_social_notifications_inbox", "tenant_id", "user_id", "read_at", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(40))  # thesis_update|author_comment|proposal_received|proposal_decided
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True)
    thesis_version_id: Mapped[int | None] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="SET NULL"), nullable=True)
    dedup_key: Mapped[str] = mapped_column(String(160))
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(500), default="")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThesisFork(TenantOwnedMixin, Base, TimestampMixin):
    """Fork de una tesis publicada: copia como borrador propio editable.
    La procedencia queda aqui; el borrador no se publica solo ni hereda
    votos, comentarios ni la puerta de publicacion de la original."""
    __tablename__ = "thesis_forks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "user_id", "source_thesis_version_id", name="uq_thesis_fork_source"),
        Index("ix_thesis_forks_source", "source_thesis_version_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    source_thesis_version_id: Mapped[int] = mapped_column(ForeignKey("thesis_versions.id", ondelete="CASCADE"))
    source_version: Mapped[int] = mapped_column(Integer)
    fork_thesis_version_id: Mapped[int] = mapped_column(
        ForeignKey("thesis_versions.id", ondelete="CASCADE"), unique=True)


class ThesisImprovementProposal(TenantOwnedMixin, Base, TimestampMixin):
    """Propuesta de mejora sobre una tesis publicada ajena (o propia).
    ``tenant_id``/``user_id`` son el proponente; ``target_tenant_id`` es el
    tenant dueno de la tesis, el unico que puede aceptar o rechazar. El
    texto es opinion del proponente: no entra en la tesis hasta que el
    dueno lo incorpore regenerando o editando su borrador."""
    __tablename__ = "thesis_improvement_proposals"
    __table_args__ = (
        Index("ix_thesis_proposals_target", "target_tenant_id", "status", "created_at"),
        Index("ix_thesis_proposals_thesis", "thesis_version_id", "status"),
        Index("ix_thesis_proposals_author", "tenant_id", "user_id", "created_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    author_username: Mapped[str] = mapped_column(String(20))
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id"), index=True)
    thesis_version_id: Mapped[int] = mapped_column(ForeignKey("thesis_versions.id", ondelete="CASCADE"))
    target_tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(2000))
    section_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)  # pending|accepted|rejected
    decision_note: Mapped[str] = mapped_column(String(500), default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ThesisCommentLike(TenantOwnedMixin, Base, TimestampMixin):
    """«Me gusta» a un comentario de tesis. Unico por comentario y usuario;
    no se puede dar like al comentario propio."""
    __tablename__ = "thesis_comment_likes"
    __table_args__ = (
        UniqueConstraint("comment_id", "tenant_id", "user_id", name="uq_thesis_comment_like_user"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(String(160))
    comment_id: Mapped[int] = mapped_column(ForeignKey("thesis_comments.id", ondelete="CASCADE"), index=True)



class ErrorEvent(Base, TimestampMixin):
    """Una fila por firma de error (autoarreglo de bugs): contador y ultima vez.

    Sin datos de usuario ni de tenant: solo componente, ruta (sin query), tipo,
    mensaje y traceback ya redactados con ``redact_secrets`` y acotados.
    ``status``: nuevo | en_curso | resuelto | reabierto | ignorado. Una
    reaparicion de un error resuelto lo pasa a ``reabierto`` (regresion).
    ``resolved_at`` lo escribe quien marca ``resuelto`` (el piloto);
    ``last_notified_at`` lo escribe el vigilante al avisar por Telegram."""

    __tablename__ = "error_events"
    __table_args__ = (
        UniqueConstraint("signature", name="uq_error_events_signature"),
        Index("ix_error_events_status_last_seen", "status", "last_seen"),
        CheckConstraint("component in ('back','front','worker')", name="ck_error_events_component"),
        CheckConstraint(
            "status in ('nuevo','en_curso','resuelto','reabierto','ignorado')",
            name="ck_error_events_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    signature: Mapped[str] = mapped_column(String(64))
    component: Mapped[str] = mapped_column(String(10))
    route: Mapped[str | None] = mapped_column(String(300), nullable=True)
    error_type: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text, default="")
    traceback: Mapped[str] = mapped_column(Text, default="")
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    count: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="nuevo")
    pr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Solo errores del front: ultimo build (SHA), clase de dispositivo y digest.
    build: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ua_class: Mapped[str | None] = mapped_column(String(10), nullable=True)
    digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ErrorEventBucket(Base):
    """Ocurrencias de una firma por cubo de 5 min (serie temporal del vigilante).

    Sin FK: ``signature`` es la clave natural y el hook de escritura no necesita
    leer la fila antes. El vigilante purga los cubos de mas de 48 h."""

    __tablename__ = "error_event_buckets"

    signature: Mapped[str] = mapped_column(String(64), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class ErrorWatchState(Base):
    """Estado minimo del vigilante (avisos del dia, resumen por hora, reintentos)."""

    __tablename__ = "error_watch_state"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[str] = mapped_column(String(200), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
