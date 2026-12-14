/**
 * Preferencias de vista sincronizadas con la cuenta (P2.6): columnas
 * ocultas por tabla y filtros/ordenación por vista, que hasta ahora
 * vivían solo en localStorage (`cols:<tabla>`) o en la URL de cada
 * dispositivo. La spec compacta `v1|cols-screener=name,mktcap;view-screener=sector%3DEnergy`
 * viaja en el documento de usuario como `savedStocks`/`homeLayout`.
 * Módulo puro: lo validan servidor y cliente igual.
 */

/** Evento DOM: una preferencia de vista cambió (local o aplicada desde la cuenta). */
export const VIEW_PREFS_EVENT = 'gerarai:view-prefs';

export const VIEW_PREFS_SPEC_MAX = 1024;
export const VIEW_PREFS_ENTRIES_MAX = 16;
export const VIEW_PREFS_VALUE_MAX = 200;

const KEY = /^[a-z0-9][a-z0-9-]{0,31}$/;
// Sin caracteres de control ni separadores de la spec en el valor ya decodificado.
const BAD_VALUE = /[\p{Cc}\u2028\u2029|;]/u;

export type ViewPrefs = Record<string, string>;

function cleanEntries(prefs: ViewPrefs): ViewPrefs {
    const out: ViewPrefs = {};
    for (const key of Object.keys(prefs).sort()) {
        if (!KEY.test(key)) continue;
        const value = prefs[key];
        if (typeof value !== 'string' || value.length > VIEW_PREFS_VALUE_MAX) continue;
        if (BAD_VALUE.test(value)) continue;
        out[key] = value;
        if (Object.keys(out).length >= VIEW_PREFS_ENTRIES_MAX) break;
    }
    return out;
}

export function serializeViewPrefsSpec(prefs: ViewPrefs): string {
    const clean = cleanEntries(prefs);
    const parts = Object.keys(clean).sort().map((key) => `${key}=${encodeURIComponent(clean[key])}`);
    return `v1|${parts.join(';')}`;
}

/** Spec ilegible o no canónica -> null (nunca se persiste ni se aplica tal cual). */
export function parseViewPrefsSpec(raw: unknown): ViewPrefs | null {
    if (typeof raw !== 'string' || raw.length > VIEW_PREFS_SPEC_MAX) return null;
    const trimmed = raw.trim();
    if (!trimmed.startsWith('v1|')) return null;
    const body = trimmed.slice(3);
    const prefs: ViewPrefs = {};
    if (body !== '') {
        for (const part of body.split(';')) {
            const eq = part.indexOf('=');
            if (eq <= 0) return null;
            const key = part.slice(0, eq);
            if (!KEY.test(key) || key in prefs) return null;
            let value: string;
            try {
                value = decodeURIComponent(part.slice(eq + 1));
            } catch {
                return null;
            }
            prefs[key] = value;
        }
    }
    // Canónica o nada: si al limpiar/reordenar cambia, la spec no era de fiar.
    return serializeViewPrefsSpec(prefs) === trimmed ? cleanEntries(prefs) : null;
}

/**
 * Fusión al abrir en un dispositivo: lo local manda por clave (es lo
 * último que tocaste aquí) y lo de la cuenta completa las claves que
 * este dispositivo aún no tiene. Mismo límite que favoritos: borrar en
 * un dispositivo puede resucitar desde otro que aún no sincronizó.
 */
export function mergeViewPrefs(local: ViewPrefs, account: ViewPrefs): ViewPrefs {
    return cleanEntries({ ...account, ...local });
}
