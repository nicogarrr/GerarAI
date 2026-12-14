/**
 * Pestañas de acciones y listas: modelo puro, sin pintar nada.
 *
 * Cada pestaña es una acción suelta o una lista de tickers que la persona
 * quiere tener a mano. Todas las operaciones devuelven un array nuevo y
 * validan en la frontera: títulos únicos, límite de pestañas, tickers
 * normalizados y sin duplicados. La persistencia y la barra de pestañas se
 * cablean encima; con el flag apagado no se pinta ninguna.
 *
 * Encendidas por defecto (orden de Nicolás, 2026-12-14); apagado de
 * emergencia con NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS=0 (o false/off),
 * leído en el servidor al montar el layout.
 */

export const MAX_PESTANAS = 12;
export const MAX_TICKERS_POR_LISTA = 50;

export type TipoPestana = "accion" | "lista";

export interface Pestana {
    id: string;
    tipo: TipoPestana;
    titulo: string;
    tickers: string[];
}

const TICKER_VALIDO = /^[A-Z0-9][A-Z0-9.\-]{0,14}$/;

export function pestanasEnabled(env: Record<string, string | undefined> = process.env): boolean {
    const valor = (env.NEXT_PUBLIC_PESTANAS_ACCIONES_LISTAS ?? "").trim().toLowerCase();
    return valor !== "0" && valor !== "false" && valor !== "off";
}

export function normalizarTicker(ticker: string): string | null {
    const limpio = ticker.trim().toUpperCase();
    return TICKER_VALIDO.test(limpio) ? limpio : null;
}

function normalizarTickers(tickers: string[]): string[] {
    const vistos = new Set<string>();
    const resultado: string[] = [];
    for (const ticker of tickers) {
        const normalizado = normalizarTicker(ticker);
        if (normalizado && !vistos.has(normalizado)) {
            vistos.add(normalizado);
            resultado.push(normalizado);
        }
    }
    return resultado.slice(0, MAX_TICKERS_POR_LISTA);
}

export function crearPestana(pestanas: Pestana[], nueva: Pestana): Pestana[] {
    return incorporarPestana(pestanas, nueva, "crear");
}

function incorporarPestana(pestanas: Pestana[], nueva: Pestana, origen: "crear" | "restaurar"): Pestana[] {
    const titulo = nueva.titulo.trim();
    if (!nueva.id.trim() || !titulo) return pestanas;
    if (pestanas.length >= MAX_PESTANAS) return pestanas;
    if (pestanas.some((p) => p.id === nueva.id)) return pestanas;
    if (pestanas.some((p) => p.titulo.toLowerCase() === titulo.toLowerCase())) return pestanas;
    const tickers = normalizarTickers(nueva.tickers);
    if (nueva.tipo === "accion" && tickers.length !== 1) return pestanas;
    // quitarTicker conserva la lista al retirar su último símbolo. Solo
    // se restaura un [] explícito, nunca una lista de símbolos inválidos.
    const vaciaGuardada = origen === "restaurar" && nueva.tickers.length === 0;
    if (nueva.tipo === "lista" && tickers.length === 0 && !vaciaGuardada) return pestanas;
    return [...pestanas, { id: nueva.id, tipo: nueva.tipo, titulo, tickers }];
}

export function renombrarPestana(pestanas: Pestana[], id: string, titulo: string): Pestana[] {
    const limpio = titulo.trim();
    if (!limpio) return pestanas;
    if (pestanas.some((p) => p.id !== id && p.titulo.toLowerCase() === limpio.toLowerCase())) {
        return pestanas;
    }
    return pestanas.map((p) => (p.id === id ? { ...p, titulo: limpio } : p));
}

export function eliminarPestana(pestanas: Pestana[], id: string): Pestana[] {
    return pestanas.filter((p) => p.id !== id);
}

export function moverPestana(pestanas: Pestana[], id: string, destino: number): Pestana[] {
    const origen = pestanas.findIndex((p) => p.id === id);
    if (origen < 0) return pestanas;
    const acotado = Math.max(0, Math.min(destino, pestanas.length - 1));
    if (acotado === origen) return pestanas;
    const copia = [...pestanas];
    const [movida] = copia.splice(origen, 1);
    copia.splice(acotado, 0, movida);
    return copia;
}

export function anadirTicker(pestanas: Pestana[], id: string, ticker: string): Pestana[] {
    return pestanas.map((p) => {
        if (p.id !== id || p.tipo !== "lista") return p;
        return { ...p, tickers: normalizarTickers([...p.tickers, ticker]) };
    });
}

export function serializarPestanas(pestanas: Pestana[]): string {
    return JSON.stringify(pestanas);
}

/** Datos guardados corruptos o de otra versión devuelven lista vacía. */
export function deserializarPestanas(texto: string | null): Pestana[] {
    if (!texto) return [];
    let datos: unknown;
    try {
        datos = JSON.parse(texto);
    } catch {
        return [];
    }
    if (!Array.isArray(datos)) return [];
    let resultado: Pestana[] = [];
    for (const item of datos) {
        if (!item || typeof item !== "object") continue;
        const { id, tipo, titulo, tickers } = item as Record<string, unknown>;
        if (typeof id !== "string" || typeof titulo !== "string") continue;
        if (tipo !== "accion" && tipo !== "lista") continue;
        if (!Array.isArray(tickers) || !tickers.every((t) => typeof t === "string")) continue;
        resultado = incorporarPestana(resultado, { id, tipo, titulo, tickers }, "restaurar");
    }
    return resultado;
}

/** Quita un símbolo de una lista; la lista vacía se conserva para rellenarla. */
export function quitarTicker(pestanas: Pestana[], id: string, ticker: string): Pestana[] {
    const normalizado = normalizarTicker(ticker);
    if (!normalizado) return pestanas;
    return pestanas.map((p) => {
        if (p.id !== id || p.tipo !== "lista") return p;
        return { ...p, tickers: p.tickers.filter((t) => t !== normalizado) };
    });
}
