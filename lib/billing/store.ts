import { connectToDatabase } from '@/database/mongoose';
import { BillingSubscription } from '@/database/models/billing-subscription.model';

import { FREE_SUBSCRIPTION, type SubscriptionState, type SubscriptionStatus } from './entitlements';
import type { SubscriptionUpdate } from './stripe';

export interface StoredSubscription extends SubscriptionState {
    stripeCustomerId: string | null;
    stripeSubscriptionId: string | null;
}

export async function getSubscription(userId: string): Promise<StoredSubscription> {
    await connectToDatabase();
    const doc = await BillingSubscription.findOne({ userId }).lean();
    if (!doc) {
        return { ...FREE_SUBSCRIPTION, stripeCustomerId: null, stripeSubscriptionId: null };
    }
    return {
        plan: doc.plan,
        status: (doc.status as SubscriptionStatus | null) ?? null,
        currentPeriodEndMs: doc.currentPeriodEnd ? new Date(doc.currentPeriodEnd).getTime() : null,
        cancelAtPeriodEnd: doc.cancelAtPeriodEnd === true,
        stripeCustomerId: doc.stripeCustomerId ?? null,
        stripeSubscriptionId: doc.stripeSubscriptionId ?? null,
    };
}

/**
 * Aplica una actualización del webhook de forma idempotente: si el
 * evento ya se aplicó o es más antiguo que el último aplicado, no toca
 * nada y devuelve false. Stripe reintenta y no garantiza orden.
 */
export async function applySubscriptionUpdate(update: SubscriptionUpdate): Promise<boolean> {
    if (!update.userId) return false;
    await connectToDatabase();
    const existing = await BillingSubscription.findOne({ userId: update.userId }).lean();
    if (existing) {
        if (existing.lastEventId === update.eventId) return false;
        if (update.eventCreated < (existing.lastEventCreated ?? 0)) return false;
        // checkout.session.completed (incomplete) no debe degradar una
        // suscripción ya activa si llega después del evento de estado.
        if (update.status === 'incomplete' && existing.status === 'active') return false;
    }
    await BillingSubscription.updateOne(
        { userId: update.userId },
        {
            $set: {
                stripeCustomerId: update.stripeCustomerId ?? existing?.stripeCustomerId ?? null,
                stripeSubscriptionId:
                    update.stripeSubscriptionId ?? existing?.stripeSubscriptionId ?? null,
                plan: update.plan,
                status: update.status,
                currentPeriodEnd: update.currentPeriodEndMs
                    ? new Date(update.currentPeriodEndMs)
                    : (existing?.currentPeriodEnd ?? null),
                cancelAtPeriodEnd: update.cancelAtPeriodEnd,
                lastEventId: update.eventId,
                lastEventCreated: update.eventCreated,
            },
        },
        { upsert: true },
    );
    return true;
}
