// @vitest-environment node
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { memoryAdapter } from 'better-auth/adapters/memory';

const mocks = vi.hoisted(() => ({
    connect: vi.fn(),
    notifyPending: vi.fn(async () => false),
    notifyApproved: vi.fn(async () => true),
    approvalCreate: vi.fn(async () => ({ _id: 'approval-lote17' })),
    approvalUpdate: vi.fn(async () => ({})),
    residue: vi.fn(async () => undefined),
}));
vi.mock('@/database/mongoose', () => ({ connectToDatabase: mocks.connect }));
vi.mock('better-auth/next-js', () => ({ nextCookies: () => ({ id: 'test-next-cookies' }) }));
vi.mock('@/lib/auth/approval-notify', () => ({
    notifyPendingAccount: mocks.notifyPending,
    notifyAccountApproved: mocks.notifyApproved,
}));
vi.mock('@/database/models/account-approval.model', () => ({
    AccountApproval: { create: mocks.approvalCreate, updateOne: mocks.approvalUpdate },
}));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => false }));
vi.mock('@/lib/better-auth/account-residue', () => ({ deleteAuthAccountResidue: mocks.residue }));

import { createAuthInstance } from '@/lib/better-auth/auth';
import { createDeleteReauthToken, DELETE_REAUTH_HEADER } from '@/lib/auth/delete-reauth';
import { resetSignInEmailAttempts } from '@/lib/auth/sign-in-attempt-limit';
import { env } from '@/lib/env';

const input = { name: 'Lote 17', email: 'lote17@example.test', password: 'lote17-fixture-pass', acceptTerms: true };
let records: Record<string, Array<Record<string, unknown>>>;
let auth: ReturnType<typeof createAuthInstance>;

async function post(path: string, body: unknown, headers: Record<string, string> = {}) {
    return auth.handler(new Request(`http://localhost:3000/api/auth${path}`, {
        method: 'POST',
        headers: { 'content-type': 'application/json', origin: 'http://localhost:3000', ...headers },
        body: JSON.stringify(body),
    }));
}

/** db fingida para el hook de sign-in: findOne devuelve lo que diga `doc`. */
function mockDbWithUser(doc: unknown) {
    mocks.connect.mockResolvedValue({
        connection: { db: { collection: () => ({ findOne: async () => doc }) } },
    });
}

beforeEach(() => {
    resetSignInEmailAttempts();
    records = { user: [], session: [], account: [], verification: [], rateLimit: [], twoFactor: [] };
    auth = createAuthInstance(memoryAdapter(records));
    mocks.connect.mockReset();
    mocks.notifyPending.mockClear().mockResolvedValue(false);
    mocks.approvalCreate.mockClear().mockResolvedValue({ _id: 'approval-lote17' });
    mocks.approvalUpdate.mockClear();
    mocks.residue.mockClear().mockResolvedValue(undefined);
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.spyOn(console, 'error').mockImplementation(() => {});
});

describe('lote 17: estado de cuenta en /sign-in/email (hook before)', () => {
    it('cuenta pending: 403 ACCOUNT_PENDING, nunca credenciales invalidas', async () => {
        mockDbWithUser({ accountStatus: 'pending' });
        const res = await post('/sign-in/email', { email: input.email, password: input.password });
        expect(res.status).toBe(403);
        expect((await res.json()).code).toBe('ACCOUNT_PENDING');
    });

    it('cuenta rejected: 403 ACCOUNT_REJECTED', async () => {
        mockDbWithUser({ accountStatus: 'rejected' });
        const res = await post('/sign-in/email', { email: input.email, password: input.password });
        expect(res.status).toBe(403);
        expect((await res.json()).code).toBe('ACCOUNT_REJECTED');
    });

    it('findOne sin documento: el sign-in sigue su curso normal (401 de credenciales)', async () => {
        mockDbWithUser(null);
        const res = await post('/sign-in/email', { email: input.email, password: input.password });
        expect(res.status).toBe(401);
    });
});

