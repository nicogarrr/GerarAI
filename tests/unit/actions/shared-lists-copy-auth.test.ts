import { expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ requireAuthenticatedUser: vi.fn(), researchRequest: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireAuthenticatedUser }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));
vi.mock('@/lib/research/backend-error-locale', () => ({ backendMessageForRequest: vi.fn() }));
import { copySharedList } from '@/lib/actions/shared-lists.actions';
import { AuthenticationError } from '@/lib/types/errors';

it('copySharedList conserva 401 sin llamar al backend ni exponer el mensaje crudo', async () => {
    mocks.requireAuthenticatedUser.mockRejectedValueOnce(new AuthenticationError('detalle interno'));
    expect(await copySharedList('fixture')).toEqual({ ok: false, status: 401 });
    expect(mocks.researchRequest).not.toHaveBeenCalled();
});
