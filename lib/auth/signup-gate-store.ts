import { createHash } from 'node:crypto';

import { connectToDatabase } from '@/database/mongoose';
import {
    SignupAttempt,
    SignupCounter,
    SignupFormToken,
    SignupGateSetting,
} from '@/database/models/signup-gate.model';
import { emailMailboxKey, type GateSwitchMode } from '@/lib/auth/signup-gate';

const SWITCH_KEY = 'auto-approve';
const SWITCH_CACHE_MS = 30_000;
const MAILBOX_WINDOW_MS = 30 * 24 * 60 * 60 * 1000;

let switchCache: { mode: GateSwitchMode; at: number } | null = null;

/** Solo para tests y para el endpoint del interruptor: fuerza releer. */
export function resetSwitchCache(): void {
    switchCache = null;
}

/**
 * Interruptor leido con cache de 30 s (`maxAgeMs=0` fuerza lectura). Sin
 * documento = `auto` (el env ALLOW_AUTO_APPROVE sigue mandando). Error de
 * lectura = null: la puerta lo trata como pending (fail-closed).
 */
export async function readSwitchMode(maxAgeMs: number = SWITCH_CACHE_MS, now: number = Date.now()): Promise<GateSwitchMode | null> {
    if (maxAgeMs > 0 && switchCache && now - switchCache.at < maxAgeMs) return switchCache.mode;
    try {
        await connectToDatabase();
        const doc = await SignupGateSetting.findOne({ key: SWITCH_KEY }).lean();
        const mode: GateSwitchMode = doc?.mode === 'pending' ? 'pending' : 'auto';
        switchCache = { mode, at: now };
        return mode;
    } catch {
        return null;
    }
}

export async function writeSwitchMode(mode: GateSwitchMode): Promise<void> {
    await connectToDatabase();
    await SignupGateSetting.updateOne(
        { key: SWITCH_KEY },
        { $set: { mode, updatedAt: new Date() } },
        { upsert: true },
    );
    switchCache = { mode, at: Date.now() };
}

/**
 * Contador atomico: $inc con upsert y devuelve el valor YA incrementado, asi
 * 30 altas en paralelo reciben 1..30 y nunca dos el mismo numero. Una carrera
 * del upsert (clave duplicada) se reintenta una vez.
 */
export async function incrementCounter(key: string, ttlMs: number, now: number = Date.now()): Promise<number> {
    await connectToDatabase();
    const run = () => SignupCounter.findOneAndUpdate(
        { key },
        { $inc: { n: 1 }, $setOnInsert: { expireAt: new Date(now + ttlMs) } },
        { upsert: true, new: true },
    ).lean();
    try {
        return (await run())?.n ?? Number.POSITIVE_INFINITY;
    } catch (error) {
        if ((error as { code?: number })?.code !== 11000) throw error;
        return (await run())?.n ?? Number.POSITIVE_INFINITY;
    }
}

/** Devuelve una reserva de `incrementCounter` (nunca baja de 0). Lanza si Mongo falla. */
export async function releaseCounter(key: string): Promise<void> {
    await connectToDatabase();
    await SignupCounter.updateOne({ key, n: { $gt: 0 } }, { $inc: { n: -1 } });
}

/** true solo la primera vez que se presenta este token (hash unico en Mongo). */
export async function consumeFormToken(token: string, ttlMs: number, now: number = Date.now()): Promise<boolean> {
    await connectToDatabase();
    try {
        await SignupFormToken.create({
            tokenHash: createHash('sha256').update(token).digest('hex'),
            expireAt: new Date(now + ttlMs),
        });
        return true;
    } catch (error) {
        if ((error as { code?: number })?.code === 11000) return false;
        throw error;
    }
}

/** Buzon ya usado por una cuenta realmente creada en los ultimos 30 dias. Lanza si Mongo falla. */
export async function mailboxAlreadyUsed(email: unknown, now: number = Date.now()): Promise<boolean> {
    const mailboxKey = emailMailboxKey(email);
    if (!mailboxKey) return false;
    await connectToDatabase();
    const found = await SignupAttempt.exists({
        mailboxKey,
        // Solo cuentas creadas: un alta fallida (p. ej. contrasena corta) no bloquea el reintento.
        userId: { $ne: null },
        outcome: { $in: ['approved', 'pending'] },
        createdAt: { $gte: new Date(now - MAILBOX_WINDOW_MS) },
    });
    return found !== null;
}

export async function recordAttempt(args: {
    ipHash: string;
    email: unknown;
    outcome: 'rejected' | 'pending' | 'approved';
    reason: string;
}): Promise<string | null> {
    try {
        await connectToDatabase();
        const doc = await SignupAttempt.create({
            ipHash: args.ipHash,
            mailboxKey: emailMailboxKey(args.email),
            outcome: args.outcome,
            reason: args.reason.slice(0, 40),
        });
        return String(doc._id);
    } catch {
        return null;
    }
}

export async function attachUser(attemptId: string | null, userId: string): Promise<void> {
    if (!attemptId) return;
    try {
        await connectToDatabase();
        await SignupAttempt.updateOne({ _id: attemptId }, { $set: { userId } });
    } catch {
        // La auditoria no puede romper el alta.
    }
}
