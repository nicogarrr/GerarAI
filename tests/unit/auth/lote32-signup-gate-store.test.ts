/**
 * Lote 32 de cobertura frontend: auth/signup-gate-store (la puerta de altas:
 * interruptor, contadores atomicos, tokens de formulario, revocacion).
 * Mongo mockeado; se pinean las REGLAS, no el driver.
 */
import { createHash } from 'node:crypto';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    connectToDatabase: vi.fn(async () => undefined as unknown),
    SignupGateSetting: { findOne: vi.fn(), updateOne: vi.fn(async () => ({})) },
    SignupCounter: { findOneAndUpdate: vi.fn(), updateOne: vi.fn(async () => ({})) },
    SignupFormToken: { create: vi.fn(async (_doc: { tokenHash: string; token?: string; expireAt: Date }) => ({})) },
    SignupAttempt: { create: vi.fn(), exists: vi.fn(), updateOne: vi.fn(async () => ({})), find: vi.fn() },
    AccountApproval: { updateOne: vi.fn(async (_filter: unknown, _update: { $set: Record<string, unknown> }) => ({})) },
}));
vi.mock('@/database/mongoose', () => ({ connectToDatabase: mocks.connectToDatabase }));
vi.mock('@/database/models/signup-gate.model', () => ({
    SignupAttempt: mocks.SignupAttempt, SignupCounter: mocks.SignupCounter,
    SignupFormToken: mocks.SignupFormToken, SignupGateSetting: mocks.SignupGateSetting,
}));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: mocks.AccountApproval }));

import {
    attachUser, consumeFormToken, incrementCounter, listAutoApproved,
    mailboxAlreadyUsed, readSwitchMode, recordAttempt, releaseCounter,
    resetSwitchCache, revokeAutoApproved, writeSwitchMode,
} from '@/lib/auth/signup-gate-store';

const lean = (v: unknown) => ({ lean: async () => v });
const dupKey = () => Object.assign(new Error('dup'), { code: 11000 });

beforeEach(() => {
    vi.clearAllMocks();
    resetSwitchCache();
    mocks.connectToDatabase.mockResolvedValue(undefined);
});

describe('interruptor: cache de 30 s, fail-closed, sin documento = auto', () => {
    it('lee pending/auto y cachea 30 s; maxAgeMs=0 fuerza releer', async () => {
        mocks.SignupGateSetting.findOne.mockReturnValueOnce(lean({ mode: 'pending' }));
        expect(await readSwitchMode(30_000, 1000)).toBe('pending');
        expect(await readSwitchMode(30_000, 20_000)).toBe('pending');
        expect(mocks.SignupGateSetting.findOne).toHaveBeenCalledTimes(1); // cache
        mocks.SignupGateSetting.findOne.mockReturnValueOnce(lean({ mode: 'auto' }));
        expect(await readSwitchMode(0, 21_000)).toBe('auto'); // forzado
    });
    it('sin documento = auto; error de lectura = null (la puerta lo trata como pending)', async () => {
        mocks.SignupGateSetting.findOne.mockReturnValueOnce(lean(null));
        expect(await readSwitchMode(0)).toBe('auto');
        resetSwitchCache();
        mocks.SignupGateSetting.findOne.mockRejectedValueOnce(new Error('mongo caido'));
        expect(await readSwitchMode(0)).toBeNull();
    });
    it('writeSwitchMode hace upsert y refresca la cache', async () => {
        await writeSwitchMode('pending');
        expect(mocks.SignupGateSetting.updateOne).toHaveBeenCalledWith(
            { key: 'auto-approve' },
            { $set: { mode: 'pending', updatedAt: expect.any(Date) } },
            { upsert: true });
        mocks.SignupGateSetting.findOne.mockClear();
        expect(await readSwitchMode(30_000, Date.now())).toBe('pending');
        expect(mocks.SignupGateSetting.findOne).not.toHaveBeenCalled();
    });
});

describe('contador atomico: 1..N sin repetir, carrera de upsert reintentada una vez', () => {
    it('devuelve el valor ya incrementado; clave duplicada reintenta; otro error propaga', async () => {
        mocks.SignupCounter.findOneAndUpdate.mockReturnValueOnce(lean({ n: 3 }));
        expect(await incrementCounter('ip:x', 60_000, 1000)).toBe(3);
        expect(mocks.SignupCounter.findOneAndUpdate).toHaveBeenCalledWith(
            { key: 'ip:x' },
            { $inc: { n: 1 }, $setOnInsert: { expireAt: new Date(61_000) } },
            { upsert: true, new: true });
        // Carrera 11000 -> un reintento.
        mocks.SignupCounter.findOneAndUpdate
            .mockReturnValueOnce({ lean: async () => { throw dupKey(); } })
            .mockReturnValueOnce(lean({ n: 1 }));
        expect(await incrementCounter('ip:y', 60_000)).toBe(1);
        mocks.SignupCounter.findOneAndUpdate.mockReturnValueOnce({ lean: async () => { throw new Error('real'); } });
        await expect(incrementCounter('ip:z', 60_000)).rejects.toThrow('real');
        // Documento sin n -> Infinity (no bloquea por un dato raro).
        mocks.SignupCounter.findOneAndUpdate.mockReturnValueOnce(lean(null));
        expect(await incrementCounter('ip:w', 60_000)).toBe(Number.POSITIVE_INFINITY);
    });
    it('releaseCounter solo baja contadores positivos', async () => {
        await releaseCounter('ip:x');
        expect(mocks.SignupCounter.updateOne).toHaveBeenCalledWith(
            { key: 'ip:x', n: { $gt: 0 } }, { $inc: { n: -1 } });
    });
});

