/**
 * Descarte del aviso «Hay una nueva versión lista» (auditorías 9/10/11,
 * 11-dic-2026).
 *
 * El aviso reaparecía en CADA carga completa aunque se pulsara «Ahora no»:
 * el descarte solo cerraba el toast sin persistir nada, y en cada carga el
 * efecto volvía a ver `registration.waiting` y re-preguntaba. El descarte
 * se persiste en localStorage con clave POR VERSIÓN del service worker
 * (`SW_VERSION` de public/sw.js): una versión nueva vuelve a avisar una
 * vez; la descartada no vuelve a molestar.
 *
 * Only a response from the waiting worker itself establishes its version.
 */
export const SW_UPDATE_DISMISSAL_PREFIX = 'gerarai:sw-update-dismissed:';

export function requestWaitingWorkerVersion(worker: Pick<ServiceWorker, 'postMessage'>): Promise<string | null> {
    if (typeof MessageChannel === 'undefined') return Promise.resolve(null);
    return new Promise((resolve) => {
        const { port1, port2 } = new MessageChannel();
        const finish = (version: string | null) => {
            clearTimeout(timer);
            port1.close();
            port2.close();
            resolve(version);
        };
        const timer = setTimeout(() => finish(null), 350);
        port1.onmessage = ({ data }) => {
            const version = data?.type === 'SW_VERSION' && typeof data.version === 'string' ? data.version.trim() : '';
            finish(/^[0-9A-Za-z._-]{1,64}$/.test(version) ? version : null);
        };
        try { worker.postMessage({ type: 'GET_SW_VERSION' }, [port2]); }
        catch { finish(null); }
    });
}

export function swUpdateDismissalKey(version: string): string {
    return `${SW_UPDATE_DISMISSAL_PREFIX}${version}`;
}

export type DismissalStorage = {
    getItem(key: string): string | null;
    setItem(key: string, value: string): void;
};

function defaultStorage(): DismissalStorage | null {
    try {
        return typeof localStorage !== 'undefined' ? localStorage : null;
    } catch {
        return null;
    }
}

/** ¿Se descartó ya el aviso para esta versión del SW? Sin storage, no. */
export function isSwUpdateDismissed(version: string, storage: DismissalStorage | null = defaultStorage()): boolean {
    if (!version || !storage) return false;
    try {
        return storage.getItem(swUpdateDismissalKey(version)) !== null;
    } catch {
        return false;
    }
}

/** Persiste el descarte para esta versión del SW. Sin storage, no hace nada. */
export function dismissSwUpdate(version: string, storage: DismissalStorage | null = defaultStorage()): void {
    if (!version) return;
    try {
        storage?.setItem(swUpdateDismissalKey(version), new Date().toISOString());
    } catch {
        // localStorage lleno o bloqueado: el aviso reaparecerá, como hoy.
    }
}
