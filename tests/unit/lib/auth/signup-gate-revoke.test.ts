import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({
    connect: vi.fn(),
    attemptFind: vi.fn(), attemptExists: vi.fn(), approvalUpdate: vi.fn(),
    userFindOne: vi.fn(), userUpdate: vi.fn(), sessionDelete: vi.fn(),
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
            ? { findOne: m.userFindOne, updateOne: m.userUpdate }
            : { deleteMany: m.sessionDelete }) } },
    });
    m.approvalUpdate.mockResolvedValue({});
});

describe('listAutoApproved', () => {
    it('lista solo aprobadas de las ultimas 24 h con cuenta creada, con datos del usuario', async () => {
        m.attemptFind.mockResolvedValue([{ userId: ID, createdAt: new Date(NOW - 1000) }, { userId: 'no-es-id', createdAt: new Date(NOW) }]);
        m.userFindOne.mockResolvedValue({ email: 'a@example.com', name: 'Ana', accountStatus: 'approved' });
        const rows = await listAutoApproved(NOW);
        expect(rows).toEqual([{ userId: ID, email: 'a@example.com', name: 'Ana', approvedAt: new Date(NOW - 1000).toISOString(), accountStatus: 'approved' }]);
        expect(m.findArgs).toHaveBeenCalledWith({
            outcome: 'approved', userId: { $ne: null }, createdAt: { $gte: new Date(NOW - REVOCABLE_WINDOW_MS) },
        });
        expect(REVOCABLE_WINDOW_MS).toBe(24 * 3600 * 1000);
    });
    it('usuario borrado se omite y un fallo de Mongo se propaga', async () => {
        m.attemptFind.mockResolvedValue([{ userId: ID, createdAt: new Date(NOW) }]);
        m.userFindOne.mockResolvedValue(null);
        expect(await listAutoApproved(NOW)).toEqual([]);
        m.attemptFind.mockRejectedValue(new Error('mongo'));
        await expect(listAutoApproved(NOW)).rejects.toThrow('mongo');
    });
});

describe('revokeAutoApproved', () => {
    it('ids invalidos o no string no tocan Mongo', async () => {
        for (const bad of [undefined, null, 5, {}, 'abc', 'b'.repeat(12), 'z'.repeat(24), `${ID}0`]) {
            expect(await revokeAutoApproved(bad, NOW)).toBe('invalid_id');
        }
        expect(m.attemptExists).not.toHaveBeenCalled();
        expect(m.userUpdate).not.toHaveBeenCalled();
    });
    it('una cuenta que la puerta no aprobo en 24 h no se puede revocar (p. ej. la de Nico)', async () => {
        m.attemptExists.mockResolvedValue(null);
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_auto_approved');
        expect(m.existsArgs).toHaveBeenCalledWith({ userId: ID, outcome: 'approved', createdAt: { $gte: new Date(NOW - REVOCABLE_WINDOW_MS) } });
        expect(m.userUpdate).not.toHaveBeenCalled();
        expect(m.sessionDelete).not.toHaveBeenCalled();
    });
    it('revoca: rejected solo si sigue approved, cierra sesiones y deja el registro como rechazado', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 1 });
        expect(await revokeAutoApproved(ID, NOW)).toBe('revoked');
        const [filter, update] = m.userUpdate.mock.calls[0];
        expect(String(filter._id)).toBe(ID);
        expect(filter.accountStatus).toEqual({ $in: ['approved', null] });
        expect(update).toEqual({ $set: { accountStatus: 'rejected' } });
        expect(String(m.sessionDelete.mock.calls[0][0].userId)).toBe(ID);
        expect(m.approvalUpdate).toHaveBeenCalledWith({ userId: ID }, { $set: { decision: 'rejected', decidedAt: new Date(NOW), appliedAt: new Date(NOW) } });
    });
    it('cuenta ya no activa -> not_active sin cerrar sesiones; inexistente -> not_found', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 0 });
        m.userFindOne.mockResolvedValueOnce({ _id: 1 });
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_active');
        m.userFindOne.mockResolvedValueOnce(null);
        expect(await revokeAutoApproved(ID, NOW)).toBe('not_found');
        expect(m.sessionDelete).not.toHaveBeenCalled();
    });
    it('fallo al actualizar el registro de aprobacion no deshace la revocacion', async () => {
        m.attemptExists.mockResolvedValue({ _id: 'x' });
        m.userUpdate.mockResolvedValue({ matchedCount: 1 });
        m.approvalUpdate.mockRejectedValue(new Error('mongo'));
        expect(await revokeAutoApproved(ID, NOW)).toBe('revoked');
    });
    it('Mongo caido se propaga (el endpoint responde 503)', async () => {
        m.attemptExists.mockRejectedValue(new Error('mongo'));
        await expect(revokeAutoApproved(ID, NOW)).rejects.toThrow('mongo');
    });
});
