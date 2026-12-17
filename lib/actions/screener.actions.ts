'use server';

import { fairValueWarnings } from '@/lib/research/fair-value-warnings';
import { isQuarantinedFairValue } from '@/lib/research/valuation-calibration';

import { cache } from 'react';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { explicitResearchRateLimitWaitSeconds } from '@/lib/research/rate-limit';
import { formatNumber } from '@/lib/format';
import { toCsvTable } from '@/lib/export/download-csv';
import { classifyQuoteKind, selectDatedClose, sessionDateEt } from '@/lib/market/quote-freshness';
import { fetchDatedChanges } from '@/lib/market/dated-change';
import type { components } from '@/lib/research/openapi.generated';
import type { EngineScreenResult, ScreenCriterion } from '@/lib/screener-types';

export type ScreenerResult = {
  symbol: string;
  name: string;
  price: number;
  change: number | null;
  changePercent: number | null;
  marketCap: number;
  pe: number;
  pb: number;
  roe: number;
  volume: number;
  beta: number;
  sector: string;
  exchange: string;
  type: string;
};

export async function exportScreenerResults(results: ScreenerResult[]): Promise<string> {
  await requireAuthenticatedUser();
  // Generate CSV
  const headers = [
    'Symbol', 'Name', 'Price', 'Change', 'Change %', 'Market Cap', 
    'P/E', 'P/B', 'ROE', 'Volume', 'Beta', 'Sector', 'Exchange', 'Type'
  ];
  
  const rows = results.map(r => [
    r.symbol,
    r.name,
    formatNumber(r.price, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.change, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.changePercent, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.marketCap, { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
    formatNumber(r.pe, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.pb, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.roe, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    formatNumber(r.volume, { minimumFractionDigits: 0, maximumFractionDigits: 0 }),
    formatNumber(r.beta, { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    r.sector,
    r.exchange,
    r.type,
  ]);
  
  // toCsvTable: comillas RFC 4180 + escape anti formula-injection. Con el
  // join(',') anterior, un nombre/sector de proveedor con coma rompía las
  // columnas y uno que empezara por =/+/-/@ se ejecutaba como fórmula al
  // abrir el CSV en Excel/Sheets (mismo criterio que el resto de exports).
  return toCsvTable(headers, rows).trimEnd();
}

// ============================================================================
// SCREENER REAL (GET /api/screeners/real del data-engine)
// ----------------------------------------------------------------------------
// Respaldado por el endpoint real del backend (Finnhub free tier): precios del
// día, market cap, sector y volumen REALES. Firma estándar vía researchRequest
// (lib/research/client.ts). Mismo shape que consumía el front (array en
// `screener`, mismos nombres de campo que ScreenerResult).
// ============================================================================

export type RealScreenerFilters = {
  marketCapMoreThan?: number;
  sector?: string;
  limit?: number;
};

export type RealScreenerRow = components['schemas']['ScreenerRealItemOut'] & {
  /** Hora de registro del cierre datado que sustituye al precio de la fila. */
  priceRegisteredAt?: string | null;
};

export type RealScreenerResponse = components['schemas']['ScreenerRealOut'];

/**
 * Screener real: consulta el backend (Finnhub free) con precios y market caps
 * reales del día. Devuelve [] si no hay datos (nunca datos inventados).
 */
export const getScreenerStocksReal = cache(
  async (filters: RealScreenerFilters = {}): Promise<RealScreenerRow[]> => {
    return (await getScreenerStocksRealWithStatus(filters)).rows;
  },
);

/** Tope de la lectura del screener: sin él caía en el presupuesto global
 * (15 s + reintento tras timeout) y en frío la pantalla tardaba >25 s para
 * enseñar 0/35 y luego 9/35. Con tope y sin reintento resuelve a último
 * bueno fechado o a estado declarado, nunca a esqueleto sin fin.
 * Sin `export`: un fichero 'use server' solo puede exportar funciones
 * async; exportar este número invalidaba el módulo entero en el build
 * («module has no exports» para getFairValueReading y compañía). */
const SCREENER_READ_TIMEOUT_MS = 8_000;
const SCREENER_LAST_GOOD_TTL_MS = 30 * 60_000;
type ScreenerLastGood = { rows: RealScreenerRow[]; universeSize: number | null; at: number };
const screenerLastGood = new Map<string, ScreenerLastGood>();

/** Versión con estado: además de las filas devuelve `refreshing` (carga fría
 *  con refresco en vuelo, distinto de «filtro sin resultados») y el tamaño
 *  del universo seguido, para que la pantalla declare su alcance real. */
export const getScreenerStocksRealWithStatus = cache(
  async (
    filters: RealScreenerFilters = {},
    options?: { rateLimitMode: 'surface' },
  ): Promise<{
    rows: RealScreenerRow[];
    refreshing: boolean;
    unavailable: boolean;
    universeSize: number | null;
    /** Fecha (ISO) si rows es la última lectura buena, no una vigente. */
    staleAsOf?: string | null;
    /** 429 while retaining a dated last-good response. */
    rateLimitSeconds?: number;
  }> => {
    await requireAuthenticatedUser();
    const params = new URLSearchParams();
    if (filters.marketCapMoreThan) {
      params.set('marketCapMoreThan', String(filters.marketCapMoreThan));
    }
    if (filters.sector) {
      params.set('sector', filters.sector);
    }
    params.set('limit', String(filters.limit ?? 25));
    const qs = params.toString();
    const lastGood = () => {
      const hit = screenerLastGood.get(qs);
      if (!hit) return null;
      if (Date.now() - hit.at > SCREENER_LAST_GOOD_TTL_MS) { screenerLastGood.delete(qs); return null; }
      return hit;
    };
    const surfaceRateLimit = options?.rateLimitMode === 'surface';
    let data: RealScreenerResponse;
    try {
      data = await researchRequest<RealScreenerResponse>(
        `/api/screeners/real${qs ? `?${qs}` : ''}`,
        {
          cache: 'no-store', timeoutMs: SCREENER_READ_TIMEOUT_MS, retryOnTimeout: false,
          ...(surfaceRateLimit ? { retryOnRateLimit: false, retryOnBusy503: true } : {}),
        },
      );
    } catch (error) {
      const hit = lastGood();
      if (!hit) throw error;
      const rateLimitSeconds = surfaceRateLimit ? explicitResearchRateLimitWaitSeconds(error) : null;
      return {
        rows: hit.rows, refreshing: false, unavailable: false, universeSize: hit.universeSize,
        staleAsOf: new Date(hit.at).toISOString(),
        ...(rateLimitSeconds === null ? {} : { rateLimitSeconds }),
      };
    }
    const rows = data?.screener ?? [];
    const refreshing = data?.refreshing === true;
    // Sin filas y sin refresh en vuelo: el proveedor no tiene datos. No se
    // presenta como «filtro sin resultados».
    const unavailable = rows.length === 0 && data?.unavailable === true && !refreshing;
    const universeSize = typeof data?.universe_size === 'number' ? data.universe_size : null;
    // Precio, variación y fecha salen de los mismos cierres datados que Movers.
    const dated = await fetchDatedChanges(rows.map((row) => row.symbol));
    const mapped = rows.map((row) => {
      // Yahoo declara la fecha de mercado de la vela. Solo la cotización
      // puntual de Finnhub (universo US) se fecha por su instante en Nueva York.
      const stamp = row.priceTimestampKind === 'quote' && row.priceAsOf != null
        && row.priceAsOf > 0 && row.priceAsOf <= Date.now() / 1000 ? row.priceAsOf : null;
      if (stamp && classifyQuoteKind(stamp) === 'live') return row;
      const d = selectDatedClose(dated[row.symbol.trim().toUpperCase()], {
        price: row.price, currency: row.currency, priceAsOf: row.priceDate ?? (stamp ? sessionDateEt(stamp) : null),
      });
      if (!d) return row;
      return {
        ...row,
        price: d.price,
        currency: d.currency,
        change: d.change,
        changePercent: d.changePercent,
        prevClose: d.previousClose,
        priceDate: d.date,
        priceAsOf: null,
        priceSource: d.source,
        priceRegisteredAt: d.registeredAt,
      };
    });
    if (mapped.length > 0) {
      screenerLastGood.set(qs, { rows: mapped, universeSize, at: Date.now() });
      return { rows: mapped, refreshing, unavailable, universeSize, staleAsOf: null };
    }
    // Frío sin filas (refresco en vuelo o proveedor caído): la última
    // lectura buena fechada antes que un 0/total que parece vacío real.
    const hit = (refreshing || unavailable) ? lastGood() : null;
    if (hit) return { rows: hit.rows, refreshing, unavailable: false, universeSize: hit.universeSize, staleAsOf: new Date(hit.at).toISOString() };
    return { rows: mapped, refreshing, unavailable, universeSize, staleAsOf: null };
  },
);


/** Procedencia del valor justo ÚNICO (backend fair_value_service). */
export type FairValueSource = 'tesis' | 'motor' | 'motor_orientativo';

export type FairValueReading = {
  warnings?: string[];
  value: number;
  /** true = valoracion final (tesis publicada o motor publicable); false =
   *  orientacion del motor: el numero existe pero algun input no es trazable
   *  a fuente datada. */
  publishable: boolean;
  /** De donde sale el numero: misma precedencia en watchlist, inicio y screener. */
  source: FairValueSource;
  /** Etiqueta lista para pintar, p. ej. «Tesis publicada v3» o «Motor de valoración». */
  label: string;
  /** Fecha (ISO) de la tesis o del calculo del motor; null si no consta. */
  asOf: string | null;
  /** Divisa principal del valor justo (ej. USD, EUR, GBP); null si no consta. */
  currency: string | null;
  /** true = lectura antigua o desplazada por datos/modelo más nuevos. */
  stale: boolean;
  /** Método explícito del motor (si el backend lo informa). */
  method: string | null;
};

const FAIR_VALUE_SOURCES: readonly FairValueSource[] = ['tesis', 'motor', 'motor_orientativo'];

/** Lectura del valor justo ÚNICO (backend /api/valuation/{ticker}/fair-value).
 *  Antes el inicio y el screener leian el motor y la watchlist la tesis, y el
 *  mismo ticker podia salir infravalorado en una pagina y sobrevalorado en
 *  otra. Ahora todos leen la misma cifra con la misma precedencia (tesis
 *  publicada reciente > motor publicable > tesis antigua > motor orientativo)
 *  y su etiqueta de procedencia. Un valor no publicable sigue siendo una
 *  orientacion valida si se declara (publishable=false).
 *  null solo cuando no hay ningun valor o la peticion falla. */
export const getFairValueReading = cache(
  async (symbol: string): Promise<FairValueReading | null> => {
    await requireAuthenticatedUser();
    try {
      const data = await researchRequest<{
        value?: number | null;
        source?: string | null;
        label?: string | null;
        publishable?: boolean;
        warnings?: unknown;
        as_of?: string | null;
        currency?: string | null;
        stale?: boolean;
        plausibility_warning?: { ratio_to_price?: number | null } | null;
        method_label?: string | null;
        method?: string | null;
      }>(`/api/valuation/${encodeURIComponent(symbol)}/fair-value`, { cache: 'no-store' });
      const value = data?.value ?? null;
      const source = FAIR_VALUE_SOURCES.find((s) => s === data?.source);
      if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0 || !source) return null;
      // Cuarentena general: extremo no publicable (aviso de banda) no llega
      // a inicio/screener/comparador como cifra, venga de caché o de un
      // backend anterior a la cuarentena canónica.
      if (isQuarantinedFairValue(data?.publishable, data?.plausibility_warning)) return null;
      const warnings = fairValueWarnings(data?.warnings);
      const currency = typeof data?.currency === 'string' && data.currency.trim() ? data.currency.trim() : null;
      const methodRaw = typeof data?.method_label === 'string' && data.method_label.trim()
        ? data.method_label.trim()
        : typeof data?.method === 'string' && data.method.trim()
          ? data.method.trim()
          : null;
      return {
        value,
        // El precio local puede ser de otra sesión. No rehabilita un
        // valor que el propio motor marcó fuera de banda u orientativo.
        publishable: data?.publishable === true && !data.plausibility_warning && source !== 'motor_orientativo',
        source,
        label: data?.label || 'Valor justo',
        asOf: data?.as_of ?? null,
        currency,
        stale: data?.stale === true,
        method: methodRaw,
        ...(warnings.length ? { warnings } : {}),
      };
    } catch {
      return null;
    }
  },
);

// ============================================================================
// MOTOR DE SCREENER (POST /api/screeners/run ad-hoc y /screens/{id}/run)
// ----------------------------------------------------------------------------
// El motor del backend (ScreenerService: metricas calculadas trazables,
// cobertura y confianza por empresa) es la fuente primaria. La lectura
// Finnhub/GET /api/screeners/real de arriba queda como fallback offline:
// precios del dia cuando el motor no responde, nunca como sustituto del
// analisis de cobertura.
// ============================================================================

// El contrato del motor vive en lib/screener-types.ts (compartido con
// research-tools.actions); EngineCriterion es el mismo criterio con su
// nombre histórico aquí.
export type EngineCriterion = ScreenCriterion;
export type { EngineScreenRow, EngineScreenResult } from '@/lib/screener-types';

/** POST /api/screeners/run — filtro ad-hoc contra el motor (trazable). */
export async function runScreenerEngine(
  criteria: EngineCriterion[],
  options?: { rankingFormula?: string; rankingDirection?: 'asc' | 'desc'; universe?: 'all' | 'watchlist' },
): Promise<EngineScreenResult> {
  await requireAuthenticatedUser();
  if (!criteria.length) throw new Error('Define al menos un criterio para ejecutar el motor');
  return researchRequest<EngineScreenResult>('/api/screeners/run', {
    method: 'POST',
    body: jsonBody({
      criteria,
      ranking_formula: options?.rankingFormula ?? null,
      ranking_direction: options?.rankingDirection ?? 'desc',
      universe: options?.universe === 'watchlist' ? 'watchlist' : 'all',
    }),
  });
}

/** POST /api/screeners/screens/{id}/run — ejecuta un filtro guardado. */
export async function runSavedScreenerEngine(screenId: number): Promise<EngineScreenResult> {
  await requireAuthenticatedUser();
  if (!Number.isInteger(screenId) || screenId <= 0) throw new Error('Filtro no válido');
  return researchRequest<EngineScreenResult>(`/api/screeners/screens/${screenId}/run`, {
    method: 'POST',
  });
}

/** GET /api/screeners/screens — filtros guardados del motor (para la UI). */
export async function getSavedScreenerEngines(): Promise<
  Array<{ id: number; name: string; description: string; alerts_enabled: boolean; last_run_at: string | null }>
> {
  await requireAuthenticatedUser();
  return researchRequest<
    Array<{ id: number; name: string; description: string; alerts_enabled: boolean; last_run_at: string | null }>
  >('/api/screeners/screens', { cache: 'no-store', timeoutMs: SCREENER_READ_TIMEOUT_MS, retryOnTimeout: false });
}
