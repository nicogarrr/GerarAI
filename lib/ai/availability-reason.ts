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
