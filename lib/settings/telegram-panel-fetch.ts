import type { TelegramStatus, TelegramSubscription } from '@/lib/actions/telegram.actions';

export type TelegramPanelData = {
    /** Nunca null al resolver: sin estado la lectura lanza (ver abajo). */
    status: TelegramStatus;
    subscriptions: TelegramSubscription[] | null;
};

/** Lo que de verdad viaja en el cuerpo {data, error} de la ruta: en error de
 *  sección el fallback es {status: null, subscriptions: null} junto a la
 *  clave de error. Ese null NO es «Telegram sin configurar» — eso llega como
 *  un status presente con configured/enabled a false y el panel lo pinta —
 *  sino «no se pudo leer», y fetchTelegramPanel lo convierte en lanzo. */
export type TelegramPanelWireData =
    | TelegramPanelData
    | { status: null; subscriptions: null };

/** Lectura de montaje del panel de Telegram en /settings: UNA GET propia
 *  (estado + suscripciones en paralelo en el servidor) en vez de las dos
 *  server actions de cliente, que se ejecutan EN SERIE (medido en prod,
 *  7-dic-2026: 2 POSTs seguidos de ~0,4 s cada uno). Lanza ante error de
 *  sección, HTTP o estado ausente: el panel pinta su error visible con
 *  reintento, igual que cuando la action de estado rechazaba. */
export async function fetchTelegramPanel(): Promise<TelegramPanelData> {
    // Sin timeout el fetch podía quedarse colgado y el panel en
    // «Comprobando el estado de Telegram…» para siempre (auditoría 6,
    // hallazgo 13): a los 15 s el error visible con reintento toma el relevo.
    const res = await fetch('/api/settings/telegram', { cache: 'no-store', signal: AbortSignal.timeout(15_000) });
    if (!res.ok) throw new Error(`telegram panel http ${res.status}`);
    const body = (await res.json()) as { data?: TelegramPanelWireData; error?: string | null };
    if (body.error || !body.data || !body.data.status) {
        throw new Error(body.error ?? 'telegram panel: estado ausente');
    }
    return body.data;
}
