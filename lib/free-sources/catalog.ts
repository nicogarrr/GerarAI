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
 *   proveedor original; por eso queda catalogada y NO se sirve hasta
 *   verificar serie a serie.
 */
import type { TradingHorizon } from '../profile/horizon';

export interface FreeSource {
    id: string;
    name: string;
    horizons: readonly TradingHorizon[];
    /** Retraso/frecuencia declarados, nunca «tiempo real» si no lo es. */
    cadence: string;
    license: string;
    keyless: true;
    /** true = adaptador cableado tras FREE_SOURCES_ENABLED. */
    wired: boolean;
}

export const FREE_SOURCES: readonly FreeSource[] = [
    { id: 'treasury-fiscal', name: 'US Treasury Fiscal Data', horizons: ['medio', 'largo'], cadence: 'diario/mensual', license: 'libre sin restricción, también comercial', keyless: true, wired: true },
    { id: 'frankfurter-ecb', name: 'Frankfurter · tipos BCE', horizons: ['corto', 'medio', 'largo'], cadence: 'diario laborable ~16:00 CET', license: 'MIT + reuso BCE citando la fuente', keyless: true, wired: true },
    { id: 'dbnomics', name: 'DBnomics', horizons: ['medio', 'largo'], cadence: 'según proveedor', license: 'ODbL + términos del proveedor original', keyless: true, wired: false },
    { id: 'ecb-data', name: 'BCE Data Portal', horizons: ['medio', 'largo'], cadence: 'diario/mensual', license: 'reuso libre citando la fuente', keyless: true, wired: false },
    { id: 'eurostat', name: 'Eurostat', horizons: ['largo'], cadence: 'mensual/trimestral', license: 'reuso libre con atribución', keyless: true, wired: false },
    { id: 'sec-edgar', name: 'SEC EDGAR', horizons: ['corto', 'medio', 'largo'], cadence: 'al presentarse el filing', license: 'dominio público federal, acceso justo', keyless: true, wired: false },
    { id: 'cftc-cot', name: 'CFTC Commitments of Traders', horizons: ['corto', 'medio'], cadence: 'semanal', license: 'dominio público federal', keyless: true, wired: false },
    { id: 'bis', name: 'BIS Data Portal', horizons: ['corto', 'medio', 'largo'], cadence: 'diario/mensual según serie', license: 'uso libre citando BIS, sin cargo extra', keyless: true, wired: false },
    { id: 'gdelt', name: 'GDELT (metadatos de noticias)', horizons: ['corto', 'medio'], cadence: 'descubrimiento, sin SLA', license: 'uso libre con cita y enlace; no el texto del medio', keyless: true, wired: false },
    { id: 'kraken-coinbase', name: 'Kraken + Coinbase (cripto)', horizons: ['intradia', 'corto'], cadence: 'lectura al consultar', license: 'términos de cada exchange; uso personal', keyless: true, wired: false },
];

export function freeSourcesFor(horizon: TradingHorizon): FreeSource[] {
    return FREE_SOURCES.filter((source) => source.horizons.includes(horizon));
}

/** Flag de encendido: apagado por defecto, sin claves que pedir. */
export function freeSourcesEnabled(env: Record<string, string | undefined>): boolean {
    return env.FREE_SOURCES_ENABLED === '1';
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

/** Frankfurter ruta BCE: { date, base, quote, rate } o { rates: { USD } }. */
export function parseFrankfurterEurUsd(payload: unknown): FreeIndicator | null {
    const p = payload as Record<string, unknown> | null;
    if (!p || typeof p.date !== 'string') return null;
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
