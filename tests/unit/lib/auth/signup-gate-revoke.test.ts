import { ObjectId } from 'mongodb';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    connect: vi.fn(),
    attemptFind: vi.fn(), attemptExists: vi.fn(), approvalUpdate: vi.fn(),
    userFindOne: vi.fn(), userFind: vi.fn(), userFindMany: vi.fn(), userUpdate: vi.fn(), sessionDelete: vi.fn(),
    findArgs: vi.fn(), existsArgs: vi.fn(),
}));
vi.mock('@/database/mongoose', () => ({ connectToDatabase: m.connect }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { updateOne: m.approvalUpdate } }));
vi.mock('@/database/models/signup-gate.model', () => ({
    SignupGateSetting: {}, SignupCounter: {}, SignupFormToken: {},
    SignupAttempt: {
        find: (q: unknown) => { m.findArgs(q); return { sort: () => ({ limit: () => ({ lean: m.attemptFind }) }) }; },
        exists: (q: unknown) => { m.existsArgs(q); return m.attemptExists(); },
    },
}));

import { listAutoApproved, revokeAutoApproved, REVOCABLE_WINDOW_MS } from '@/lib/auth/signup-gate-store';

const ID = 'a'.repeat(24);
const NOW = 1_800_000_000_000;

beforeEach(() => {
    vi.clearAllMocks();
    m.connect.mockResolvedValue({
        connection: { db: { collection: (n: string) => (n === 'user'
            ? { findOne: m.userFindOne, find: (...a: unknown[]) => { m.userFind(...a); return { toArray: m.userFindMany }; }, updateOne: m.userUpdate }
            : { deleteMany: m.sessionDelete }) } },
    });
    m.approvalUpdate.mockResolvedValue({});
    m.userFindOne.mockResolvedValue({ _id: 1, accountStatus: 'approved' });
});

describe('listAutoApproved', () => {
    it('lista solo aprobadas de las ultimas 24 h con cuenta creada, con UNA consulta de usuarios ($in)', async () => {
        const other = 'b'.repeat(24);
        m.attemptFind.mockResolvedValue([
            { userId: ID, createdAt: new Date(NOW - 1000) },
            { userId: other, createdAt: new Date(NOW - 2000) },
            { userId: 'no-es-id', createdAt: new Date(NOW) },
        ]);
        m.userFindMany.mockResolvedValue([
            { _id: new ObjectId(ID), email: 'a@example.com', name: 'Ana', accountStatus: 'approved' },
            { _id: new ObjectId(other), email: 'b@example.com', name: 'Beto' },
        ]);
        const rows = await listAutoApproved(NOW);
        expect(rows).toEqual([
            { userId: ID, email: 'a@example.com', name: 'Ana', approvedAt: new Date(NOW - 1000).toISOString(), accountStatus: 'approved' },
            { userId: other, email: 'b@example.com', name: 'Beto', approvedAt: new Date(NOW - 2000).toISOString(), accountStatus: 'approved' },
        ]);
        expect(m.userFind).toHaveBeenCalledTimes(1);
        expect(m.userFindOne).not.toHaveBeenCalled();
        const [filter] = m.userFind.mock.calls[0];
        expect(filter._id.$in.every((v: unknown) => v instanceof ObjectId)).toBe(true);
        expect(filter._id.$in.map(String)).toEqual([ID, other]);
        expect(m.findArgs).toHaveBeenCalledWith({
            outcome: 'approved', userId: { $ne: null }, createdAt: { $gte: new Date(NOW - REVOCABLE_WINDOW_MS) },
        });
        expect(REVOCABLE_WINDOW_MS).toBe(24 * 3600 * 1000);
    });
    it('usuario borrado se omite; sin ids validos no consulta; fallo de Mongo se propaga', async () => {
        m.attemptFind.mockResolvedValue([{ userId: ID, createdAt: new Date(NOW) }]);
        m.userFindMany.mockResolvedValue([]);
        expect(await listAutoApproved(NOW)).toEqual([]);
        m.userFind.mockClear();
        m.attemptFind.mockResolvedValue([{ userId: 'x', createdAt: new Date(NOW) }]);
        expect(await listAutoApproved(NOW)).toEqual([]);
        expect(m.userFind).not.toHaveBeenCalled();
        m.attemptFind.mockRejectedValue(new Error('mongo'));
        await expect(listAutoApproved(NOW)).rejects.toThrow('mongo');
    });
});

