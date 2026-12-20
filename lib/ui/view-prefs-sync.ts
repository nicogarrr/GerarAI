/**
 * Sincronización de preferencias de vista con la cuenta (P2.6).
 *
 * Claves locales: `cols:<tabla>` (columnas ocultas, JSON, de
 * ColumnToggle) y `view:<vista>` (filtros/ordenación como query
 * string). Al montar baja la spec de la cuenta, fusiona con lo local
 * (lo local manda por clave), aplica lo que falte a localStorage y
 * avisa con el evento `gerarai:view-prefs` para que ColumnToggle
 * relea; cada cambio local posterior se empuja con debounce. Todo
 * fallo degrada a solo-local en silencio.
 */
import { getViewPrefsSpec, updateViewPrefsSpec } from '@/lib/actions/view-prefs.actions';
import {
    mergeViewPrefs,
    parseViewPrefsSpec,
    serializeViewPrefsSpec,
    VIEW_PREFS_EVENT,
    type ViewPrefs,
} from './view-prefs-spec';

const COLS_PREFIX = 'cols:';
const VIEW_PREFIX = 'view:';

function localPrefs(): ViewPrefs {
    const prefs: ViewPrefs = {};
    try {
        for (let i = 0; i < window.localStorage.length; i += 1) {
            const storageKey = window.localStorage.key(i);
            if (!storageKey) continue;
            const value = window.localStorage.getItem(storageKey);
            if (value === null) continue;
            if (storageKey.startsWith(COLS_PREFIX)) {
                // ColumnToggle guarda JSON; la spec guarda el csv pelado.
                try {
                    const parsed: unknown = JSON.parse(value);
                    if (Array.isArray(parsed)) {
                        prefs[`cols-${storageKey.slice(COLS_PREFIX.length)}`] = parsed
                            .filter((k): k is string => typeof k === 'string')
                            .join(',');
                    }
                } catch {
                    // Elección corrupta: no se sube.
                }
            } else if (storageKey.startsWith(VIEW_PREFIX)) {
                prefs[`view-${storageKey.slice(VIEW_PREFIX.length)}`] = value;
            }
        }
    } catch {
        // Sin storage: solo memoria, nada que sincronizar.
    }
    return prefs;
}

function applyPrefs(prefs: ViewPrefs): void {
    try {
        for (const [key, value] of Object.entries(prefs)) {
            if (key.startsWith('cols-')) {
                const tableId = key.slice('cols-'.length);
                const hidden = value === '' ? [] : value.split(',');
                window.localStorage.setItem(`${COLS_PREFIX}${tableId}`, JSON.stringify(hidden));
            } else if (key.startsWith('view-')) {
                window.localStorage.setItem(`${VIEW_PREFIX}${key.slice('view-'.length)}`, value);
            }
        }
    } catch {
        // Sin storage la aplicación es no-op; el evento sigue avisando.
    }
    window.dispatchEvent(new Event(VIEW_PREFS_EVENT));
}

let applying = false;
let pushTimer: ReturnType<typeof setTimeout> | null = null;
let lastPushed = '';

function pushSoon(): void {
    if (applying) return;
    if (pushTimer) clearTimeout(pushTimer);
    pushTimer = setTimeout(() => {
        const spec = serializeViewPrefsSpec(localPrefs());
        if (spec === lastPushed) return;
        lastPushed = spec;
        void updateViewPrefsSpec(spec).catch(() => {});
    }, 800);
}

const EMPTY_VIEW_PREFS_SPEC = 'v1|';

/** Arranca la sincronización; devuelve el unsubscribe.
 *  Si `initialSpec` llega ya leído del layout SSR (`string` o `null` = vacío),
 *  hidrata sin lanzar la Server Action `getViewPrefsSpec` al montar. */
export function startViewPrefsSync(initialSpec?: string | null): () => void {
    let cancelled = false;
    const onChange = () => pushSoon();
    window.addEventListener(VIEW_PREFS_EVENT, onChange);

    function hydrate(remote: string | null): void {
        const account = parseViewPrefsSpec(remote);
        if (account) {
            const merged = mergeViewPrefs(localPrefs(), account);
            applying = true;
            try {
                applyPrefs(merged);
            } finally {
                applying = false;
            }
            const spec = serializeViewPrefsSpec(merged);
            lastPushed = spec;
            if (spec !== remote) {
                void updateViewPrefsSpec(spec).catch(() => {});
            }
        } else {
            // Sin spec en la cuenta: sube lo local tal cual si hay algo que subir.
            const current = serializeViewPrefsSpec(localPrefs());
            if (current === EMPTY_VIEW_PREFS_SPEC) {
                lastPushed = EMPTY_VIEW_PREFS_SPEC;
                return;
            }
            pushSoon();
        }
    }

    if (initialSpec !== undefined) {
        hydrate(initialSpec);
    } else {
        void (async () => {
            const remote = await getViewPrefsSpec().catch(() => null);
            if (cancelled) return;
            hydrate(remote);
        })();
    }
    return () => {
        cancelled = true;
        window.removeEventListener(VIEW_PREFS_EVENT, onChange);
        if (pushTimer) clearTimeout(pushTimer);
    };
}
