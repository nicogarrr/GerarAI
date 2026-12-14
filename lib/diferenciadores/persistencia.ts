/**
 * Persistencia P13 en la cuenta: pesos objetivo del gemelo y diario de
 * decisiones manual, en el documento de usuario de Better Auth (mismo
 * patrón que `savedStocks`/`viewPrefs`: spec compacta validada en cliente
 * y servidor, sin migración). La spec viaja como `v1:<json codificado>`.
 *
 * Topes duros para que el documento no crezca sin límite: 40 objetivos y
 * 60 entradas de diario; al guardar de más se conserva lo más reciente.
 * Una spec ilegible o no canónica se rechaza entera (null): nunca se
 * persiste ni se aplica a medias.
 */
import type { EntradaDiario } from './tesis';

export const DIFERENCIADORES_SPEC_MAX = 8192;
export const OBJETIVOS_MAX = 40;
export const DIARIO_MAX = 60;

export interface EstadoDiferenciadores {
    /** Peso objetivo 0..1 por ticker. */
    objetivos: Record<string, number>;
    diario: EntradaDiario[];
}

export const ESTADO_VACIO: EstadoDiferenciadores = { objetivos: {}, diario: [] };

const TICKER = /^[A-Z0-9][A-Z0-9.^-]{0,23}$/;
const FECHA = /^\d{4}-\d{2}-\d{2}$/;
const ACCIONES = new Set(['comprar', 'vender', 'mantener', 'descartar']);

function limpiarObjetivos(raw: unknown): Record<string, number> | null {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const out: Record<string, number> = {};
    for (const [ticker, peso] of Object.entries(raw as Record<string, unknown>)) {
        if (!TICKER.test(ticker)) return null;
        if (typeof peso !== 'number' || !Number.isFinite(peso) || peso < 0 || peso > 1) return null;
        out[ticker] = Math.round(peso * 10000) / 10000;
    }
    if (Object.keys(out).length > OBJETIVOS_MAX) return null;
    return Object.fromEntries(Object.entries(out).sort(([a], [b]) => a.localeCompare(b)));
}

function limpiarDiario(raw: unknown): EntradaDiario[] | null {
    if (!Array.isArray(raw) || raw.length > DIARIO_MAX) return null;
    const out: EntradaDiario[] = [];
    const ids = new Set<string>();
    for (const item of raw) {
        if (!item || typeof item !== 'object') return null;
        const e = item as Record<string, unknown>;
        if (typeof e.id !== 'string' || e.id.length === 0 || e.id.length > 64 || ids.has(e.id)) return null;
        if (typeof e.ticker !== 'string' || !TICKER.test(e.ticker)) return null;
        if (typeof e.fecha !== 'string' || !FECHA.test(e.fecha)) return null;
        if (typeof e.accion !== 'string' || !ACCIONES.has(e.accion)) return null;
        if (typeof e.confianza !== 'number' || !Number.isFinite(e.confianza)
            || e.confianza < 0 || e.confianza > 1) return null;
        const entrada: EntradaDiario = {
            id: e.id,
            ticker: e.ticker,
            fecha: e.fecha,
            accion: e.accion as EntradaDiario['accion'],
            confianza: Math.round(e.confianza * 100) / 100,
        };
        if (e.precio !== undefined) {
            if (typeof e.precio !== 'number' || !Number.isFinite(e.precio) || e.precio <= 0) return null;
            entrada.precio = e.precio;
        }
        if (e.revisarEl !== undefined) {
            if (typeof e.revisarEl !== 'string' || !FECHA.test(e.revisarEl)) return null;
            entrada.revisarEl = e.revisarEl;
        }
        if (e.acierto !== undefined) {
            if (typeof e.acierto !== 'boolean') return null;
            entrada.acierto = e.acierto;
        }
        if (e.rentabilidad !== undefined) {
            if (typeof e.rentabilidad !== 'number' || !Number.isFinite(e.rentabilidad)) return null;
            entrada.rentabilidad = e.rentabilidad;
        }
        ids.add(e.id);
        out.push(entrada);
    }
    return out.sort((a, b) => a.fecha.localeCompare(b.fecha) || a.id.localeCompare(b.id));
}

/** Estado limpio o null si algo no valida. */
export function limpiarEstado(raw: unknown): EstadoDiferenciadores | null {
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
    const record = raw as Record<string, unknown>;
    const objetivos = limpiarObjetivos(record.objetivos ?? {});
    const diario = limpiarDiario(record.diario ?? []);
    if (objetivos === null || diario === null) return null;
    return { objetivos, diario };
}

export function serializeDiferenciadoresSpec(estado: EstadoDiferenciadores): string {
    const limpio = limpiarEstado(estado) ?? ESTADO_VACIO;
    return `v1:${encodeURIComponent(JSON.stringify(limpio))}`;
}

/** Spec ilegible o no canónica -> null. */
export function parseDiferenciadoresSpec(raw: unknown): EstadoDiferenciadores | null {
    if (typeof raw !== 'string' || raw.length > DIFERENCIADORES_SPEC_MAX) return null;
    const trimmed = raw.trim();
    if (!trimmed.startsWith('v1:')) return null;
    let parsed: unknown;
    try {
        parsed = JSON.parse(decodeURIComponent(trimmed.slice(3)));
    } catch {
        return null;
    }
    const limpio = limpiarEstado(parsed);
    if (!limpio) return null;
    return serializeDiferenciadoresSpec(limpio) === trimmed ? limpio : null;
}
