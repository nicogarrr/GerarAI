'use server';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getT } from '@/lib/i18n/server';
import { researchRequest } from '@/lib/research/client';
import { isQuarantinedFairValue } from '@/lib/research/valuation-calibration';
import type { PriceEvent } from '@/lib/market/price-events';

export type ChartEvents = {
    events: PriceEvent[];
    averageCost: number | null;
    /** Divisa/unidad del coste medio (la de la empresa: puede ser subunidad
     *  GBp/ZAc/ILa); sin ella el gráfico lo pintaba tal cual sobre velas ya
     *  normalizadas a la unidad mayor (línea ×100 en Londres/Johannesburgo/
     *  Tel Aviv). Null solo si el timeline no la declara. */
    averageCostCurrency: string | null;
    firstBuyDate: string | null;
    holdingNotice: string | null;
    eventsNotice: string | null;
    target: number | null;
    targetCurrency: string | null;
    /** Valor justo canónico (tesis publicada o motor) para su línea en el
     *  gráfico; null si no hay cifra o la lectura falla (nunca se inventa). */
    fairValue: { value: number; currency: string | null; label: string; publishable: boolean; stale: boolean } | null;
};

type TimelineOut = {
    currency?: string | null;
    events?: PriceEvent[];
    holding?: { average_cost?: number | null; first_buy_date?: string | null; notice?: string | null } | null;
    // #6009: el timeline viene acotado (500 eventos); el backend informa del
    // recorte con total/truncated/returned_* y un notice fijo. Sin estos campos
    // el aviso se descartaba y el grafico mentia por omision.
    total?: number | null;
    truncated?: boolean | null;
    returned_desde?: string | null;
    returned_hasta?: string | null;
    notice?: string | null;
};

// Texto fijo que emite el backend (company_events timeline) cuando el tramo
// viene recortado. Se sirve traducido; un aviso desconocido pasa tal cual
// (precedente: BACKEND_HOLDING_NOTICE).
const BACKEND_TIMELINE_NOTICE = 'Se muestran solo los eventos más recientes del rango. Hay eventos omitidos; el primer día mostrado puede estar incompleto. Reduce el rango de fechas para consultar el resto.';

// Texto fijo que emite el backend (company_events_service.stored_holding) cuando el coste medio no
// es comparable. Es un aviso de calidad del dato, no una etiqueta de fuente; se sirve traducido
// desde research.chart.holdingNotice y un aviso desconocido pasa tal cual (precedente: split-text).
const BACKEND_HOLDING_NOTICE = 'Coste medio no comparable: faltan cantidades/costes válidos o las divisas no coinciden. No se ha inferido un tipo de cambio.';
// Estimaciones etiquetadas del coste en revisión (stored_holding): la
// misma cifra sin verificar que enseña el panel de posición, traducida;
// antes pasaban en español fijo también en la interfaz en inglés.
const BACKEND_HOLDING_NOTICE_ESTIMATED = 'Precio medio estimado desde tus operaciones importadas: el coste del extracto IBKR está en revisión.';
const BACKEND_HOLDING_NOTICE_STORED = 'Precio medio sin verificar del extracto IBKR: el coste está en revisión.';
const BACKEND_HOLDING_NOTICE_MIXED = 'Precio medio combinado: incluye operaciones importadas y coste del extracto IBKR sin verificar.';
type TargetsOut = { currency?: string | null; consensus?: { mean?: number | null } | null };
type FairValueOut = { value?: number | null; currency?: string | null; label?: string | null; source?: string | null; publishable?: boolean; stale?: boolean; plausibility_warning?: { ratio_to_price?: number | null } | null };

const DAY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Eventos guardados del tramo visible del gráfico (solo base de datos, sin proveedores) y el
 * consenso de analistas que la ficha ya pide (caché del motor) para la línea de objetivo.
 */
export async function getChartEvents(ticker: string, desde: string, hasta: string): Promise<ChartEvents> {
    await requireAuthenticatedUser();
    if (!/^[A-Z0-9.^-]{1,24}$/.test(ticker) || !DAY.test(desde) || !DAY.test(hasta)) throw new Error('Rango o empresa no válido');
    const symbol = encodeURIComponent(ticker);
    const [t, timeline, targets, fair] = await Promise.all([
        getT(),
        researchRequest<TimelineOut>(`/api/companies/${symbol}/events/timeline?desde=${desde}&hasta=${hasta}`, { timeoutMs: 12000 }).catch(() => null),
        researchRequest<TargetsOut>(`/api/companies/${symbol}/analyst-targets`, { timeoutMs: 14000 }).catch(() => null),
        // Misma cifra canónica que watchlist/screener/inicio (tesis > motor):
        // el gráfico deja de mostrar solo el objetivo de analistas.
        researchRequest<FairValueOut>(`/api/valuation/${symbol}/fair-value`, { timeoutMs: 14000 }).catch(() => null),
    ]);
    const notice = timeline?.holding?.notice ?? null;
    const events = (timeline?.events ?? []).filter((e) => e && e.date && e.source);
    // Aviso de recorte del timeline (distinto del holdingNotice: habla del
    // numero de eventos mostrados, no de la calidad del coste medio). Prioridad:
    // el texto fijo del backend traducido; un notice desconocido pasa tal cual;
    // sin notice, se compone desde total/truncated.
    const timelineNotice = timeline?.notice ?? null;
    const eventsNotice = timelineNotice === BACKEND_TIMELINE_NOTICE
        ? t('research.chart.eventsTruncatedNotice')
        : timelineNotice ?? (timeline?.truncated && typeof timeline?.total === 'number' && timeline.total > events.length
            ? t(timeline.total === 1 ? 'research.chart.eventsNoticeOne' : 'research.chart.eventsNotice', { shown: events.length, total: timeline.total })
            : null);
    const mean = targets?.consensus?.mean;
    return {
        events,
        averageCost: timeline?.holding?.average_cost ?? null,
        averageCostCurrency: typeof timeline?.currency === 'string' && timeline.currency.trim() ? timeline.currency.trim() : null,
        firstBuyDate: timeline?.holding?.first_buy_date ?? null,
        holdingNotice: notice === BACKEND_HOLDING_NOTICE ? t('research.chart.holdingNotice')
            : notice === BACKEND_HOLDING_NOTICE_ESTIMATED ? t('research.chart.holdingNoticeEstimated')
            : notice === BACKEND_HOLDING_NOTICE_STORED ? t('research.chart.holdingNoticeStored')
            : notice === BACKEND_HOLDING_NOTICE_MIXED ? t('research.chart.holdingNoticeMixed')
            : notice,
        eventsNotice,
        target: typeof mean === 'number' && Number.isFinite(mean) && mean > 0 ? mean : null,
        targetCurrency: targets?.currency ?? null,
        // Cuarentena general también en el gráfico: la tarjeta de valor
        // justo, Inicio/Cartera y el screener retienen el extremo no
        // publicable, pero esta raíz descartaba `plausibility_warning` y
        // la línea se dibujaba igual (sin %, pero estirando la escala
        // hasta una cifra que la ficha vecina declara no publicable).
        fairValue: typeof fair?.value === 'number' && Number.isFinite(fair.value) && fair.value > 0 && fair.source
            && !isQuarantinedFairValue(fair.publishable, fair.plausibility_warning)
            ? {
                value: fair.value,
                currency: typeof fair.currency === 'string' && fair.currency.trim() ? fair.currency.trim() : null,
                label: fair.label?.trim() || 'Valor justo',
                publishable: fair.publishable === true,
                stale: fair.stale === true,
            }
            : null,
    };
}
