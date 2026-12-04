import { createHash } from 'node:crypto';

import { ObjectId } from 'mongodb';

import { connectToDatabase } from '@/database/mongoose';
import { AccountApproval } from '@/database/models/account-approval.model';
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

/** Ventana en la que una autoaprobacion sigue siendo revocable desde el endpoint del interruptor. */
export const REVOCABLE_WINDOW_MS = 24 * 60 * 60 * 1000;
const LIST_LIMIT = 200;

export type AutoApprovedRow = {
    userId: string;
    email: string;
    name: string;
    approvedAt: string;
    accountStatus: string;
};

async function usersCollection() {
    const mongoose = await connectToDatabase();
    const db = mongoose?.connection?.db;
    if (!db) throw new Error('mongo_unavailable');
    return { db, users: db.collection('user') };
}

/** Cuentas autoaprobadas en las ultimas 24 h (mas recientes primero, maximo 200). Lanza si Mongo falla. */
export async function listAutoApproved(now: number = Date.now()): Promise<AutoApprovedRow[]> {
    await connectToDatabase();
    const attempts = await SignupAttempt.find({
        outcome: 'approved',
        userId: { $ne: null },
        createdAt: { $gte: new Date(now - REVOCABLE_WINDOW_MS) },
    }).sort({ createdAt: -1 }).limit(LIST_LIMIT).lean();
    const valid = attempts.filter((a) => ObjectId.isValid(String(a.userId)));
    if (valid.length === 0) return [];
    const { users } = await usersCollection();
    // Una sola consulta con $in (antes una por cuenta).
    const found = await users
        .find({ _id: { $in: valid.map((a) => new ObjectId(String(a.userId))) } }, { projection: { email: 1, name: 1, accountStatus: 1 } })
        .toArray();
    const byId = new Map(found.map((u) => [String(u._id), u]));
    const rows: AutoApprovedRow[] = [];
    for (const attempt of valid) {
        const userId = String(attempt.userId);
        const user = byId.get(userId);
        if (!user) continue;
        rows.push({
            userId,
            email: String(user.email ?? ''),
            name: String(user.name ?? ''),
            approvedAt: new Date(attempt.createdAt).toISOString(),
            accountStatus: String(user.accountStatus ?? 'approved'),
        });
    }
    return rows;
}

export type RevokeResult = 'revoked' | 'revoked_record_not_finalized' | 'invalid_id' | 'not_auto_approved' | 'not_found' | 'not_active';

/**
 * Revoca una cuenta autoaprobada de las ultimas 24 h: la deja `rejected`, cierra
 * sus sesiones y refleja la decision en su registro de aprobacion. Solo cuentas
 * que la puerta aprobo (cualquier otro userId, p. ej. el de Nico, da
 * `not_auto_approved`) y solo si siguen `approved`. Lanza si Mongo falla.
 */
export async function revokeAutoApproved(userId: unknown, now: number = Date.now()): Promise<RevokeResult> {
    if (typeof userId !== 'string' || !ObjectId.isValid(userId) || userId.length !== 24) return 'invalid_id';
    await connectToDatabase();
    const auto = await SignupAttempt.exists({
        userId,
        outcome: 'approved',
        createdAt: { $gte: new Date(now - REVOCABLE_WINDOW_MS) },
    });
    if (!auto) return 'not_auto_approved';
    const { db, users } = await usersCollection();
    const id = new ObjectId(userId);
    const current = await users.findOne({ _id: id }, { projection: { accountStatus: 1 } });
    if (!current) return 'not_found';
    if (current.accountStatus != null && current.accountStatus !== 'approved') {
        // Ya rechazada (revocacion previa que pudo quedarse a medias): un reintento
        // cierra igualmente sus sesiones. Idempotente; no toca nada mas.
        if (current.accountStatus === 'rejected') await db.collection('session').deleteMany({ userId: id });
        return 'not_active';
    }
    // 1) Decision registrada PRIMERO (como en approvals/decide): si falla, no se toca
    // al usuario y el endpoint responde 503 (reintentable). Asi un registro que diga
    // `approved` nunca puede reabrir una cuenta revocada al reconciliar.
    await AccountApproval.updateOne(
        { userId },
        { $set: { decision: 'rejected', decidedAt: new Date(now), appliedAt: null } },
    );
    // 2) Aplicar al usuario y cerrar sesiones.
    const updated = await users.updateOne(
        { _id: id, accountStatus: { $in: ['approved', null] } },
        { $set: { accountStatus: 'rejected' } },
    );
    if (updated.matchedCount !== 1) {
        // Carrera: otra revocacion/decision cambio el estado entre la lectura y el update.
        // Si quedo rechazada, cerrar sesiones por si la otra via no llego a hacerlo.
        const after = await users.findOne({ _id: id }, { projection: { accountStatus: 1 } });
        if (after?.accountStatus === 'rejected') await db.collection('session').deleteMany({ userId: id });
        return after ? 'not_active' : 'not_found';
    }
    await db.collection('session').deleteMany({ userId: id });
    // 3) Marcar aplicada. Si falla, la cuenta YA esta revocada y el registro dice
    // `rejected`: reconciliar solo puede reaplicar `rejected`. Se avisa, no se traga.
    try {
        await AccountApproval.updateOne({ userId }, { $set: { appliedAt: new Date(now) } });
    } catch (error) {
        console.error('[signup-gate] cuenta revocada pero no se pudo marcar aplicada su aprobacion:', error instanceof Error ? error.message : error);
        return 'revoked_record_not_finalized';
    }
    return 'revoked';
}