describe('revokeAutoApproved', () => {
    it('ids invalidos o que no son string no tocan Mongo (incluye un ObjectId ya construido y un array)', async () => {
        const bad = [undefined, null, 5, {}, [ID], new ObjectId(ID), { toString: () => ID }, 'abc', 'b'.repeat(12), 'z'.repeat(24), `${ID}0`];
        for (const value of bad) expect(await revokeAutoApproved(value, NOW)).toBe('invalid_id');
        expect(m.attemptExists).not.toHaveBeenCalled();
        expect(m.userUpdate).not.toHaveBeenCalled();
    });
    it('una cuenta que la puerta no aprobo en 24 h no se puede revocar (p. ej. la de Nico)', async () => {
        m.attemptExists.mockResolvedValue(null);
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_auto_approved');
        expect(m.existsArgs).toHaveBeenCalledWith({ userId: ID, outcome: 'approved', createdAt: { $gte: new Date(NOW - REVOCABLE_WINDOW_MS) } });
        expect(m.userUpdate).not.toHaveBeenCalled();
        expect(m.sessionDelete).not.toHaveBeenCalled();
        expect(m.approvalUpdate).not.toHaveBeenCalled();
    });
    it('revoca con ObjectId (no string) en el usuario y en las sesiones, decision registrada antes que el usuario', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 1 });
        expect(await revokeAutoApproved(ID, NOW)).toBe('revoked');
        const [filter, update] = m.userUpdate.mock.calls[0];
        expect(filter._id).toBeInstanceOf(ObjectId);
        expect(String(filter._id)).toBe(ID);
        expect(filter.accountStatus).toEqual({ $in: ['approved', null] });
        expect(update).toEqual({ $set: { accountStatus: 'rejected' } });
        const sessionFilter = m.sessionDelete.mock.calls[0][0];
        expect(sessionFilter.userId).toBeInstanceOf(ObjectId);
        expect(String(sessionFilter.userId)).toBe(ID);
        expect(m.approvalUpdate.mock.calls[0]).toEqual([{ userId: ID }, { $set: { decision: 'rejected', decidedAt: new Date(NOW), appliedAt: null } }]);
        expect(m.approvalUpdate.mock.calls[1]).toEqual([{ userId: ID }, { $set: { appliedAt: new Date(NOW) } }]);
        expect(m.approvalUpdate.mock.invocationCallOrder[0]).toBeLessThan(m.userUpdate.mock.invocationCallOrder[0]);
    });
    it('cuenta ya no activa o inexistente: sin escribir nada (solo rejected cierra sesiones)', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'pending' });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        expect(m.sessionDelete).not.toHaveBeenCalled();
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'suspended' });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        expect(m.sessionDelete).not.toHaveBeenCalled();
        m.userFindOne.mockResolvedValueOnce(null);
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_found');
        expect(m.approvalUpdate).not.toHaveBeenCalled();
        expect(m.userUpdate).not.toHaveBeenCalled();
        expect(m.sessionDelete).not.toHaveBeenCalled();
    });
    it('ya rejected: el reintento cierra las sesiones (ObjectId) y no toca usuario ni registro', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'rejected' });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        expect(m.sessionDelete).toHaveBeenCalledTimes(1);
        const f = m.sessionDelete.mock.calls[0][0];
        expect(f.userId).toBeInstanceOf(ObjectId);
        expect(String(f.userId)).toBe(ID);
        expect(m.userUpdate).not.toHaveBeenCalled();
        expect(m.approvalUpdate).not.toHaveBeenCalled();
    });
    it('carrera matchedCount 0: si quedo rejected cierra sesiones; si sigue pending o desaparecio, no', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 0 });
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'approved' }).mockResolvedValueOnce({ _id: 1, accountStatus: 'rejected' });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        expect(m.sessionDelete).toHaveBeenCalledTimes(1);
        expect(String(m.sessionDelete.mock.calls[0][0].userId)).toBe(ID);
        m.sessionDelete.mockClear();
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'approved' }).mockResolvedValueOnce({ _id: 1, accountStatus: 'pending' });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        m.userFindOne.mockResolvedValueOnce({ _id: 1, accountStatus: 'approved' }).mockResolvedValueOnce(null);
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_found');
        expect(m.sessionDelete).not.toHaveBeenCalled();
    });
    it('si no se puede registrar la decision NO se toca al usuario y el error se propaga', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.approvalUpdate.mockRejectedValueOnce(new Error('mongo'));
        await expect(revokeAutoApproved(ID, NOW)).rejects.toThrow('mongo');
        expect(m.userUpdate).not.toHaveBeenCalled();
        expect(m.sessionDelete).not.toHaveBeenCalled();
    });
    it('si falla marcar aplicada, la cuenta queda revocada y se avisa (no se traga)', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 1 });
        m.approvalUpdate.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('mongo'));
        const error = vi.spyOn(console, 'error').mockImplementation(() => undefined);
        expect(await revokeAutoApproved(ID, NOW)).toBe('revoked_record_not_finalized');
        expect(error).toHaveBeenCalled();
        expect(m.sessionDelete).toHaveBeenCalled();
        error.mockRestore();
    });
    it('Mongo caido se propaga (el endpoint responde 503)', async () => {
        m.attemptExists.mockRejectedValue(new Error('mongo'));
        await expect(revokeAutoApproved(ID, NOW)).rejects.toThrow('mongo');
    });
});
