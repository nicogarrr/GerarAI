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
