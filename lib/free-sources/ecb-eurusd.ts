import { parseFrankfurterEurUsd, type FreeIndicator } from './catalog';

/**
 * Fuente única del EUR/USD de referencia: tipos diarios del BCE vía
 * Frankfurter. La leen el indicador de Mercados (getFreeIndicators) y
 * la fila EUR/USD de la pestaña Divisas (getLiveMarketGroup), para
 * que ambas pantallas muestren la misma cifra, fecha y fuente; la
 * conversión de Cartera usa la misma serie de referencia del BCE
 * (fx_rates en el backend). Sin respuesta válida no hay cifra: nunca
 * se rellena con el intradía de Yahoo ni con un ejemplo.
 */
export const FRANKFURTER_ECB_EURUSD_URL = 'https://api.frankfurter.dev/v2/providers/ecb/rate/EUR/USD';

export async function fetchEcbEurUsdReference(): Promise<FreeIndicator | null> {
    try {
        const response = await fetch(FRANKFURTER_ECB_EURUSD_URL, {
            signal: AbortSignal.timeout(8000),
            next: { revalidate: 3600 },
            headers: { accept: 'application/json' },
        });
        if (!response.ok) return null;
        const payload: unknown = await response.json();
        // Día de Madrid, no el UTC del servidor: la frescura del
        // EUR/USD BCE se mide contra el día del usuario (misma ventana
        // de 7 días que la conversión de cartera en el backend).
        const madridToday = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date());
        return parseFrankfurterEurUsd(payload, madridToday);
    } catch {
        return null;
    }
}
