import { connectToDatabase } from '@/database/mongoose';
import { SignupAttempt, SignupGateSetting } from '@/database/models/signup-gate.model';
import {
    emailMailboxKey,
    type GateInputs,
    type GateSwitchMode,
} from '@/lib/auth/signup-gate';

const SWITCH_KEY = 'auto-approve';
const SWITCH_CACHE_MS = 30_000;
const HOUR_MS = 60 * 60 * 1000;
const MAILBOX_WINDOW_MS = 30 * 24 * HOUR_MS;

let switchCache: { mode: GateSwitchMode; at: number } | null = null;

/** Solo para tests y para el endpoint del interruptor: fuerza releer. */
export function resetSwitchCache(): void {
    switchCache = null;
}

/**
 * Interruptor leido con cache de 30 s. Sin documento = `auto` (el env
 * ALLOW_AUTO_APPROVE sigue mandando). Error de lectura = null: la puerta lo
 * trata como pending (fail-closed).
 */
export async function readSwitchMode(now: number = Date.now()): Promise<GateSwitchMode | null> {
    if (switchCache && now - switchCache.at < SWITCH_CACHE_MS) return switchCache.mode;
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

/** Contadores para la puerta; null si no se pudieron leer. */
export async function readCounters(
    ipHash: string,
    email: unknown,
    now: number = Date.now(),
): Promise<NonNullable<GateInputs['counters']> | null> {
    try {
        await connectToDatabase();
        const hourAgo = new Date(now - HOUR_MS);
        const mailboxKey = emailMailboxKey(email);
        const [ipAttemptsLastHour, approvedLastHour, used] = await Promise.all([
            SignupAttempt.countDocuments({ ipHash, createdAt: { $gte: hourAgo } }),
            SignupAttempt.countDocuments({ outcome: 'approved', createdAt: { $gte: hourAgo } }),
            mailboxKey
                ? SignupAttempt.exists({
                    mailboxKey,
                    // Solo cuentas realmente creadas: un alta fallida (p. ej. contrasena corta) no bloquea el reintento.
                    userId: { $ne: null },
                    outcome: { $in: ['approved', 'pending'] },
                    createdAt: { $gte: new Date(now - MAILBOX_WINDOW_MS) },
                })
                : Promise.resolve(null),
        ]);
        return { ipAttemptsLastHour, approvedLastHour, mailboxAlreadyUsed: used !== null };
    } catch {
        return null;
    }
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
        await SignupAttempt.updateOne({ _id: attemptId }, { $set: { userId } });
    } catch {
        // La auditoria no puede romper el alta.
    }
}
