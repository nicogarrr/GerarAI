import { Schema, model, models, type Document, type Model } from 'mongoose';

/**
 * Intentos de alta (una fila por intento que llega a la puerta de
 * autoaprobacion). Sirve para los limites por IP y por hora, para detectar un
 * buzon repetido y como auditoria de las autoaprobadas. Nunca guarda la IP en
 * claro (hash con sal) ni la contrasena. Caduca sola a los 35 dias.
 */
export interface SignupAttemptDoc extends Document {
    ipHash: string;
    mailboxKey: string;
    outcome: 'rejected' | 'pending' | 'approved';
    reason: string;
    /** Rellenado tras crear la cuenta; permite listar y revocar autoaprobadas. */
    userId: string | null;
    createdAt: Date;
}

const SignupAttemptSchema = new Schema<SignupAttemptDoc>(
    {
        ipHash: { type: String, required: true },
        mailboxKey: { type: String, default: '' },
        outcome: { type: String, enum: ['rejected', 'pending', 'approved'], required: true },
        reason: { type: String, default: '' },
        userId: { type: String, default: null },
        createdAt: { type: Date, default: () => new Date() },
    },
    { versionKey: false },
);

SignupAttemptSchema.index({ ipHash: 1, createdAt: -1 });
SignupAttemptSchema.index({ outcome: 1, createdAt: -1 });
SignupAttemptSchema.index({ mailboxKey: 1, outcome: 1 });
SignupAttemptSchema.index({ createdAt: 1 }, { expireAfterSeconds: 35 * 24 * 60 * 60 });

export const SignupAttempt: Model<SignupAttemptDoc> =
    (models?.SignupAttempt as Model<SignupAttemptDoc>) ||
    model<SignupAttemptDoc>('SignupAttempt', SignupAttemptSchema);

/** Interruptor de autoaprobacion (documento unico `key: 'auto-approve'`): kill switch sin deploy. */
export interface SignupGateSettingDoc extends Document {
    key: string;
    mode: 'auto' | 'pending';
    updatedAt: Date;
}

const SignupGateSettingSchema = new Schema<SignupGateSettingDoc>(
    {
        key: { type: String, required: true, unique: true },
        mode: { type: String, enum: ['auto', 'pending'], default: 'auto' },
        updatedAt: { type: Date, default: () => new Date() },
    },
    { versionKey: false },
);

export const SignupGateSetting: Model<SignupGateSettingDoc> =
    (models?.SignupGateSetting as Model<SignupGateSettingDoc>) ||
    model<SignupGateSettingDoc>('SignupGateSetting', SignupGateSettingSchema);

/** Contador atomico con caducidad (limites por IP/hora, tope global por hora, intentos del kill switch). */
export interface SignupCounterDoc extends Document {
    key: string;
    n: number;
    expireAt: Date;
}

const SignupCounterSchema = new Schema<SignupCounterDoc>(
    {
        key: { type: String, required: true, unique: true },
        n: { type: Number, default: 0 },
        expireAt: { type: Date, required: true },
    },
    { versionKey: false },
);
SignupCounterSchema.index({ expireAt: 1 }, { expireAfterSeconds: 0 });

export const SignupCounter: Model<SignupCounterDoc> =
    (models?.SignupCounter as Model<SignupCounterDoc>) ||
    model<SignupCounterDoc>('SignupCounter', SignupCounterSchema);

/** Token de formulario ya usado (un solo uso): el hash unico impide reutilizarlo. */
export interface SignupFormTokenDoc extends Document {
    tokenHash: string;
    expireAt: Date;
}

const SignupFormTokenSchema = new Schema<SignupFormTokenDoc>(
    {
        tokenHash: { type: String, required: true, unique: true },
        expireAt: { type: Date, required: true },
    },
    { versionKey: false },
);
SignupFormTokenSchema.index({ expireAt: 1 }, { expireAfterSeconds: 0 });

export const SignupFormToken: Model<SignupFormTokenDoc> =
    (models?.SignupFormToken as Model<SignupFormTokenDoc>) ||
    model<SignupFormTokenDoc>('SignupFormToken', SignupFormTokenSchema);
