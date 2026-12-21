from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from app.core.tenancy import tenant_filters
from app.models import FXRate, Portfolio, Position
from app.valuation.currency import is_currency_code, normalize_currency

# Divisa de la declaracion (IRPF, Modelo 720): euros al tipo BCE de cada fecha,
# sea cual sea la divisa base de la cartera.
TAX_CURRENCY = "EUR"

#: Antigüedad máxima del tipo de cambio aceptado para una operación. El BCE
#: no publica en fines de semana ni festivos TARGET (Navidad, Año Nuevo,
#: Viernes Santo, Lunes de Pascua, 1 de mayo): el hueco más largo entre dos
#: publicaciones es de 4 días (Viernes Santo → martes de Pascua). 7 días da
#: margen sin aceptar un tipo de otra semana.
MAX_FX_AGE_DAYS = 7


def is_rate_fresh(rate_date: date | None, *, as_of: date, max_age_days: int) -> bool:
    """True si ``rate_date`` cae dentro de la ventana aceptada para ``as_of``.

    La ventana se mide contra la fecha de la operación (no contra hoy): un
    tipo de 2024 no vale para una compra de 2026 aunque sea el último guardado.
    """
    return rate_date is not None and 0 <= (as_of - rate_date).days <= max_age_days


def rate_not_older_than(
    table: dict[tuple[str, str], list[tuple[date, Decimal]]],
    *,
    quote_currency: str,
    base_currency: str,
    as_of: date,
    max_age_days: int = MAX_FX_AGE_DAYS,
) -> Decimal | None:
    """Último tipo de ``table`` en o antes de ``as_of``, sin tipos caducados.

    Es la resolución point-in-time de :meth:`PortfolioFXService.rate_from_table`
    con una ventana máxima. Si el tipo más reciente es más antiguo que
    ``max_age_days`` no se usa: el importe en base queda desconocido (None)
    en vez de convertirse con un tipo de otra semana o de otro año.
    """
    return PortfolioFXService.rate_from_table(
        table,
        quote_currency=quote_currency,
        base_currency=base_currency,
        as_of=as_of,
        max_age_days=max_age_days,
    )


def currency_key(raw: str) -> str:
    """Injective monetary-unit key: GBP and GBp must never collide."""
    major, divisor = normalize_currency(raw)
    if major is None:
        # Missing is a distinct key, never a guessed ISO currency. Preserve
        # the pure helper contract for incomplete imported data.
        return ""
    return major if divisor == 1 else f"{major}/{divisor}"


def needs_stored_position_fx_check(position: Position, base_currency: str) -> bool:
    """Only a dated stored cross-currency conversion can be stale."""
    quote = position.currency or ""
    return bool(
        quote and position.fx_rate is not None and position.as_of is not None
        and not position.valuation_hold_reason
        and normalize_currency(quote)[0] != normalize_currency(base_currency)[0]
    )


def checked_stored_position_fx(
    position: Position, base_currency: str, table: dict[tuple[str, str], list[tuple]],
) -> tuple[dict | None, bool]:
    """Return (matching canonical quote, stale flag), never revalue the position."""
    if not needs_stored_position_fx_check(position, base_currency):
        return None, False
    found = PortfolioFXService.rate_from_table_with_provenance(
        table, quote_currency=position.currency, base_currency=base_currency,
        as_of=position.as_of, max_age_days=MAX_FX_AGE_DAYS,
    )
    stored = Decimal(str(position.fx_rate))
    if found is not None and abs(found["rate"] - stored) <= abs(stored) * Decimal("0.000001"):
        return found, False
    return None, True