describe('lote 17: alta (databaseHooks.user.create)', () => {
    it('username elegido en el alta arranca el cooldown (usernameChangedAt)', async () => {
        const res = await post('/sign-up/email', { ...input, username: 'lote17user' });
        expect(res.status).toBe(200);
        expect(records.user[0].username).toBe('lote17user');
        expect(records.user[0].usernameChangedAt).toBeTruthy();
    });

    it('aviso a Nico enviado: marca notifiedAt via updateOne', async () => {
        mocks.notifyPending.mockResolvedValue(true);
        await post('/sign-up/email', input);
        await vi.waitFor(() => expect(mocks.approvalUpdate).toHaveBeenCalled());
        expect(mocks.approvalUpdate).toHaveBeenCalledWith(
            { _id: 'approval-lote17' },
            { $set: { notifiedAt: expect.any(Date) } },
        );
    });

    it('aviso NO enviado: warn con el respaldo /api/admin/approvals y el alta sigue', async () => {
        const res = await post('/sign-up/email', input);
        expect(res.status).toBe(200);
        await vi.waitFor(() => expect(console.warn).toHaveBeenCalledWith(
            expect.stringContaining('/api/admin/approvals'),
        ));
        expect(mocks.approvalUpdate).not.toHaveBeenCalled();
    });

    it('fallo del registro de aprobacion: console.error y la cuenta nace igual (fail-closed)', async () => {
        mocks.approvalCreate.mockRejectedValue(new Error('mongo caido'));
        const res = await post('/sign-up/email', input);
        expect(res.status).toBe(200);
        await vi.waitFor(() => expect(console.error).toHaveBeenCalledWith(
            expect.stringContaining('alta con aprobación'),
            expect.anything(),
        ));
        expect(records.user).toHaveLength(1);
    });
});

describe('lote 17: delete-user con reautenticacion firmada', () => {
    async function altaAprobadaConSesion() {
        await post('/sign-up/email', input);
        records.user[0].accountStatus = 'approved';
        const login = await post('/sign-in/email', { email: input.email, password: input.password });
        expect(login.status).toBe(200);
        const cookie = (login.headers.get('set-cookie') ?? '').split(';')[0];
        return { cookie, userId: records.user[0].id as string };
    }

    it('sin token de reautenticacion: 401 y la cuenta NO se borra', async () => {
        const { cookie } = await altaAprobadaConSesion();
        const res = await post('/delete-user', {}, { cookie });
        expect(res.status).toBe(401);
        expect(records.user).toHaveLength(1);
    });

    it('token valido: borra y limpia el residuo (sessions, TOTP, verificaciones)', async () => {
        const { cookie, userId } = await altaAprobadaConSesion();
        mocks.connect.mockResolvedValue({ connection: { db: { collection: () => ({}) } } });
        const token = createDeleteReauthToken(userId, env.BETTER_AUTH_SECRET);
        const res = await post('/delete-user', {}, { cookie, [DELETE_REAUTH_HEADER]: token });
        expect(res.status).toBe(200);
        await vi.waitFor(() => expect(mocks.residue).toHaveBeenCalled());
        expect(records.user).toHaveLength(0);
    });

    it('sin Mongo para la limpieza: console.error y el borrado no se revierte', async () => {
        const { cookie, userId } = await altaAprobadaConSesion();
        mocks.connect.mockResolvedValue(null);
        const token = createDeleteReauthToken(userId, env.BETTER_AUTH_SECRET);
        const res = await post('/delete-user', {}, { cookie, [DELETE_REAUTH_HEADER]: token });
        expect(res.status).toBe(200);
        await vi.waitFor(() => expect(console.error).toHaveBeenCalledWith(
            'Better Auth residue cleanup failed:',
            expect.anything(),
        ));
    });

    it('fallo de la limpieza de residuo: console.error y el borrado no se revierte', async () => {
        const { cookie, userId } = await altaAprobadaConSesion();
        mocks.connect.mockResolvedValue({ connection: { db: { collection: () => ({}) } } });
        mocks.residue.mockRejectedValue(new Error('mongo caido'));
        const token = createDeleteReauthToken(userId, env.BETTER_AUTH_SECRET);
        const res = await post('/delete-user', {}, { cookie, [DELETE_REAUTH_HEADER]: token });
        expect(res.status).toBe(200);
        await vi.waitFor(() => expect(console.error).toHaveBeenCalledWith(
            'Better Auth residue cleanup failed:',
            expect.anything(),
        ));
    });
});
