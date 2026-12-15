'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { researchRequest } from '@/lib/research/client';

/** Presupuesto del calendario: el backend acota /catalysts a ~12,5 s
    (alcance 4 s + fuentes 8,5 s) y el esqueleto se declara vencido a los
    15 s. Sin esto, el cliente esperaba 15 s + reintento de timeout
    (1 s + 8 s = 24 s) duplicando el trabajo en el backend: esqueleto o
    error pasados los 20 s y sin eventos. 14 s sin reintento declara el
    fallo antes que el esqueleto y no apila una segunda ejecución. */
const CALENDAR_TIMEOUT_MS = 14_000;
const CALENDAR_REQUEST = { timeoutMs: CALENDAR_TIMEOUT_MS, retryOnTimeout: false } as const;

export type CatalystType = 'earnings' | 'dividend_ex' | 'dividend_payment' | 'filing_deadline' | 'corporate_action';

export type CatalystEvent = {
    date: string;
    ticker: string;
    type: CatalystType;
    title: string;
    detail: string | null;
    source: string;
    /** 'cartera' si es posición abierta, 'watchlist' si viene de la watchlist. */
    origin?: 'cartera' | 'watchlist';
};

export type CatalystCalendar = {
    status: 'ok' | 'partial' | 'unavailable';
    desde: string;
    hasta: string;
    held_count: number;
    /** Tickers US de la watchlist cruzados en resultados (fuera de cartera). */
    watchlist_count?: number;
    count: number;
    events: CatalystEvent[];
    errors: string[];
    /** Ausente en versiones anteriores. El estado global no identifica al proveedor. */
    incomplete_sources?: Array<'earnings' | 'dividends' | 'filings'>;
    // Días servidos desde copia guardada (>1 h, actualización pendiente o
    // fallida): la página lo declara, nunca lo disimula.
    stale_days?: string[];
};

/** GET /api/calendar/catalysts — catalizadores de posiciones y watchlist (14 días por defecto). */
export async function getCatalystCalendar(options?: { desde?: string; hasta?: string }): Promise<CatalystCalendar> {
    await requireAuthenticatedUser();
    const isoDay = /^\d{4}-\d{2}-\d{2}$/;
    const params = new URLSearchParams();
    if (options?.desde && isoDay.test(options.desde)) params.set('desde', options.desde);
    if (options?.hasta && isoDay.test(options.hasta)) params.set('hasta', options.hasta);
    const query = params.size > 0 ? `?${params.toString()}` : '';
    return researchRequest<CatalystCalendar>(`/api/calendar/catalysts${query}`, CALENDAR_REQUEST);
}

export type FollowedEarningsEvent = {
    ticker: string;
    company: string;
    /** Bolsa de la empresa seguida (Company.exchange); null/ausente si no consta. Alias BME del registro IR. */
    exchange?: string | null;
    origin: 'cartera' | 'watchlist';
    date: string;
    /** Solo la franja que publica la fuente; nunca una hora. */
    session: 'pre_market' | 'after_market' | null;
    /** Trimestre cerrado que informa la fuente (p. ej. "Sep/2026"). */
    fiscal_label: string | null;
    /** true confirmada, false estimada, null la fuente no lo dice. */
    confirmed: boolean | null;
    source: string;
    source_url: string | null;
};

export type FollowedEarningsCalendar = {
    desde: string;
    hasta: string;
    followed_count: number;
    count: number;
    days: { date: string; events: FollowedEarningsEvent[] }[];
    without_date_in_range: string[];
    /** Subconjunto con fecha futura caducada (sin renovar): no equivale a "sin publicar". */
    stale_date_in_range?: string[];
};

/** GET /api/calendar/followed — resultados de cartera + watchlist agrupados por día (60 días). */
export async function getFollowedEarnings(options?: { desde?: string; hasta?: string }): Promise<FollowedEarningsCalendar> {
    await requireAuthenticatedUser();
    const isoDay = /^\d{4}-\d{2}-\d{2}$/;
    const params = new URLSearchParams();
    if (options?.desde && isoDay.test(options.desde)) params.set('desde', options.desde);
    if (options?.hasta && isoDay.test(options.hasta)) params.set('hasta', options.hasta);
    const query = params.size > 0 ? `?${params.toString()}` : '';
    return researchRequest<FollowedEarningsCalendar>(`/api/calendar/followed${query}`, CALENDAR_REQUEST);
}

export type DividendCalendarEvent = {
    symbol: string;
    company: string | null;
    /** Día del calendario publicado por NASDAQ (fecha ex-dividendo). */
    date: string;
    ex_date: string | null;
    payment_date: string | null;
    record_date: string | null;
    /** Importe por acción tal como lo publica la fuente; null si no lo da. */
    amount: number | null;
};

export type DividendCalendar = {
    status: 'ok' | 'partial' | 'unavailable';
    desde: string;
    hasta: string;
    count: number;
    events: DividendCalendarEvent[];
    errors: string[];
    stale_days?: string[];
};

/** GET /api/calendar/dividends — todo el mercado US que publica NASDAQ (7 días por defecto). */
export async function getDividendCalendar(options?: { desde?: string; hasta?: string }): Promise<DividendCalendar> {
    await requireAuthenticatedUser();
    const isoDay = /^\d{4}-\d{2}-\d{2}$/;
    const params = new URLSearchParams();
    if (options?.desde && isoDay.test(options.desde)) params.set('desde', options.desde);
    if (options?.hasta && isoDay.test(options.hasta)) params.set('hasta', options.hasta);
    const query = params.size > 0 ? `?${params.toString()}` : '';
    return researchRequest<DividendCalendar>(`/api/calendar/dividends${query}`, CALENDAR_REQUEST);
}

export type IpoEvent = {
    /** Ticker propuesto; null si la fuente aún no lo publica. */
    symbol: string | null;
    company: string | null;
    exchange: string | null;
    /** Fecha de salida (fijada) o prevista; null si la fuente no la da. */
    date: string | null;
    /** Precio o rango tal cual lo publica la fuente ("15.00-17.00"). */
    price: string | null;
    shares: string | null;
    offer_amount: string | null;
    /** 'upcoming' = prevista, 'priced' = precio fijado en el periodo. */
    status: 'upcoming' | 'priced';
    source: string;
};

export type IpoCalendar = {
    status: 'ok' | 'partial' | 'unavailable';
    months: string[];
    count: number;
    events: IpoEvent[];
    errors: string[];
    // Meses servidos desde copia guardada (>1 h, actualización pendiente o
    // fallida): la página lo declara, nunca lo disimula.
    stale_months?: string[];
};

/** GET /api/calendar/ipos — salidas a bolsa US del mes en curso y el siguiente (NASDAQ público). */
export async function getIpoCalendar(): Promise<IpoCalendar> {
    await requireAuthenticatedUser();
    return researchRequest<IpoCalendar>('/api/calendar/ipos', CALENDAR_REQUEST);
}
