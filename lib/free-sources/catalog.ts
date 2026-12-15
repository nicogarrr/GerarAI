/**
 * Fuentes gratuitas sin clave por horizonte (orden de Nicolás, 13-dic-2026:
 * más APIs/frentes reales por plazo). Solo entran fuentes con reuso claro;
 * las que exigen clave o limitan el display quedan fuera o tras su flag
 * propio ya existente en el backend. Módulo puro (sin alias `@/`).
 *
 * - Treasury Fiscal Data: sin clave; el Tesoro declara los datos libres
 *   «without restriction», también para uso comercial.
 * - Frankfurter (ruta BCE): sin clave; código MIT y tipos de referencia del
 *   BCE reutilizables citando «Source: ECB statistics». No es cotización
 *   en vivo: se publica una vez por día laborable.
 * - DBnomics: sin clave, pero cada serie conserva los términos de su
 *   proveedor original; solo se sirve la serie verificada FMI WEO
 *   (deuda pública % PIB ESP/DEU, último año cerrado) tras flag propio,
 *   porque el reuso comercial del FMI pide permiso previo.
 * - BIS: tipos oficiales WS_CBPOL tras flag propio (cláusula comercial:
 *   citar al BIS y sin cargo adicional a los usuarios).
 * - ESEF (ESMA/OAM): integración parcial previa en backend; el reuso de
 *   filings por canal/dataset no está validado, así que queda catalogada
 *   y NO se sirve desde este catálogo.
 * - BCE Data Portal y Eurostat: cableados en Mercados tras
 *   FREE_SOURCES_ENABLED y su flag propio (tipo BCE y paro, #8718);
 *   `wired` no implica lectura sin esos flags.
 */
import type { TradingHorizon } from '../profile/horizon';
import type { TranslateFn } from '../i18n/translate';
import esMarkets from '../i18n/messages/es/markets.json' with { type: 'json' };

const esSourceCopy = esMarkets.horizon.sourceCopy;

export interface FreeSource {
    id: string;
    name: string;
    horizons: readonly TradingHorizon[];
    /** Retraso/frecuencia declarados, nunca «tiempo real» si no lo es. */
    cadence: string;
    license: string;
    keyless: true;
    /** true = adaptador cableado tras FREE_SOURCES_ENABLED (y flag propio si lo tiene). */
    wired: boolean;
}

export const FREE_SOURCES: readonly FreeSource[] = [
    { id: 'treasury-fiscal', ...esSourceCopy.treasuryFiscal, horizons: ['medio', 'largo'], keyless: true, wired: true },
    { id: 'frankfurter-ecb', ...esSourceCopy.frankfurterEcb, horizons: ['corto', 'medio', 'largo'], keyless: true, wired: true },
    { id: 'dbnomics', ...esSourceCopy.dbnomics, horizons: ['medio', 'largo'], keyless: true, wired: true },
    { id: 'ecb-data', ...esSourceCopy.ecbData, horizons: ['medio', 'largo'], keyless: true, wired: true },
    { id: 'eurostat', ...esSourceCopy.eurostat, horizons: ['largo'], keyless: true, wired: true },
    { id: 'sec-edgar', ...esSourceCopy.secEdgar, horizons: ['corto', 'medio', 'largo'], keyless: true, wired: false },
    { id: 'cftc-cot', ...esSourceCopy.cftcCot, horizons: ['corto', 'medio'], keyless: true, wired: false },
    { id: 'bis', ...esSourceCopy.bis, horizons: ['medio', 'largo'], keyless: true, wired: true },
    { id: 'esef', ...esSourceCopy.esef, horizons: ['medio', 'largo'], keyless: true, wired: false },
    { id: 'gdelt', ...esSourceCopy.gdelt, horizons: ['corto', 'medio'], keyless: true, wired: false },
    { id: 'kraken-coinbase', ...esSourceCopy.krakenCoinbase, horizons: ['intradia', 'corto'], keyless: true, wired: false },
];

