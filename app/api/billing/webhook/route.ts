import { billingConfig } from '@/lib/billing/config';
import { applySubscriptionUpdate } from '@/lib/billing/store';
import {
    subscriptionUpdateFromEvent,
    verifyWebhookSignature,
    type StripeEvent,
} from '@/lib/billing/stripe';

/**
 * Webhook de Stripe: única vía por la que un pago concede plan.
 * Firma verificada sobre el cuerpo crudo, aplicación idempotente y
 * eventos desconocidos aceptados con 200 (Stripe reintenta los no-2xx;
 * un evento que no nos toca no debe convertirse en reintentos).
 * Con el cobro apagado responde 503 para que Stripe reintente cuando
 * se encienda, en vez de perder el evento.
 */
export async function POST(request: Request) {
    const config = billingConfig();
    if (!config.enabled || !config.webhookSecret) {
        return Response.json(
            { error: 'billing_not_enabled' },
            { status: 503, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const payload = await request.text();
    const signature = request.headers.get('stripe-signature');
    if (!verifyWebhookSignature(payload, signature, config.webhookSecret)) {
        return Response.json(
            { error: 'invalid_signature' },
            { status: 400, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    let event: StripeEvent;
    try {
        event = JSON.parse(payload) as StripeEvent;
    } catch {
        return Response.json(
            { error: 'invalid_json' },
            { status: 400, headers: { 'Cache-Control': 'no-store' } },
        );
    }
    const update = subscriptionUpdateFromEvent(event);
    if (update) {
        await applySubscriptionUpdate(update);
    }
    return Response.json({ received: true }, { headers: { 'Cache-Control': 'no-store' } });
}