describe('token de formulario: una sola vez por hash; la auditoria nunca rompe el alta', () => {
    it('crea el hash sha256 del token (no el token crudo); duplicado -> false; otro error propaga', async () => {
        expect(await consumeFormToken('tok-1', 5000, 1000)).toBe(true);
        const arg = mocks.SignupFormToken.create.mock.calls[0]![0];
        expect(arg.tokenHash).toBe(createHash('sha256').update('tok-1').digest('hex'));
        expect(arg.tokenHash).not.toContain('tok-1');
        expect(arg.expireAt).toEqual(new Date(6000));
        mocks.SignupFormToken.create.mockRejectedValueOnce(dupKey());
        expect(await consumeFormToken('tok-1', 5000)).toBe(false);
        mocks.SignupFormToken.create.mockRejectedValueOnce(new Error('real'));
        await expect(consumeFormToken('tok-2', 5000)).rejects.toThrow('real');
    });
    it('recordAttempt recorta reason a 40 chars y un fallo devuelve null', async () => {
        mocks.SignupAttempt.create.mockResolvedValueOnce({ _id: 'abc' });
        const id = await recordAttempt({
            ipHash: 'h', email: 'Ana+tag@gmail.com', outcome: 'pending', reason: 'r'.repeat(60) });
        expect(id).toBe('abc');
        const arg = mocks.SignupAttempt.create.mock.calls[0][0];
        expect(arg.reason).toHaveLength(40);
        expect(arg.mailboxKey).toBe('ana@gmail.com'); // +tag y puntos de gmail normalizados
        mocks.SignupAttempt.create.mockRejectedValueOnce(new Error('caido'));
        expect(await recordAttempt({ ipHash: 'h', email: 'a@b.c', outcome: 'rejected', reason: 'x' })).toBeNull();
    });
    it('attachUser con id null no toca nada; un fallo se traga (auditoria no rompe el alta)', async () => {
        await attachUser(null, 'u1');
        expect(mocks.connectToDatabase).not.toHaveBeenCalled();
        mocks.SignupAttempt.updateOne.mockRejectedValueOnce(new Error('caido'));
        await expect(attachUser('att1', 'u1')).resolves.toBeUndefined();
        expect(mocks.SignupAttempt.updateOne).toHaveBeenCalledWith({ _id: 'att1' }, { $set: { userId: 'u1' } });
    });
});

describe('buzon ya usado: solo cuentas creadas en los ultimos 30 dias bloquean', () => {
    it('email invalido -> false sin tocar Mongo; la consulta exige userId y outcome final', async () => {
        expect(await mailboxAlreadyUsed('no-es-email')).toBe(false);
        expect(mocks.connectToDatabase).not.toHaveBeenCalled();
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        expect(await mailboxAlreadyUsed('User.Name+promo@googlemail.com', 1_000_000_000_000)).toBe(true);
        expect(mocks.SignupAttempt.exists).toHaveBeenCalledWith({
            mailboxKey: 'username@gmail.com',
            userId: { $ne: null },
            outcome: { $in: ['approved', 'pending'] },
            createdAt: { $gte: new Date(1_000_000_000_000 - 30 * 24 * 60 * 60 * 1000) },
        });
        mocks.SignupAttempt.exists.mockResolvedValueOnce(null);
        expect(await mailboxAlreadyUsed('a@b.co')).toBe(false);
    });
});