const SOURCE_COPY_KEYS = {
    'treasury-fiscal': { name: 'markets.horizon.sourceCopy.treasuryFiscal.name', cadence: 'markets.horizon.sourceCopy.treasuryFiscal.cadence', license: 'markets.horizon.sourceCopy.treasuryFiscal.license' },
    'frankfurter-ecb': { name: 'markets.horizon.sourceCopy.frankfurterEcb.name', cadence: 'markets.horizon.sourceCopy.frankfurterEcb.cadence', license: 'markets.horizon.sourceCopy.frankfurterEcb.license' },
    'dbnomics': { name: 'markets.horizon.sourceCopy.dbnomics.name', cadence: 'markets.horizon.sourceCopy.dbnomics.cadence', license: 'markets.horizon.sourceCopy.dbnomics.license' },
    'ecb-data': { name: 'markets.horizon.sourceCopy.ecbData.name', cadence: 'markets.horizon.sourceCopy.ecbData.cadence', license: 'markets.horizon.sourceCopy.ecbData.license' },
    'eurostat': { name: 'markets.horizon.sourceCopy.eurostat.name', cadence: 'markets.horizon.sourceCopy.eurostat.cadence', license: 'markets.horizon.sourceCopy.eurostat.license' },
    'sec-edgar': { name: 'markets.horizon.sourceCopy.secEdgar.name', cadence: 'markets.horizon.sourceCopy.secEdgar.cadence', license: 'markets.horizon.sourceCopy.secEdgar.license' },
    'cftc-cot': { name: 'markets.horizon.sourceCopy.cftcCot.name', cadence: 'markets.horizon.sourceCopy.cftcCot.cadence', license: 'markets.horizon.sourceCopy.cftcCot.license' },
    'bis': { name: 'markets.horizon.sourceCopy.bis.name', cadence: 'markets.horizon.sourceCopy.bis.cadence', license: 'markets.horizon.sourceCopy.bis.license' },
    'esef': { name: 'markets.horizon.sourceCopy.esef.name', cadence: 'markets.horizon.sourceCopy.esef.cadence', license: 'markets.horizon.sourceCopy.esef.license' },
    'gdelt': { name: 'markets.horizon.sourceCopy.gdelt.name', cadence: 'markets.horizon.sourceCopy.gdelt.cadence', license: 'markets.horizon.sourceCopy.gdelt.license' },
    'kraken-coinbase': { name: 'markets.horizon.sourceCopy.krakenCoinbase.name', cadence: 'markets.horizon.sourceCopy.krakenCoinbase.cadence', license: 'markets.horizon.sourceCopy.krakenCoinbase.license' },
} as const;

export function freeSourcesFor(horizon: TradingHorizon, t?: TranslateFn): FreeSource[] {
    const sources = FREE_SOURCES.filter((source) => source.horizons.includes(horizon));
    if (!t) return sources;
    return sources.map((source) => {
        const keys = SOURCE_COPY_KEYS[source.id as keyof typeof SOURCE_COPY_KEYS];
        return keys ? { ...source, name: t(keys.name), cadence: t(keys.cadence), license: t(keys.license) } : source;
    });
}

/**
 * Interruptor maestro: encendido por defecto (orden de Nicolás,
 * 2026-12-14: encender todo lo seguro; Treasury sin restricción y
 * Frankfurter/BCE citando la fuente, sin claves). Apagado de emergencia
 * con FREE_SOURCES_ENABLED=0 (o false/off). Las fuentes con derechos por
 * verificar (BIS, DBnomics/FMI) siguen tras su flag propio en
 * official-macro.ts: este maestro no las enciende.
 */
export function freeSourcesEnabled(env: Record<string, string | undefined>): boolean {
    const valor = (env.FREE_SOURCES_ENABLED ?? '').trim().toLowerCase();
    return valor !== '0' && valor !== 'false' && valor !== 'off';
}

export interface FreeIndicator {
    id: string;
    /** Clave i18n markets.horizon.* del nombre visible. */
    labelKey: string;
    value: number;
    unit: 'percent' | 'fx' | 'usd';
    date: string;
    source: string;
}

function fiscalRecord(value: unknown): Record<string, unknown> | null {
    return value !== null && typeof value === 'object' && !Array.isArray(value)
        ? value as Record<string, unknown>
        : null;
}

function fiscalNumber(raw: unknown): number | null {
    if (typeof raw === 'number') return Number.isFinite(raw) ? raw : null;
    if (typeof raw !== 'string' || !/^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw.trim())) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) ? parsed : null;
}

function fiscalDate(raw: unknown): raw is string {
    if (typeof raw !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(raw) || raw.startsWith('0000-')) return false;
    const date = new Date(`${raw}T00:00:00Z`);
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === raw;
}

