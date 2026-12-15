/** Browser-memory snapshots. The only durable value is an opaque logout signal. */
export const LOGOUT_SIGNAL = 'gerarai:private-view-logout';
const RETIRED_PREFIXES = ['gerarai:alerts-overview:', 'gerarai:knowledge-library:', 'gerarai:plan:'];
const listeners = new Set<() => void>();
let revision = 0;
let channel: BroadcastChannel | null = null;
let logoutSerial = 0;
let listening = false;

function marker(): string | null {
    try { return window.localStorage.getItem(LOGOUT_SIGNAL); }
    catch { return null; }
}

export function purgeRetiredViewCaches(): void {
    try {
        const storage = window.localStorage;
        for (let i = storage.length - 1; i >= 0; i--) {
            const key = storage.key(i);
            if (key && RETIRED_PREFIXES.some((prefix) => key.startsWith(prefix))) storage.removeItem(key);
        }
    } catch { /* Storage may be denied. New snapshots never use it. */ }
}

function invalidate(): void {
    revision++;
    for (const listener of listeners) listener();
}

export function watchPrivateViewLogout(listener: () => void): () => void {
    listeners.add(listener);
    if (!listening && typeof window !== 'undefined') {
        listening = true;
        window.addEventListener('storage', (event) => {
            if (event.key === LOGOUT_SIGNAL) invalidate();
        });
        // Secondary signal when persistent storage is denied. No data or account
        // identifiers cross tabs, only the fact that private views must clear.
        try {
            if (typeof BroadcastChannel !== 'undefined') {
                channel = new BroadcastChannel(LOGOUT_SIGNAL);
                channel.onmessage = () => invalidate();
            }
        } catch { /* Same-tab invalidation and the storage signal still work. */ }
    }
    return () => { listeners.delete(listener); };
}

export function clearPrivateViewsOnSignOut(): void {
    purgeRetiredViewCaches();
    try { window.localStorage.setItem(LOGOUT_SIGNAL, `${Date.now()}:${++logoutSerial}:${Math.random().toString(36).slice(2)}`); }
    catch { /* No private data was written to storage. */ }
    let sender: BroadcastChannel | null = null;
    try {
        sender = channel ?? (typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(LOGOUT_SIGNAL));
        sender?.postMessage(null);
    } catch { /* Storage event is the primary signal. */ }
    finally { if (sender && sender !== channel) sender.close(); }
    invalidate();
}

export type PrivateView =
    | 'alerts'
    | 'knowledge'
    | 'plan'
    | 'recommendations'
    // Último dato bueno por pantalla motor y ruta exacta
    // (lib/cache/last-good.ts). Misma memoria volátil por usuario.
    | `last-good:${string}`;
export type PrivateViewScope = ReturnType<typeof createPrivateViewScope>;

/** Created once by each authenticated shell. A revoked scope never reopens. */
export function createPrivateViewScope(userId: string) {
    const initialRevision = revision;
    const initialMarker = typeof window === 'undefined' ? null : marker();
    const entries = new Map<PrivateView, { value: unknown; expiresAt: number }>();
    let revoked = false;
    const ttlMs = 30 * 60_000;
    const active = () => {
        if (typeof window === 'undefined' || revoked || revision !== initialRevision || marker() !== initialMarker) {
            revoked = true;
            entries.clear();
        }
        return !revoked;
    };
    return {
        active,
        read(key: PrivateView, uid: string): unknown {
            if (uid !== userId || !active()) return null;
            const entry = entries.get(key);
            if (!entry || entry.expiresAt <= Date.now()) {
                entries.delete(key);
                return null;
            }
            return entry.value;
        },
        write(key: PrivateView, uid: string, value: unknown, entryTtlMs: number = ttlMs): void {
            if (uid === userId && active()) entries.set(key, { value, expiresAt: Date.now() + entryTtlMs });
        },
        remove(key: PrivateView, uid: string): void { if (uid === userId && active()) entries.delete(key); },
        revoke(): void { revoked = true; entries.clear(); },
    };
}
