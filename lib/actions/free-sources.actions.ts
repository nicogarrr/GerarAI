'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    freeIndicatorsForHorizon,
    freeSourcesEnabled,
    parseFiscalAvgRate,
    parseFiscalDebt,
    parseFrankfurterEurUsd,
    type FreeIndicator,
} from '@/lib/free-sources/catalog';
import { isTradingHorizon } from '@/lib/profile/horizon';

/**
 * Adaptadores de fuentes gratuitas sin clave, tras FREE_SOURCES_ENABLED
 * (apagado por defecto). Cada fuente falla sola: sin cifra, nunca relleno.
 * FiscalData: datos libres sin restricción. Frankfurter ruta BCE: tipos de
 * referencia diarios del BCE, no cotización en vivo.
 */
const FISCAL = 'https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od';
const FRANKFURTER_ECB_EURUSD = 'https://api.frankfurter.dev/v2/providers/ecb/rate/EUR/USD';

async function fetchJson(url: string): Promise<unknown | null> {
    try {
        const response = await fetch(url, {
            signal: AbortSignal.timeout(8000),
            next: { revalidate: 3600 },
            headers: { accept: 'application/json' },
        });
        if (!response.ok) return null;
        return await response.json();
    } catch {
        return null;
    }
}

export async function getFreeIndicators(horizon?: unknown): Promise<{ enabled: boolean; indicators: FreeIndicator[] }> {
    await requireAuthenticatedUser();
    if (!freeSourcesEnabled(process.env)) return { enabled: false, indicators: [] };
    const [avgRate, debt, eurUsd] = await Promise.all([
        fetchJson(`${FISCAL}/avg_interest_rates?filter=security_desc:eq:Total%20Marketable&sort=-record_date&page[size]=1`),
        fetchJson(`${FISCAL}/debt_to_penny?sort=-record_date&page[size]=1`),
        fetchJson(FRANKFURTER_ECB_EURUSD),
    ]);
    const indicators = [parseFiscalAvgRate(avgRate), parseFiscalDebt(debt), parseFrankfurterEurUsd(eurUsd)]
        .filter((item): item is FreeIndicator => item !== null);
    // Por plazo (R34): intradía no recibe fuentes diarias/mensuales.
    return { enabled: true, indicators: freeIndicatorsForHorizon(indicators, isTradingHorizon(horizon) ? horizon : 'medio') };
}
