"""Enrich Company master data from market-data APIs (Finnhub).

The company catalogue is a bootstrap seed, NOT the source of truth for
display names. When a Company's name is a placeholder (equals its ticker,
contains underscores, or is missing) or its exchange is unknown, we ask a
market-data API (Finnhub /stock/profile2) for the real name and metadata.
"""
from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Company

logger = logging.getLogger(__name__)

_PLACEHOLDER_EXCHANGES = {None, "", "UNKNOWN", "UNKNOWN_EXCHANGE"}

_PLACEHOLDER_SECTORS = {None, "", "Unknown", "UNKNOWN"}

# Enfriamiento entre intentos de enriquecimiento desde /companies/ensure:
# una ficha cuya industria Finnhub no esta en el mapa (p. ej. "Holding
# Companies") nunca se clasifica, y sin marca cada ensure volvia a llamar a
# Finnhub para siempre. El barrido manual (enrich_all) lo ignora: es el
# operador quien fuerza.
ENRICH_RETRY_COOLDOWN = timedelta(days=7)

# Mapeo declarado (GICS de 11 sectores) de los valores de `finnhubIndustry`
# observados en nuestro universo. Finnhub no expone sector: esto es una
# heuristica explicita y revisable, no un dato de la API.
# Regla de inclusion: solo entradas con una lectura GICS unica a nivel de
# sector. Los dos que senalo el auditor son correctos: "Retail" es el
# industry group GICS Retailing (sector Consumer Discretionary: ahi esta
# Amazon) y "Communications" es la industria Finnhub Communications
# Equipment (CSCO, ANET...), sector Information Technology. Las entradas
# ambiguas (p. ej. Finnhub "Consumer products", que mezcla Staples y
# Discretionary, o "Building", que mezcla Building Products y homebuilders)
# NO se mapean: industria no mapeada -> sector "Unknown" (honesto, nunca
# se inventa).
FINNHUB_INDUSTRY_TO_SECTOR: dict[str, str] = {
    "Aerospace & Defense": "Industrials",
    "Airlines": "Industrials",
    "Auto Components": "Consumer Discretionary",
    "Automobiles": "Consumer Discretionary",
    "Banking": "Financials",
    "Banks": "Financials",
    "Beverages": "Consumer Staples",
    "Biotechnology": "Health Care",
    "Chemicals": "Materials",
    "Commercial Services & Supplies": "Industrials",
    # Finnhub "Communications" es la industria GICS Communications Equipment
    # (CSCO, ANET, JNPR, FFIV...), sector Information Technology - no
    # Communication Services (los servicios llegan como Telecom/Telecommunication).
    "Communications": "Information Technology",
    "Construction": "Industrials",
    "Distributors": "Consumer Discretionary",
    "Diversified Consumer Services": "Consumer Discretionary",
    "Electrical Equipment": "Industrials",
    "Electric Utilities": "Utilities",
    "Energy": "Energy",
    "Financial Services": "Financials",
    "Food Products": "Consumer Staples",
    "Health Care": "Health Care",
    "Hotels, Restaurants & Leisure": "Consumer Discretionary",
    "Industrial Conglomerates": "Industrials",
    "Insurance": "Financials",
    "Leisure Products": "Consumer Discretionary",
    "Life Sciences Tools & Services": "Health Care",
    "Logistics & Transportation": "Industrials",
    "Machinery": "Industrials",
    "Marine": "Industrials",
    "Media": "Communication Services",
    "Metals & Mining": "Materials",
    "Oil & Gas Integrated": "Energy",
    "Packaging": "Materials",
    "Paper & Forest": "Materials",
    "Pharmaceuticals": "Health Care",
    "Professional Services": "Industrials",
    "Real Estate": "Real Estate",
    "Retail": "Consumer Discretionary",
    "Road & Rail": "Industrials",
    "Semiconductors": "Information Technology",
    "Technology": "Information Technology",
    "Telecom": "Communication Services",
    "Telecommunication": "Communication Services",
    "Textiles, Apparel & Luxury Goods": "Consumer Discretionary",
    "Tobacco": "Consumer Staples",
    "Trading Companies & Distributors": "Industrials",
    "Transportation Infrastructure": "Industrials",
    "Utilities": "Utilities",
}


