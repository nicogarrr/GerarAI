'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';
import { mapDcaAbsences, mapDcaSignals, mapFairValueAbsences, mapFairValues, type HoldingSignalsWithFailures } from '@/lib/portfolio/holding-signals';

/** Nivel DCA + valor justo único de un grupo de posiciones, en dos peticiones.
 *  Valor justo: `live_missing=12` deriva en el backend, etiquetadas como
 *  motor/orientativo, las lecturas sin valoración persistida utilizable
 *  (Cartera salía 1 de 7 porque el lote solo servía lo persistido).
 *  Cada mitad degrada por separado: sin valor justo → mapa vacío; sin motor
 *  DCA (endpoint aún no desplegado) o caído → dca=null («sin nivel»). */
export async function getHoldingSignals(symbols: string[]): Promise<HoldingSignalsWithFailures> {
    await requireAuthenticatedUser();
    const wanted = Array.from(new Set(symbols.map((s) => s.trim().toUpperCase()).filter(Boolean))).slice(0, 60);
    if (wanted.length === 0) return { fairValues: {}, fairValueAbsences: {}, fairValuesFailed: false, dca: null, dcaAbsences: {}, dcaFailed: false };
    const [fair, dca] = await Promise.allSettled([
        researchRequest<unknown>(`/api/valuation/fair-value?tickers=${encodeURIComponent(wanted.join(','))}&live_missing=12`, {
            cache: 'no-store',
        }),
        researchRequest<unknown>('/api/watchlist/dca-signals', { cache: 'no-store' }),
    ]);
    // Cada mitad declara su propio fallo: allSettled sin banderas convertía
    // un 503 del motor en «sin valor justo» con error null (el fallo se
    // borraba) y la UI lo pintaba como ausencia de dato.
    const dcaLevels = dca.status === 'fulfilled' ? mapDcaSignals(dca.value) : null;
    const dcaAbsences = dca.status === 'fulfilled' && dcaLevels !== null ? mapDcaAbsences(dca.value) : {};
    // Posición que ni figura en la lista del motor: ausencia declarada
    // (`not_tracked`), no el mismo «Sin nivel» que un omitido o un fallo.
    if (dcaLevels !== null) {
        for (const symbol of wanted) {
            if (!(symbol in dcaLevels) && !(symbol in dcaAbsences)) {
                dcaAbsences[symbol] = { status: 'not_tracked', reason: null };
            }
        }
    }
    return {
        fairValues: fair.status === 'fulfilled' ? mapFairValues(fair.value) : {},
        // La ausencia con motivo viaja con la cifra: sin ella la tarjeta
        // de una posición sin valor justo quedaba en un guion mudo.
        fairValueAbsences: fair.status === 'fulfilled' ? mapFairValueAbsences(fair.value) : {},
        fairValuesFailed: fair.status === 'rejected',
        dca: dcaLevels,
        dcaAbsences,
        // Una respuesta con forma inválida (mapDcaSignals null sin rechazo)
        // también es fallo de la mitad: antes salía dca=null con
        // dcaFailed=false y la celda decía «sin nivel» como si el motor
        // hubiera respondido que no hay nivel.
        dcaFailed: dca.status === 'rejected' || dcaLevels === null,
    };
}
