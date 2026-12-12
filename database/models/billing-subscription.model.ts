import { Schema, model, models, type Document, type Model } from 'mongoose';

/**
 * Suscripción de pago por usuario (Stripe). Una fila por usuario: el
 * webhook actualiza en sitio con guarda de idempotencia (último evento
 * aplicado por id y fecha de creación en Stripe, para que un reintento
 * o un evento desordenado no pise un estado más nuevo).
 * No guarda datos de tarjeta: eso vive solo en Stripe.
 */
export interface BillingSubscriptionDoc extends Document {
    userId: string;
    stripeCustomerId: string | null;
    stripeSubscriptionId: string | null;
    plan: 'free' | 'inversor' | 'pro';
    status: string | null;
    currentPeriodEnd: Date | null;
    cancelAtPeriodEnd: boolean;
    lastEventId: string | null;
    lastEventCreated: number;
    createdAt: Date;
    updatedAt: Date;
}

const BillingSubscriptionSchema = new Schema<BillingSubscriptionDoc>(
    {
        userId: { type: String, required: true },
        stripeCustomerId: { type: String, default: null },
        stripeSubscriptionId: { type: String, default: null },
        plan: { type: String, enum: ['free', 'inversor', 'pro'], default: 'free' },
        status: { type: String, default: null },
        currentPeriodEnd: { type: Date, default: null },
        cancelAtPeriodEnd: { type: Boolean, default: false },
        lastEventId: { type: String, default: null },
        lastEventCreated: { type: Number, default: 0 },
    },
    { timestamps: true },
);

BillingSubscriptionSchema.index({ userId: 1 }, { unique: true });
BillingSubscriptionSchema.index({ stripeCustomerId: 1 });
BillingSubscriptionSchema.index({ stripeSubscriptionId: 1 });

export const BillingSubscription: Model<BillingSubscriptionDoc> =
    (models?.BillingSubscription as Model<BillingSubscriptionDoc>)
    || model<BillingSubscriptionDoc>('BillingSubscription', BillingSubscriptionSchema);