def profile_ir_url(profile: dict | None, requested_ticker: str) -> str | None:
    """weburl de profile2 SOLO si el perfil es del listado pedido.

    Finnhub devuelve en ``ticker`` el instrumento que resolvió; si difiere
    del pedido (ADR americano, homónimo de otra bolsa) la web sería de OTRO
    emisor y la página de inversores alimentaría documentos y catalizadores
    oficiales equivocados. Sin eco de ticker no hay prueba de identidad.
    """
    if not profile:
        return None
    echo = (profile.get("ticker") or "").strip().upper()
    if not echo or echo != requested_ticker.strip().upper():
        return None
    url = (profile.get("weburl") or "").strip()
    if not url or len(url) > 500:  # Company.ir_url es String(500); no se recorta.
        return None
    # Validación estructural: esquema http(s), host presente, puerto válido y
    # SIN credenciales embebidas (user:pass@host): la URL alimenta las fuentes
    # oficiales de la ficha y una forma rara nunca es la web del emisor.
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(url)
        port = parts.port  # ValueError si el puerto no es un número válido
    except ValueError:
        return None
    if parts.scheme not in ("http", "https"):
        return None
    if not parts.hostname or port is not None and not (0 < port < 65536):
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return url


def sector_for_industry(industry: str | None) -> str | None:
    """Devuelve el sector GICS declarado para una industria Finnhub, o None."""
    if not industry:
        return None
    return FINNHUB_INDUSTRY_TO_SECTOR.get(industry.strip())