/** FiscalData avg_interest_rates: última fila «Total Marketable». */
export function parseFiscalAvgRate(payload: unknown): FreeIndicator | null {
    const rows = fiscalRecord(payload)?.data;
    if (!Array.isArray(rows)) return null;
    for (const row of rows) {
        const r = fiscalRecord(row);
        if (r?.security_desc !== 'Total Marketable') continue;
        const value = fiscalNumber(r.avg_interest_rate_amt);
        if (value !== null && fiscalDate(r.record_date)) {
            return { id: 'treasury-avg-rate', labelKey: 'markets.horizon.treasuryAvgRate', value, unit: 'percent', date: r.record_date, source: 'US Treasury Fiscal Data' };
        }
        return null;
    }
    return null;
}

/** FiscalData debt_to_penny: no sustituye la fecha más reciente por una anterior. */
export function parseFiscalDebt(payload: unknown): FreeIndicator | null {
    const rows = fiscalRecord(payload)?.data;
    if (!Array.isArray(rows)) return null;
    const r = fiscalRecord(rows[0]);
    if (!r || !fiscalDate(r.record_date)) return null;
    const value = fiscalNumber(r.tot_pub_debt_out_amt);
    if (value === null) return null;
    return { id: 'treasury-debt', labelKey: 'markets.horizon.treasuryDebt', value, unit: 'usd', date: r.record_date, source: 'US Treasury Fiscal Data' };
}

/**
 * Frankfurter ruta BCE: { date, base, quote, rate } o { rates: { USD } }.
 *
 * El par y la fecha se validan, no se asumen: si la fuente cambiara el
 * sentido (USD/EUR ≈ 0,93) o sirviera una foto vieja, la cifra se
 * pintaba como «EUR/USD referencia BCE» de hoy y no cuadraba con la
 * conversión de cartera (auditoría 2026-12-15: 1,0754 frente a ≈1,176).
 * Ventana de frescura de 7 días, la misma que acepta el backend para
 * convertir (MAX_FX_AGE_DAYS: fines de semana y festivos TARGET); fuera
 * de ella o con fecha futura no hay cifra, nunca un tipo caducado
 * disfrazado de actual. `today` (día de Madrid) lo pasa el adaptador;
 * sin él se usa el día UTC del proceso.
 */
export const ECB_EURUSD_MAX_AGE_DAYS = 7;

export function parseFrankfurterEurUsd(payload: unknown, today?: string): FreeIndicator | null {
    const p = payload as Record<string, unknown> | null;
    if (!p || !fiscalDate(p.date)) return null;
    if (p.base !== undefined && p.base !== 'EUR') return null;
    if (p.quote !== undefined && p.quote !== 'USD') return null;
    const reference = fiscalDate(today) ? today : new Date().toISOString().slice(0, 10);
    const ageDays = (Date.parse(`${reference}T00:00:00Z`) - Date.parse(`${p.date}T00:00:00Z`)) / 86_400_000;
    if (ageDays < 0 || ageDays > ECB_EURUSD_MAX_AGE_DAYS) return null;
    const direct = Number(p.rate);
    const nested = Number((p.rates as Record<string, unknown> | undefined)?.USD);
    const value = Number.isFinite(direct) && direct > 0 ? direct : nested;
    if (!Number.isFinite(value) || value <= 0) return null;
    return { id: 'ecb-eurusd', labelKey: 'markets.horizon.ecbEurUsd', value, unit: 'fx', date: p.date, source: 'ECB via Frankfurter' };
}

/** Indicador -> fuente del catálogo que lo sirve (para filtrar por plazo). */
const INDICATOR_SOURCE: Record<string, string> = {
    'treasury-avg-rate': 'treasury-fiscal',
    'treasury-debt': 'treasury-fiscal',
    'ecb-eurusd': 'frankfurter-ecb',
};

/**
 * Solo indicadores de fuentes declaradas para ese plazo (R34): un perfil
 * intradía no debe ver tipos diarios del BCE ni deuda mensual del Tesoro
 * como si fueran sus fuentes; sin fuente cableada para su plazo, ninguno
 * (nunca se rellena con datos de otro plazo ni se finge tiempo real).
 */
export function freeIndicatorsForHorizon(indicators: readonly FreeIndicator[], horizon: TradingHorizon): FreeIndicator[] {
    const allowed = new Set(freeSourcesFor(horizon).filter((source) => source.wired).map((source) => source.id));
    return indicators.filter((item) => allowed.has(INDICATOR_SOURCE[item.id] ?? ''));
}
