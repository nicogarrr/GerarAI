import type { AiAvailability } from '@/lib/actions/ai-availability.actions';

const REASON_LABELS = {
    quota: 'brain.aiAvailability.reasonQuota',
    payment: 'brain.aiAvailability.reasonPayment',
    origin: 'brain.aiAvailability.reasonOrigin',
    disabled: 'brain.aiAvailability.reasonDisabled',
    fallback: 'brain.aiAvailability.reasonFallback',
    not_probed: null,
} as const satisfies Record<AiAvailability['reason'], string | null>;

export function aiAvailabilityReasonKey(status: AiAvailability) {
    return REASON_LABELS[status.reason] ?? null;
}

/**
 * Cuota del proveedor agotada CON fecha de renovación conocida y futura
 * (el backend solo adjunta `resets_at` en ese caso, también en degradado
 * con respaldo). El Cerebro hace fail-fast con ella: no llama al proveedor
 * ni espera a que la cadena de respaldos agote su plazo (>20 s medidos en
 * móvil el 2026-12-14 con la cuota mensual agotada); dice la fecha y la
 * relectura automática al renovarse desbloquea sola. Devuelve la fecha ISO
 * o null si no hay cuota agotada conocida.
 */
export function knownQuotaResetAt(status: AiAvailability | null, now = Date.now()): string | null {
    if (!status || (status.state !== 'paused' && status.state !== 'degraded')) return null;
    if (!status.resets_at) return null;
    const moment = new Date(status.resets_at).getTime();
    return Number.isFinite(moment) && moment > now ? status.resets_at : null;
}

/**
 * Cuota agotada conocida aunque el backend no adjunte fecha de renovación
 * (o la adjunta ya pasada): motivo quota/payment en pausa o degradado, o
 * fecha futura. Sin esto, el Cerebro enviaba igual, la cadena de respaldos
 * tardaba >20 s en móvil y devolvía un error genérico del proveedor
 * (auditoría 2026-12-14 19:48). Con bloqueo conocido se dice la pausa y,
 * si la API la da, la espera o la fecha; nunca se inventa una fecha.
 */
export function knownQuotaBlock(status: AiAvailability | null, now = Date.now()): boolean {
    if (!status || (status.state !== 'paused' && status.state !== 'degraded')) return false;
    return status.reason === 'quota' || status.reason === 'payment'
        || knownQuotaResetAt(status, now) !== null;
}