describe('listAutoApproved / revokeAutoApproved: revocacion idempotente con decision registrada primero', () => {
    function dbMock() {
        const sessionDeleteMany = vi.fn(async () => ({}));
        const users = {
            find: vi.fn(), findOne: vi.fn(), updateOne: vi.fn(async () => ({ matchedCount: 1 })),
        };
        const db = { collection: (n: string) => (n === 'session' ? { deleteMany: sessionDeleteMany } : users) };
        mocks.connectToDatabase.mockResolvedValue({ connection: { db } });
        return { users, sessionDeleteMany };
    }
    it('lista: solo ObjectId validos, una sola consulta $in, filas con defaults honestos', async () => {
        const { users } = dbMock();
        const chain = { sort: vi.fn().mockReturnThis(), limit: vi.fn().mockReturnThis(),
            lean: vi.fn(async () => [
                { userId: 'no-es-objectid', createdAt: new Date(0) },
                { userId: '64b64c2f2f2f2f2f2f2f2f2f', createdAt: new Date(1000) },
            ]) };
        mocks.SignupAttempt.find.mockReturnValue(chain);
        users.find.mockReturnValue({ toArray: async () => [
            { _id: { toString: () => '64b64c2f2f2f2f2f2f2f2f2f' }, email: 'a@b.c', name: undefined, accountStatus: undefined },
        ] });
        const rows = await listAutoApproved(1_000_000_000_000);
        expect(mocks.SignupAttempt.find).toHaveBeenCalledWith({
            outcome: 'approved', userId: { $ne: null },
            createdAt: { $gte: new Date(1_000_000_000_000 - 24 * 60 * 60 * 1000) } });
        expect(chain.limit).toHaveBeenCalledWith(200);
        expect(users.find).toHaveBeenCalledTimes(1);
        expect(rows).toEqual([{ userId: '64b64c2f2f2f2f2f2f2f2f2f', email: 'a@b.c', name: '',
            approvedAt: new Date(1000).toISOString(), accountStatus: 'approved' }]);
    });
    it('lista: sin ids validos no consulta users; usuario ausente se salta; sin db lanza', async () => {
        const chain = { sort: vi.fn().mockReturnThis(), limit: vi.fn().mockReturnThis(),
            lean: vi.fn(async () => [{ userId: 'no-valido', createdAt: new Date(0) }]) };
        mocks.SignupAttempt.find.mockReturnValue(chain);
        expect(await listAutoApproved()).toEqual([]);
        expect(mocks.connectToDatabase).toHaveBeenCalledTimes(1); // solo la del find
        // ObjectId valido pero usuario no encontrado -> se salta la fila.
        const { users } = dbMock();
        const chain2 = { sort: vi.fn().mockReturnThis(), limit: vi.fn().mockReturnThis(),
            lean: vi.fn(async () => [{ userId: '64b64c2f2f2f2f2f2f2f2f2f', createdAt: new Date(0) }]) };
        mocks.SignupAttempt.find.mockReturnValue(chain2);
        users.find.mockReturnValue({ toArray: async () => [] });
        expect(await listAutoApproved()).toEqual([]);
        // Sin db (mongo caido a medias) -> lanza, no inventa filas.
        mocks.connectToDatabase.mockResolvedValue({ connection: {} });
        await expect(listAutoApproved()).rejects.toThrow('mongo_unavailable');
    });
    it('revocar: id invalido, no autoaprobada, no encontrada', async () => {
        expect(await revokeAutoApproved('corto')).toBe('invalid_id');
        expect(await revokeAutoApproved(42)).toBe('invalid_id');
        expect(mocks.connectToDatabase).not.toHaveBeenCalled();
        mocks.SignupAttempt.exists.mockResolvedValueOnce(null);
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f')).toBe('not_auto_approved');
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        const { users } = dbMock();
        users.findOne.mockResolvedValueOnce(null);
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f')).toBe('not_found');
    });
    it('ya rechazada -> not_active PERO cierra sesiones (reintento idempotente)', async () => {
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        const { users, sessionDeleteMany } = dbMock();
        users.findOne.mockResolvedValueOnce({ accountStatus: 'rejected' });
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f')).toBe('not_active');
        expect(sessionDeleteMany).toHaveBeenCalledTimes(1);
        expect(users.updateOne).not.toHaveBeenCalled();
    });
    it('camino feliz: decision PRIMERO, luego usuario rechazado, sesiones cerradas, aplicada marcada', async () => {
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        const { users, sessionDeleteMany } = dbMock();
        users.findOne.mockResolvedValueOnce({ accountStatus: 'approved' });
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f', 5000)).toBe('revoked');
        const approvalSets = mocks.AccountApproval.updateOne.mock.calls;
        expect(approvalSets[0]![1].$set).toMatchObject({ decision: 'rejected', appliedAt: null });
        expect(approvalSets[1][1].$set).toEqual({ appliedAt: new Date(5000) });
        expect(users.updateOne).toHaveBeenCalledTimes(1);
        expect(sessionDeleteMany).toHaveBeenCalledTimes(1);
    });
    it('carrera en el update del usuario -> not_active con sesiones cerradas si quedo rechazada', async () => {
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        const { users, sessionDeleteMany } = dbMock();
        users.findOne
            .mockResolvedValueOnce({ accountStatus: 'approved' })
            .mockResolvedValueOnce({ accountStatus: 'rejected' });
        users.updateOne.mockResolvedValueOnce({ matchedCount: 0 });
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f')).toBe('not_active');
        expect(sessionDeleteMany).toHaveBeenCalledTimes(1);
    });
    it('si no se puede marcar aplicada la cuenta YA esta revocada: se avisa, no se traga', async () => {
        mocks.SignupAttempt.exists.mockResolvedValueOnce({ _id: 1 });
        const { users } = dbMock();
        users.findOne.mockResolvedValueOnce({ accountStatus: 'approved' });
        const errSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
        mocks.AccountApproval.updateOne
            .mockResolvedValueOnce({})
            .mockRejectedValueOnce(new Error('caido al marcar'));
        expect(await revokeAutoApproved('64b64c2f2f2f2f2f2f2f2f2f')).toBe('revoked_record_not_finalized');
        expect(errSpy).toHaveBeenCalled();
        errSpy.mockRestore();
    });
});
