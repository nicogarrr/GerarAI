/**
 * Pulso del mercado para la pantalla «Hoy»: lectura agregada de los
 * índices que la app ya cotiza en /mercados (misma fuente y misma
 * caché, sin peticiones nuevas al proveedor).
 *
 * Implementación propia a partir de la idea de panel diario de
 * OpenStock (AGPL-3.0, como GerarAI) y PanWatch (MIT); no se reutiliza
 * código de ninguno de los dos.
 *
 * Reglas:
 * - Solo entran índices con cambio medible (changePercent finito). Un
 *   índice sin cierre de referencia no cuenta ni como subida ni como
 *   bajada: se declara cuántos han entrado en el cálculo.
 * - El VIX queda fuera de la amplitud: sube cuando crece la
 *   volatilidad, al contrario que un índice de precios. Se devuelve
 *   aparte para mostrarlo con su propio contexto.
 * - El tono resume amplitud y mediana, nunca una sola cifra: un índice
 *   extremo no pinta el día entero.
 *
 * Módulo puro, sin imports de servidor: se prueba con vitest.
 */

import type { LiveQuote } from './live-quotes.ts';

export type PulsoTono = 'positivo' | 'negativo' | 'mixto' | 'sin_datos';

export interface PulsoHoy {
    tono: PulsoTono;
    /** Índices con cambio medible que han entrado en el cálculo. */
    medidos: number;
    suben: number;
    bajan: number;
    planos: number;
    /** Fracción 0-1 de índices que suben sobre los medidos; null sin datos. */
    amplitud: number | null;
    /** Mediana del cambio % de la sesión; null sin datos. */
    medianaPct: number | null;
    /** Hasta tres mayores subidas, de mayor a menor. */
    lideres: LiveQuote[];
    /** Hasta tres mayores bajadas, de menor a mayor. */
    rezagados: LiveQuote[];
    /** Cotización del VIX si el proveedor la ha dado; fuera de la amplitud. */
    vix: LiveQuote | null;
    /** Hora del proveedor más reciente entre los índices medidos (epoch s). */
    actualizadoEn: number | null;
}

const VIX_SYMBOL = '^VIX';
/** |cambio| por debajo de esto se lee plano: se pinta 0,00 %. */
const PLANO_PCT = 0.005;

function mediana(valores: number[]): number {
    const ordenados = [...valores].sort((a, b) => a - b);
    const mitad = Math.floor(ordenados.length / 2);
    return ordenados.length % 2 === 1
        ? ordenados[mitad]
        : (ordenados[mitad - 1] + ordenados[mitad]) / 2;
}

export function pulsoHoy(quotes: readonly (LiveQuote | null)[]): PulsoHoy {
    const vix = quotes.find((q): q is LiveQuote => q !== null && q.symbol === VIX_SYMBOL) ?? null;
    const medidos = quotes.filter(
        (q): q is LiveQuote =>
            q !== null
            && q.symbol !== VIX_SYMBOL
            && typeof q.changePercent === 'number'
            && Number.isFinite(q.changePercent),
    );
    if (medidos.length === 0) {
        return {
            tono: 'sin_datos',
            medidos: 0,
            suben: 0,
            bajan: 0,
            planos: 0,
            amplitud: null,
            medianaPct: null,
            lideres: [],
            rezagados: [],
            vix,
            actualizadoEn: null,
        };
    }
    const cambios = medidos.map((q) => q.changePercent as number);
    const suben = cambios.filter((c) => c >= PLANO_PCT).length;
    const bajan = cambios.filter((c) => c <= -PLANO_PCT).length;
    const amplitud = suben / medidos.length;
    const medianaPct = mediana(cambios);
    const tono: PulsoTono =
        amplitud >= 0.6 && medianaPct >= 0.1
            ? 'positivo'
            : amplitud <= 0.4 && medianaPct <= -0.1
                ? 'negativo'
                : 'mixto';
    const porCambio = [...medidos].sort(
        (a, b) => (b.changePercent as number) - (a.changePercent as number),
    );
    const horas = medidos
        .map((q) => q.timestamp)
        .filter((ts): ts is number => typeof ts === 'number' && Number.isFinite(ts));
    return {
        tono,
        medidos: medidos.length,
        suben,
        bajan,
        planos: medidos.length - suben - bajan,
        amplitud,
        medianaPct,
        lideres: porCambio.filter((q) => (q.changePercent as number) >= PLANO_PCT).slice(0, 3),
        rezagados: porCambio
            .filter((q) => (q.changePercent as number) <= -PLANO_PCT)
            .slice(-3)
            .reverse(),
        vix,
        actualizadoEn: horas.length ? Math.max(...horas) : null,
    };
}
