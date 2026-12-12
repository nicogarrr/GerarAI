'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { jsonBody, researchRequest } from '@/lib/research/client';

/**
 * Medición de producto propia (recurrencia): allowlist cerrada espejo de
 * data-engine/app/services/product_metrics.py. Sin texto libre, sin
 * tickers ni importes; el backend rechaza cualquier cosa fuera de la
 * lista. Best effort: medir nunca rompe la pantalla que se está usando.
 */
export type ProductEventName =
    | 'app_opened'
    | 'daily_brief_viewed'
    | 'digest_opened'
    | 'thesis_change_viewed'
    | 'decision_saved'
    | 'decision_reviewed'
    | 'portfolio_reconciled'
    | 'thesis_published'
    | 'watchlist_item_added'
    | 'alert_created'
    | 'cerebro_question_asked'
    | 'onboarding_step_completed';

export async function recordProductEvent(
    event: ProductEventName,
    props: Record<string, string> = {},
): Promise<void> {
    try {
        await requireAuthenticatedUser();
        await researchRequest('/api/product-metrics/events', {
            method: 'POST',
            body: jsonBody({ event, props }),
        });
    } catch {
        // La medición es secundaria: un fallo aquí no se le muestra al usuario.
    }
}