class CompanyEnrichmentService:
    """Completa Company.name/exchange/sector/currency desde Finnhub."""

    def __init__(self, settings=None, client: httpx.Client | None = None, sic_lookup=None,
                 unofficial_client: httpx.Client | None = None) -> None:
        self.settings = settings or get_settings()
        # Sector/industria de reserva por el SIC de la SEC (sic_classification) cuando Finnhub no clasifica.
        # Con un cliente inyectado (tests) solo si se pasa explícitamente: no sale a la red sin pedirlo.
        if sic_lookup is None and client is None:
            from app.services.sic_classification import sec_submissions_sic

            sic_lookup = sec_submissions_sic
        self._sic_lookup = sic_lookup
        # Sector no oficial (unofficial_sector): None = red real; False = desactivado (cliente de test sin pedirlo,
        # o APP_ENV=test: pruebas herméticas, como fx_backfill).
        hermetic = client is not None or getattr(self.settings, "app_env", "") == "test"
        self._unofficial: httpx.Client | None | bool = (
            unofficial_client if unofficial_client is not None else (False if hermetic else None))
        self._client = client or httpx.Client(timeout=15)

    def close(self) -> None:
        self._client.close()

    # -- consulta a la API -------------------------------------------------
    def _finnhub_profile(self, ticker: str) -> dict | None:
        key = self.settings.finnhub_api_key
        if not key:
            logger.info("FINNHUB_API_KEY no configurada; sin enriquecimiento")
            return None
        try:
            resp = self._client.get(
                "https://finnhub.io/api/v1/stock/profile2",
                params={"symbol": ticker, "token": key},
            )
            if resp.status_code == 200:
                data = resp.json()
                if data and data.get("name"):
                    return data
        except httpx.HTTPError as exc:
            # Nunca el exc crudo: str(exc) de un HTTPStatusError lleva la URL
            # completa, token de Finnhub incluido (mismo patron que ibkr.py).
            logger.warning("Finnhub profile2 fallo para %s: %s", ticker, type(exc).__name__)
        # Fallback: /search devuelve el nombre incluso para simbolos que
        # profile2 no cubre (p.ej. ADUR = Aduro Clean Technologies Inc).
        return self._finnhub_search(ticker)

    def _finnhub_search(self, ticker: str) -> dict | None:
        key = self.settings.finnhub_api_key
        if not key:
            return None
        try:
            resp = self._client.get(
                "https://finnhub.io/api/v1/search",
                params={"q": ticker, "token": key},
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            for item in data.get("result", []):
                symbol = (item.get("symbol") or "").upper()
                if symbol == ticker.upper():
                    description = (item.get("description") or "").strip()
                    if description:
                        return {"name": description}
            return None
        except httpx.HTTPError as exc:
            # Nunca el exc crudo: llevaria la URL con ?token=... a los logs.
            logger.warning("Finnhub search fallo para %s: %s", ticker, type(exc).__name__)
        return None

    # -- criterio de enriquecimiento --------------------------------------
    @staticmethod
    def needs_enrichment(company: Company) -> bool:
        # Sector en placeholder tambien dispara: antes solo miraba nombre y
        # exchange, asi que una ficha con nombre/exchange correctos y sector
        # "Unknown" quedaba "already_ok" para siempre (p.ej. CF Industries o
        # INVA en ProPicks, "Sin clasificar"). enrich() solo toca campos en
        # placeholder y nunca inventa: industria no mapeada -> sector Unknown.
        name = (company.name or "").strip()
        return (
            not name
            or name.upper() == (company.ticker or "").upper()
            or "_" in name
            or company.exchange in _PLACEHOLDER_EXCHANGES
            or company.sector in _PLACEHOLDER_SECTORS
        )

    # -- aplicacion ---------------------------------------------------------
    @staticmethod
    def _name_is_placeholder(company: Company) -> bool:
        name = (company.name or "").strip()
        return not name or name.upper() == (company.ticker or "").upper() or "_" in name

    @staticmethod
    def _in_cooldown(company: Company) -> bool:
        last = company.enrichment_attempted_at
        if last is None:
            return False
        # SQLite devuelve datetimes naive aunque la columna sea timezone=True.
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        return datetime.now(UTC) - last < ENRICH_RETRY_COOLDOWN

    def enrich(
        self,
        db: Session,
        company: Company,
        persist: bool = True,
        respect_cooldown: bool = False,
    ) -> bool:
        """Completa SOLO los campos en placeholder; los curados nunca se pisan.

        Con respect_cooldown=True (la via /companies/ensure), un intento
        reciente (ENRICH_RETRY_COOLDOWN) no llama a Finnhub otra vez: la
        marca se estampa en cada intento, haya o no cambios.

        needs_enrichment dispara por cualquier placeholder (nombre, exchange,
        sector), pero la escritura es campo a campo: una ficha curada con el
        sector en «Unknown» (Georgia Capital, LSE, GBP) no puede acabar con el
        nombre/bolsa/divisa del proveedor (auditor 2026-10-19: Finnhub devuelve
        GBX para LSE y pisar currency rompe los importes).
        """
        if not self.needs_enrichment(company):
            return False
        if respect_cooldown and self._in_cooldown(company):
            return False
        # Marca de intento ANTES de llamar: tambien cuenta el intento fallido
        # o sin datos; si no, una ficha inenriquecible reintentaria en cada
        # ensure dentro del mismo dia.
        company.enrichment_attempted_at = datetime.now(UTC)
        exchange_placeholder_at_entry = company.exchange in _PLACEHOLDER_EXCHANGES
        profile = self._finnhub_profile(company.ticker)
        if not profile:
            changed = self._sic_fallback(db, company)
            self._unofficial_fallback(db, company)
            if persist:
                db.add(company)
            return changed
        changed = False

        if self._name_is_placeholder(company):
            name = (profile.get("name") or "").strip()
            if name and name != company.name:
                company.name = name
                changed = True
        if company.exchange in _PLACEHOLDER_EXCHANGES:
            exchange = (profile.get("exchange") or "").strip()
            if exchange:
                company.exchange = exchange
                changed = True
        # industry no es visible en la UI: solo se actualiza cuando el sector
        # esta en placeholder y la industria es la pista para clasificarlo.
        # Con sector ya clasificado, el perfil no la pisa.
        industry = (profile.get("finnhubIndustry") or "").strip()
        if company.sector in _PLACEHOLDER_SECTORS and industry and industry.upper() not in {"N/A", "UNKNOWN"}:
            company.industry = industry
            changed = True
        if company.sector in _PLACEHOLDER_SECTORS:
            sector = sector_for_industry(company.industry)
            if sector:
                company.sector = sector
                changed = True
        if not (company.currency or "").strip():
            currency = (profile.get("currency") or "").strip()
            if currency:
                company.currency = currency
                changed = True
        # Web oficial del emisor -> ir_url (informes oficiales sin SEC). Con la
        # bolsa en placeholder al ENTRAR la identidad del listado está en duda
        # (homónimos): no se promueve aunque esta misma llamada fije la bolsa;
        # la promueve el backfill diario una vez la ficha tiene bolsa real.
        if not exchange_placeholder_at_entry and not (company.ir_url or "").strip():
            ir_url = profile_ir_url(profile, company.ticker)
            if ir_url:
                company.ir_url = ir_url
                changed = True
        changed = self._sic_fallback(db, company) or changed
        self._unofficial_fallback(db, company)

        if persist:
            db.add(company)
        return changed

    def _sic_fallback(self, db: Session, company: Company) -> bool:
        """Sector/industria en «Unknown» tras Finnhub: el SIC de la SEC (solo placeholders). Nunca lanza."""
        if self._sic_lookup is None or not getattr(company, "cik", None):
            return False
        if company.sector not in _PLACEHOLDER_SECTORS and (company.industry or "").strip() not in ("", "Unknown"):
            return False
        try:
            from app.services import sic_classification

            sic, desc = self._sic_lookup(company.cik)
            return bool(sic_classification.apply(company, sic, desc, sic_classification.base_calibration(db)))
        except Exception as exc:  # noqa: BLE001 - sin SIC la ficha sigue como estaba
            logger.info("SIC de reserva %s: %s", company.ticker, type(exc).__name__)
            return False

    def _unofficial_fallback(self, db: Session, company: Company) -> None:
        """Sin ninguna clasificación oficial tras Finnhub y el SIC: sector de reserva NO oficial (Wikidata, luego
        Yahoo), guardado aparte con su fuente y fecha; nunca toca Company.sector. Nunca lanza.

        Con un cliente inyectado (tests) solo si se pasa ``unofficial_client``: no sale a la red sin pedirlo."""
        if self._unofficial is False:
            return
        try:
            from app.services import unofficial_sector
            from app.services.estimate_base_rates import sector_of_cik

            if company.id is None:
                db.flush()
            unofficial_sector.refresh(db, company, client=self._unofficial or None,
                                      sic_sector=sector_of_cik(getattr(company, "cik", None)))
        except Exception as exc:  # noqa: BLE001 - sin sector no oficial la ficha sigue como estaba
            logger.info("sector no oficial %s: %s", company.ticker, type(exc).__name__)

    def enrich_all(self, db: Session, sleep_between: float = 0.8) -> dict:
        """Barre companies con datos debiles y las enriquece (respetando rate limit)."""
        rows = list(db.scalars(select(Company).order_by(Company.ticker)).all())
        enriched, skipped, not_found = 0, 0, 0
        for company in rows:
            if not self.needs_enrichment(company):
                skipped += 1
                continue
            if self.enrich(db, company):
                enriched += 1
            else:
                not_found += 1
            time.sleep(sleep_between)
        # enriched cubre los cambios y las marcas de intento de los fallidos:
        # not_found cuenta intentos sin datos, y toda llamada a enrich estampa
        # enrichment_attempted_at; commit si se llamo a la API al menos una vez.
        if enriched or not_found:
            db.commit()
        return {
            "total": len(rows),
            "enriched": enriched,
            "already_ok": skipped,
            "api_sin_datos": not_found,
        }


def fill_default_currency(company: Company) -> None:
    """Divisa de reserva si el proveedor no la dio: la del sufijo del ticker.

    ``.CO`` -> DKK, ``.L`` -> GBX, sin sufijo conocido -> USD. Solo toca una
    divisa vacía; nunca pisa la del proveedor ni la que mandó el cliente.
    """
    if (company.currency or "").strip():
        return
    from app.valuation.currency import listing_quote_unit

    company.currency = listing_quote_unit(company.ticker)


def _fill_listing_identity(company: Company) -> bool:
    """Rellena SOLO huecos (ISIN vacio, bolsa UNKNOWN, divisa vacia) de una ficha
    ya creada con el listado revisado de su ticker. Nunca pisa un valor real ni
    una divisa distinta (eso es otra linea de cotizacion, no un hueco)."""
    from app.services.listing_identity import PLACEHOLDER_EXCHANGES, reviewed_listing_for_ticker

    listing = reviewed_listing_for_ticker(company.ticker)
    if listing is None:
        return False
    currency = (company.currency or "").strip().upper()
    if currency and currency != listing.currency:
        return False
    changed = False
    if not (company.isin or "").strip():
        company.isin = listing.isin
        changed = True
    if (company.exchange or "").strip().upper() in PLACEHOLDER_EXCHANGES:
        company.exchange = listing.exchange
        changed = True
    if not currency:
        company.currency = listing.currency
        changed = True
    return changed


def _needs_identity_enrichment(company: Company) -> bool:
    """Ficha minima nacida SIN enriquecer (bolsa placeholder y divisa vacia, la del alta en watchlist)."""
    from app.services.listing_identity import PLACEHOLDER_EXCHANGES

    return (company.exchange or "").strip().upper() in PLACEHOLDER_EXCHANGES and not (company.currency or "").strip()


def ensure_company_stub(db: Session, ticker: str, *, enrich: bool = True) -> Company:
    """Devuelve la Company para ticker, creando la ficha minima si no existe.

    El buscador resuelve tickers via Finnhub que aun no tienen fila en la BD;
    sin ficha, la generacion de tesis falla con "Unknown ticker" aunque la
    empresa exista. Mismo contrato que POST /companies/ensure: stub + enrich
    Finnhub best-effort (si falla, queda el stub; nunca rompe al caller).

    ``enrich=False`` (alta en watchlist, ruta interactiva): solo la ficha minima, sin red y SIN divisa de reserva
    (no se inventa USD); el worker de tesis la enriquece despues (ver abajo).
    """
    ticker = ticker.strip().upper()
    from app.services.listing_identity import reviewed_listing_for_ticker

    company = db.scalar(select(Company).where(Company.ticker == ticker))
    if company is not None:
        _fill_listing_identity(company)
        if enrich and _needs_identity_enrichment(company):
            # Ficha minima del alta en watchlist: sin esto el worker nunca la enriqueceria (devolvia la existente).
            try:
                CompanyEnrichmentService().enrich(db, company)
            except Exception:  # noqa: BLE001 - el ensure nunca debe fallar por esto
                logger.warning("enrich fallo para %s", ticker, exc_info=True)
            fill_default_currency(company)
            db.commit()
            db.refresh(company)
        return company

    # Listado revisado conocido (BFIT.AS -> Basic-Fit, Euronext Amsterdam,
    # EUR, NL0011872650): la ficha nace con su identidad. Sin esto el stub
    # quedaba con ISIN vacio y bolsa UNKNOWN y ninguna fuente primaria
    # (ESEF por ISIN->LEI) podia acreditar quien es.
    listing = reviewed_listing_for_ticker(ticker)
    company = Company(
        ticker=ticker,
        name=listing.name if listing else ticker,
        isin=listing.isin if listing else None,
        exchange=listing.exchange if listing else "UNKNOWN",
        # Vacía a propósito: el enriquecimiento solo rellena la divisa vacía;
        # con "USD" una DKK/EUR/GBX nueva se quedaba en USD para siempre.
        currency=listing.currency if listing else "",
        sector="Unknown",
        industry="Unknown",
        company_type="research_candidate",
        valuation_model="unassigned",
        special_sources=[],
        special_risks=[],
        factor_tags=[],
    )
    db.add(company)
    from app.seed import apply_master_taxonomy_to_stubs

    db.flush()
    apply_master_taxonomy_to_stubs(db)
    if enrich:
        try:
            CompanyEnrichmentService().enrich(db, company)
        except Exception:  # noqa: BLE001 - el ensure nunca debe fallar por esto
            logger.warning("enrich fallo para %s", ticker, exc_info=True)
        fill_default_currency(company)
    db.commit()
    db.refresh(company)
    return company