class PortfolioFXService:
    """Tenant-scoped portfolio configuration and point-in-time FX lookup."""

    def portfolio(self, db: Session) -> Portfolio | None:
        return db.scalar(
            select(Portfolio)
            .where(Portfolio.is_default.is_(True))
            .order_by(Portfolio.id)
            .limit(1)
        )

    def base_currency(self, db: Session) -> str:
        portfolio = self.portfolio(db)
        return (portfolio.base_currency if portfolio else "EUR").upper()

    def ensure_portfolio(self, db: Session) -> Portfolio:
        portfolio = self.portfolio(db)
        if portfolio is None:
            # Un usuario pudo crear una cartera llamada «Main» antes de que
            # existiera la predeterminada. La unicidad (tenant, name) hacía que
            # cada escritura posterior fallara al insertar otra «Main». Se
            # reutiliza y se promociona a predeterminada.
            existing = db.scalar(
                select(Portfolio)
                .where(Portfolio.name == "Main")
                .order_by(Portfolio.id)
                .limit(1)
            )
            if existing is not None:
                existing.is_default = True
                db.flush()
                return existing
            portfolio = Portfolio(name="Main", base_currency="EUR", is_default=True)
            db.add(portfolio)
            db.flush()
        return portfolio

    def set_base_currency(self, db: Session, currency: str) -> Portfolio:
        normalized = currency.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Base currency must be a three-letter ISO currency")
        portfolio = self.ensure_portfolio(db)
        portfolio.base_currency = normalized
        db.flush()
        return portfolio

    def rate(
        self,
        db: Session,
        *,
        quote_currency: str,
        base_currency: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> Decimal | None:
        found = self.rate_with_provenance(
            db,
            quote_currency=quote_currency,
            base_currency=base_currency,
            as_of=as_of,
            max_age_days=max_age_days,
        )
        return found["rate"] if found else None

    def rate_with_provenance(
        self,
        db: Session,
        *,
        quote_currency: str,
        base_currency: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> dict | None:
        """Misma seleccion que ``rate`` (unica implementacion): ultima tasa
        con rate_date <= as_of. Entre la ultima fila directa y la ultima
        inversa gana la de fecha mas reciente (en empate, la directa): una
        directa vieja no tapa una inversa de ayer. Dentro de cada sentido,
        rate_date desc y created_at desc. Devuelve la tasa efectiva y su
        procedencia: rate_date y source de la fila usada y direction
        ("same", "direct" o "inverse"; en inversa rate = 1 / fila.rate).

        ``max_age_days`` es opcional para no romper lecturas de series
        historicas (p. ej. backfill); cuando se pasa, un tipo mas antiguo que
        la ventana se descarta y la operacion queda sin tipo (None)."""
        quote, quote_divisor = normalize_currency(quote_currency)
        base, base_divisor = normalize_currency(base_currency)
        factor = Decimal(base_divisor) / Decimal(quote_divisor)
        if quote_divisor != 1 or base_divisor != 1:
            found = self.rate_with_provenance(
                db,
                quote_currency=quote or "",
                base_currency=base or "",
                as_of=as_of,
                max_age_days=max_age_days,
            )
            return {**found, "rate": found["rate"] * factor} if found else None
        if quote == base:
            return {
                "rate": Decimal("1"),
                "rate_date": None,
                "source": None,
                "direction": "same",
            }
        direct = db.scalar(
            select(FXRate)
            .where(
                FXRate.base_currency == base,
                FXRate.quote_currency == quote,
                FXRate.rate_date <= as_of,
            )
            .order_by(desc(FXRate.rate_date), desc(FXRate.created_at))
            .limit(1)
        )
        inverse = db.scalar(
            select(FXRate)
            .where(
                FXRate.base_currency == quote,
                FXRate.quote_currency == base,
                FXRate.rate_date <= as_of,
            )
            .order_by(desc(FXRate.rate_date), desc(FXRate.created_at))
            .limit(1)
        )
        if not (inverse and inverse.rate):
            inverse = None
        if direct and not direct.rate:
            direct = None
        if (
            direct
            and max_age_days is not None
            and not is_rate_fresh(direct.rate_date, as_of=as_of, max_age_days=max_age_days)
        ):
            direct = None
        if (
            inverse
            and max_age_days is not None
            and not is_rate_fresh(inverse.rate_date, as_of=as_of, max_age_days=max_age_days)
        ):
            inverse = None
        if direct and not (inverse and inverse.rate_date > direct.rate_date):
            return {
                "rate": direct.rate,
                "rate_date": direct.rate_date,
                "source": direct.source,
                "direction": "direct",
            }
        if inverse:
            return {
                "rate": Decimal("1") / inverse.rate,
                "rate_date": inverse.rate_date,
                "source": inverse.source,
                "direction": "inverse",
            }
        return None

    @staticmethod
    def latest_point_from_table(
        table: dict[tuple[str, str], list[tuple]],
        *,
        base: str,
        quote: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> tuple[date, Decimal, bool] | None:
        """Ultimo punto <= as_of del par (base, quote) en ``fx_table``.

        Devuelve (rate_date, rate_de_la_fila, invertida). Como
        :meth:`rate_with_provenance`: entre la ultima fila directa y la
        ultima inversa (con tipo no nulo) gana la de fecha mas reciente, y en
        empate la directa. ``base``/``quote`` ya normalizados (mayusculas).
        Con ``max_age_days`` los puntos fuera de la ventana se ignoran.
        """
        point = PortfolioFXService._latest_point_with_source(
            table, base=base, quote=quote, as_of=as_of, max_age_days=max_age_days
        )
        return point[:3] if point is not None else None

    @staticmethod
    def _latest_point_with_source(
        table: dict[tuple[str, str], list[tuple]],
        *,
        base: str,
        quote: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> tuple[date, Decimal, bool, str | None] | None:
        from bisect import bisect_right

        best: tuple[date, Decimal, bool, str | None] | None = None
        for key, inverted in (((base, quote), False), ((quote, base), True)):
            series = table.get(key)
            if not series:
                continue
            idx = bisect_right(series, (as_of, Decimal("Infinity"))) - 1
            if idx < 0:
                continue
            # Las filas de fx_table llevan (fecha, tipo, fuente); las tablas
            # construidas a mano en lecturas historicas pueden no llevarla.
            rate_date, rate = series[idx][0], series[idx][1]
            source = series[idx][2] if len(series[idx]) > 2 else None
            if not rate:
                continue
            if (
                max_age_days is not None
                and not is_rate_fresh(rate_date, as_of=as_of, max_age_days=max_age_days)
            ):
                continue
            if best is None or rate_date > best[0]:
                best = (rate_date, rate, inverted, source)
        return best

    def fx_table(
        self,
        db: Session,
        *,
        currencies: set[str] | list[str],
        base_currency: str,
        as_of_max: date,
    ) -> dict[tuple[str, str], list[tuple[date, Decimal, str | None]]]:
        """Tabla FX (una query) para resolución point-in-time por fila.

        Devuelve {(base, quote): [(rate_date, rate, source), ...]} ordenado por
        fecha ascendente; combínese con :meth:`rate_from_table` para
        replicar :meth:`rate` sin N+1 y sin filtrar futuro (lookahead).
        """
        base, _ = normalize_currency(base_currency)
        codes = {normalize_currency(str(code))[0] for code in currencies if code}
        codes.add(base)
        # Columnas, no entidades: con años de historico son miles de filas y
        # construir un objeto ORM por fila era la mayor parte del coste de
        # /api/portfolio/intelligence (que llama aqui varias veces). Una
        # consulta de columnas SI recibe el with_loader_criteria del tenant
        # (medido en SQLAlchemy 2.1.6); el predicado explicito queda como
        # segunda capa y fail-closed (mismo filtro, mismas filas).
        rows = db.execute(
            select(
                FXRate.base_currency,
                FXRate.quote_currency,
                FXRate.rate_date,
                FXRate.rate,
                FXRate.source,
            )
            .where(
                FXRate.base_currency.in_(codes),
                FXRate.quote_currency.in_(codes),
                FXRate.rate_date <= as_of_max,
                *tenant_filters(db, FXRate),
            )
            .order_by(FXRate.rate_date, FXRate.created_at)
        ).all()
        table: dict[tuple[str, str], list[tuple[date, Decimal, str | None]]] = {}
        for row_base, row_quote, rate_date, rate, source in rows:
            if rate is None:
                continue
            table.setdefault(
                (row_base.upper(), row_quote.upper()), []
            ).append((rate_date, rate, source))
        return table

    @staticmethod
    def rate_from_table_with_provenance(
        table: dict[tuple[str, str], list[tuple]],
        *,
        quote_currency: str,
        base_currency: str,
        as_of: date,
        max_age_days: int | None = MAX_FX_AGE_DAYS,
    ) -> dict | None:
        """Como ``rate_from_table`` pero con la fecha y la fuente REALES del
        tipo usado (no la fecha del saldo/precio que se convierte): es lo que
        cada pantalla declara junto a la conversion, y tiene que ser el mismo
        tipo, de la misma fuente y fecha, en Inicio, Cartera y Riesgo."""
        quote, quote_divisor = normalize_currency(quote_currency)
        base, base_divisor = normalize_currency(base_currency)
        factor = Decimal(base_divisor) / Decimal(quote_divisor)
        if quote == base:
            return {"rate": factor, "rate_date": None, "source": None, "direction": "same"}
        point = PortfolioFXService._latest_point_with_source(
            table, base=base or "", quote=quote or "", as_of=as_of, max_age_days=max_age_days
        )
        if point is None:
            return None
        rate_date, rate, inverted, source = point
        return {
            "rate": factor / rate if inverted else rate * factor,
            "rate_date": rate_date,
            "source": source,
            "direction": "inverse" if inverted else "direct",
        }

    @staticmethod
    def rate_from_table(
        table: dict[tuple[str, str], list[tuple]],
        *,
        quote_currency: str,
        base_currency: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> Decimal | None:
        """Equivalente puro en memoria de :meth:`rate` sobre ``fx_table``."""
        quote, quote_divisor = normalize_currency(quote_currency)
        base, base_divisor = normalize_currency(base_currency)
        factor = Decimal(base_divisor) / Decimal(quote_divisor)
        if quote == base:
            return factor
        point = PortfolioFXService.latest_point_from_table(
            table,
            base=base or "",
            quote=quote or "",
            as_of=as_of,
            max_age_days=max_age_days,
        )
        if point is None:
            return None
        _rate_date, rate, inverted = point
        return factor / rate if inverted else rate * factor

    def rates_for(
        self,
        db: Session,
        *,
        quote_currencies: set[str] | list[str],
        base_currency: str,
        as_of: date,
        max_age_days: int | None = None,
    ) -> dict[str, Decimal | None]:
        """Resuelve N tipos de cambio con UNA sola query (anti N+1).

        Carga todas las filas FX relevantes (directas e inversas con
        rate_date <= as_of) y elige en Python la más reciente por par,
        replicando la semántica de :meth:`rate`. Con ``max_age_days`` un
        tipo caducado no se usa (None): la valoración actual no puede
        convertir con el último tipo guardado aunque sea de otro año
        (auditoría 2026-12-15: cartera a ≈1,176 con el EUR/USD BCE en
        1,0754), igual que ya hacían ledger y fiscalidad.
        """
        quotes = {str(code) for code in quote_currencies if code}
        base_major, base_divisor = normalize_currency(base_currency)
        if all(normalize_currency(code)[0] == base_major for code in quotes):
            return {
                currency_key(code): Decimal(base_divisor) / Decimal(normalize_currency(code)[1])
                for code in quotes
            }
        table = self.fx_table(
            db, currencies=quotes, base_currency=base_currency, as_of_max=as_of
        )
        return {
            currency_key(code): self.rate_from_table(
                table,
                quote_currency=code,
                base_currency=base_currency,
                as_of=as_of,
                max_age_days=max_age_days,
            )
            for code in quotes
        }

    def upsert_rate(
        self,
        db: Session,
        *,
        base_currency: str,
        quote_currency: str,
        rate: Decimal,
        rate_date: date,
        source: str,
    ) -> FXRate:
        # Validar ANTES de upper(): el tipo por penique (GBp) no es el de la libra.
        if not all(is_currency_code(code, allow_subunits=False) for code in (base_currency, quote_currency)):
            raise ValueError("FX currencies must use three-letter ISO codes")
        base = base_currency.strip().upper()
        quote = quote_currency.strip().upper()
        if base == quote and rate != Decimal("1"):
            raise ValueError("Same-currency FX rate must equal 1")
        if rate <= 0:
            raise ValueError("FX rate must be positive")
        row = db.scalar(
            select(FXRate).where(
                FXRate.base_currency == base,
                FXRate.quote_currency == quote,
                FXRate.rate_date == rate_date,
            )
        )
        if row is None:
            row = FXRate(
                base_currency=base,
                quote_currency=quote,
                rate_date=rate_date,
            )
            db.add(row)
        row.rate = rate
        row.source = source.strip()[:80] or "manual"
        db.flush()
        return row
