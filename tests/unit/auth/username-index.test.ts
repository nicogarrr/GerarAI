import { beforeEach, describe, expect, it, vi } from 'vitest';

const { createIndex, connectToDatabase } = vi.hoisted(() => ({
    createIndex: vi.fn(async () => 'user_username_unique'),
    connectToDatabase: vi.fn(),
}));

vi.mock('@/lib/env', () => ({ env: { BETTER_AUTH_SECRET: 'test-secret-test-secret-test-secret' } }));
vi.mock('@/database/mongoose', () => ({ connectToDatabase }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({ notifyPendingAccount: vi.fn(async () => false) }));
vi.mock('@/database/models/account-approval.model', () => ({ AccountApproval: { create: vi.fn() } }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));

async function freshAuth() {
    vi.resetModules();
    return import('@/lib/better-auth/auth');
}

beforeEach(() => {
    vi.clearAllMocks();
    createIndex.mockResolvedValue('user_username_unique');
    connectToDatabase.mockResolvedValue({
        connection: { db: { collection: () => ({ createIndex }) } },
    });
    vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('índice único sparse de user.username', () => {
    it('getAuth crea el índice unique+sparse una vez por proceso', async () => {
        const { getAuth } = await freshAuth();
        await getAuth();
        // El adaptador crea otros índices; el de username, exactamente uno.
        const llamadasUsername = (createIndex.mock.calls as unknown as Array<[Record<string, number>, Record<string, unknown>]>)
            .filter(([, options]) => options?.name === 'user_username_unique');
        expect(llamadasUsername).toHaveLength(1);
        expect(llamadasUsername[0]).toEqual([
            { username: 1 },
            { unique: true, sparse: true, name: 'user_username_unique' },
        ]);
    });

    it('si el índice falla, se logea y el arranque no se rompe', async () => {
        createIndex.mockRejectedValue(new Error('already exists with different options'));
        const { getAuth } = await freshAuth();
        await expect(getAuth()).resolves.toBeTruthy();
        expect(console.error).toHaveBeenCalled();
    });
});
