import type { HoldingSignalsWithFailures } from '@/lib/portfolio/holding-signals';

/**
 * Plazo de la lectura de señales: NO es el de las demás secciones del
 * inicio (8 s). El servidor presupuesta 15 s para el lote de valores
 * justos (con derivación `live_missing`) y 30 s para la lista DCA en
 * frío (RESEARCH_TIMEOUTS en lib/research/client.ts, sin reintento de
 * timeout en ninguna de las dos rutas). Cortar el fetch cliente a los
 * 8 s abortaba una lectura sana que el backend aún estaba calculando y
 * Inicio pintaba «Señales no disponibles» aunque Cartera —que llega
 * después, con el motor ya caliente— sí mostrara valor justo y nivel.
 * Las señales son complementarias (no bloquean el resto del panel: se
 * pintan al llegar), así que esperar al presupuesto real del servidor
 * más el margen de auth/serialización no retrasa nada más.
 */
export const HOLDING_SIGNALS_TIMEOUT_MS = 35_000;

function isRecord(value: unknown): value is Record<string, unknown> {
    return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Lectura cliente de las señales de posiciones del inicio (GET
 * /api/home/holding-signals, antes server action en serie tras las demás
 * secciones). Un fallo HTTP, de sección o de forma LANZA: el hook degrada
 * a señales vacías marcadas como fallo, igual que cuando la action
 * rechazaba. Sin la validación de forma, un cuerpo sin `data` (proxy,
 * caché vieja) llegaba al hook como `undefined` y rompía el render al
 * desestructurarlo, en vez de declarar las señales no disponibles.
 */
export async function fetchHoldingSignals(symbols: string[]): Promise<HoldingSignalsWithFailures> {
    const wanted = Array.from(new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean)));
    const params = new URLSearchParams({ symbols: wanted.join(',') });
    const res = await fetch(`/api/home/holding-signals?${params.toString()}`, {
        cache: 'no-store',
        signal: AbortSignal.timeout(HOLDING_SIGNALS_TIMEOUT_MS),
    });
    if (!res.ok) throw new Error(`holding_signals_http_${res.status}`);
    const body: unknown = await res.json();
    if (!isRecord(body)) throw new Error('holding_signals_malformed');
    if (body.error) throw new Error(typeof body.error === 'string' ? body.error : 'holding_signals_error');
    const data = body.data;
    if (
        !isRecord(data)
        || !isRecord(data.fairValues)
        || !(data.fairValueAbsences === undefined || isRecord(data.fairValueAbsences))
        || !(data.dca === null || isRecord(data.dca))
        || !(data.dcaAbsences === undefined || isRecord(data.dcaAbsences))
        || typeof data.fairValuesFailed !== 'boolean'
        || typeof data.dcaFailed !== 'boolean'
    ) {
        throw new Error('holding_signals_malformed');
    }
    return data as HoldingSignalsWithFailures;
}
