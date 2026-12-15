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
 * - Una sola sesión: la mañana de Madrid, Asia ya cerró hoy y EE. UU.
 *   aún trae el cierre de ayer; mezclarlos en una mediana fabrica un
 *   «hoy» que no existió en ninguna plaza. Solo entran los índices cuya
 *   hora del proveedor cae en la fecha (Madrid) más reciente entre los
 *   medibles; los de otra sesión —o sin hora, sesión no demostrable— se
 *   cuentan aparte y la página lo declara. En fin de semana la fecha
 *   ancla es la del último cierre, común a todas las plazas.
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
    /** Fecha de la sesión agregada (YYYY-MM-DD, Madrid); null sin datos. */
    fechaSesion: string | null;
    /** Índices medibles excluidos por ser de otra sesión o no llevar hora. */
    excluidosOtraSesion: number;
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

const FECHA_MADRID = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit',
});

/** Fecha (Madrid) de la hora del proveedor; null si no hay hora usable. */
function fechaSesionDe(quote: LiveQuote): string | null {
    if (typeof quote.timestamp !== 'number' || !Number.isFinite(quote.timestamp)) return null;
    return FECHA_MADRID.format(new Date(quote.timestamp * 1000));
}

/** Una fila por símbolo: el mismo índice dos veces (caché y refresco
 *  mezclados) contaba doble en medidos/suben y podía salir dos veces
 *  entre líderes. Se queda la copia medible y, entre ellas, la de hora
 *  del proveedor más reciente. Sin símbolo no hay identidad que compartir. */
function sinDuplicados(quotes: readonly (LiveQuote | null)[]): LiveQuote[] {
    const porSimbolo = new Map<string, LiveQuote>();
    const sinSimbolo: LiveQuote[] = [];
    const medible = (q: LiveQuote) => typeof q.changePercent === 'number' && Number.isFinite(q.changePercent);
    const hora = (q: LiveQuote) => (typeof q.timestamp === 'number' && Number.isFinite(q.timestamp) ? q.timestamp : -Infinity);
    for (const quote of quotes) {
        if (quote === null) continue;
        if (!quote.symbol) { sinSimbolo.push(quote); continue; }
        const current = porSimbolo.get(quote.symbol);
        if (!current
            || (medible(quote) !== medible(current) ? medible(quote) : hora(quote) > hora(current))) {
            porSimbolo.set(quote.symbol, quote);
        }
    }
    return [...porSimbolo.values(), ...sinSimbolo];
}

export function pulsoHoy(quotes: readonly (LiveQuote | null)[]): PulsoHoy {
    const unicas = sinDuplicados(quotes);
    const vixBruto = unicas.find((q) => q.symbol === VIX_SYMBOL) ?? null;
    const medibles = unicas.filter(
        (q): q is LiveQuote =>
            q.symbol !== VIX_SYMBOL
            && typeof q.changePercent === 'number'
            && Number.isFinite(q.changePercent),
    );
    // Sesión ancla: la fecha más reciente entre los medibles con hora.
    const fechas = medibles.map(fechaSesionDe).filter((f): f is string => f !== null);
    const fechaSesion = fechas.length ? fechas.sort().at(-1) as string : null;
    const medidos = fechaSesion === null
        ? []
        : medibles.filter((q) => fechaSesionDe(q) === fechaSesion);
    const excluidosOtraSesion = medibles.length - medidos.length;
    // El VIX solo acompaña si es de la misma sesión que el pulso.
    const vix = vixBruto !== null && fechaSesion !== null && fechaSesionDe(vixBruto) === fechaSesion
        ? vixBruto
        : null;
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
            fechaSesion,
            excluidosOtraSesion,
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
        fechaSesion,
        excluidosOtraSesion,
    };
}
