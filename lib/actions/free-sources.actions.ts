'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import {
    freeIndicatorsForHorizon,
    freeSourcesEnabled,
    freeSourcesFor,
    parseFiscalAvgRate,
    parseFiscalDebt,
    parseFrankfurterEurUsd,
    type FreeIndicator,
} from '@/lib/free-sources/catalog';
import { isTradingHorizon } from '@/lib/profile/horizon';

/**
 * Adaptadores de fuentes gratuitas sin clave, tras FREE_SOURCES_ENABLED
 * (encendido por defecto; apagado de emergencia =0). Cada fuente falla
 * sola: sin cifra, nunca relleno.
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
    const selectedHorizon = isTradingHorizon(horizon) ? horizon : 'medio';
    const sources = new Set(freeSourcesFor(selectedHorizon).filter((source) => source.wired).map((source) => source.id));
    const [avgRate, debt, eurUsd] = await Promise.all([
        sources.has('treasury-fiscal') ? fetchJson(`${FISCAL}/avg_interest_rates?filter=security_desc:eq:Total%20Marketable&sort=-record_date&page[size]=1`) : null,
        sources.has('treasury-fiscal') ? fetchJson(`${FISCAL}/debt_to_penny?sort=-record_date&page[size]=1`) : null,
        sources.has('frankfurter-ecb') ? fetchJson(FRANKFURTER_ECB_EURUSD) : null,
    ]);
    // Día de Madrid, no el UTC del servidor: la frescura del EUR/USD BCE
    // se mide contra el día del usuario (misma ventana de 7 días que la
    // conversión de cartera en el backend).
    const madridToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
    const indicators = [parseFiscalAvgRate(avgRate), parseFiscalDebt(debt), parseFrankfurterEurUsd(eurUsd, madridToday)]
        .filter((item): item is FreeIndicator => item !== null);
    // Por plazo (R34): intradía no recibe fuentes diarias/mensuales.
    return { enabled: true, indicators: freeIndicatorsForHorizon(indicators, selectedHorizon) };
}
