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
 * Cuota agotada CON fecha de renovación conocida y futura. Solo bloquea
 * cuando el backend dice que NO se puede empezar (`can_start=false`, en
 * pausa): en degradado hay un respaldo activo (p. ej. Gemini con la cuota
 * de OpenCode Go agotada) y bloquear el envío dejaba el Cerebro muerto
 * pese a tener proveedor disponible (bug 2026-12-15). Devuelve la fecha
 * ISO o null si no hay pausa por cuota con renovación conocida.
 */
export function knownQuotaResetAt(status: AiAvailability | null, now = Date.now()): string | null {
    if (!status || status.can_start || status.state !== 'paused') return null;
    if (!status.resets_at) return null;
    const moment = new Date(status.resets_at).getTime();
    return Number.isFinite(moment) && moment > now ? status.resets_at : null;
}

/**
 * Bloqueo por cuota SOLO cuando ningún candidato puede responder
 * (`can_start=false` en pausa, motivo quota/payment o renovación futura).
 * En degradado (`can_start=true`) hay respaldo activo —Gemini responde
 * aunque la cuota de OpenCode Go esté agotada— y el envío debe seguir
 * habilitado con el aviso honesto de respaldo; bloquearlo era el bug
 * «Enviar deshabilitado por cuota pese a Gemini disponible».
 */
export function knownQuotaBlock(status: AiAvailability | null, now = Date.now()): boolean {
    if (!status || status.can_start || status.state !== 'paused') return false;
    return status.reason === 'quota' || status.reason === 'payment'
        || knownQuotaResetAt(status, now) !== null;
}
