import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ request: vi.fn(), requireUser: vi.fn() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.requireUser }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: async () => 'en' }));

import { runThesisDebate } from '@/lib/actions/thesis-jobs.actions';
import { AppError } from '@/lib/types/errors';

const outcome = { ticker: 'TEST', bull_case: 'Fixture', verdict: 'neutral', thesis_version_id: 70 };

beforeEach(() => vi.resetAllMocks());

describe('runThesisDebate binds the displayed thesis version', () => {
    it('attaches the viewed ID and accepts a response only with that ID', async () => {
        mocks.request.mockResolvedValue(outcome);
        const response = await runThesisDebate(' test ', 70);
        expect(mocks.requireUser).toHaveBeenCalledOnce();
        expect(mocks.request).toHaveBeenCalledExactlyOnceWith('/api/thesis/TEST/debate?thesis_version_id=70', { method: 'POST', timeoutMs: 55_000 });
        expect(response).toMatchObject({ ok: true, debate: { thesis_version_id: 70 } });
    });

    it.each([71, undefined, '70'])('discards a result for an absent or different ID (%s)', async (returnedId) => {
        mocks.request.mockResolvedValue({ ...outcome, thesis_version_id: returnedId });
        expect(await runThesisDebate('TEST', 70)).toMatchObject({ ok: false, needsReload: true });
    });

    it('returns reload-only, without sending, when the displayed ID is invalid', async () => {
        expect(await runThesisDebate('TEST', 0)).toMatchObject({ ok: false, needsReload: true });
        expect(mocks.request).not.toHaveBeenCalled();
    });

    it('distinguishes a stale reply from unrelated publication failures', async () => {
        mocks.request.mockRejectedValueOnce(new AppError('Displayed thesis version is stale', 'RESEARCH_API_ERROR', 409));
        expect(await runThesisDebate('TEST', 70)).toMatchObject({ ok: false, needsReload: true });
        mocks.request.mockRejectedValueOnce(new AppError('Not publishable', 'RESEARCH_API_ERROR', 409));
        const denied = await runThesisDebate('TEST', 70);
        expect(denied).toMatchObject({ ok: false });
        expect(denied).not.toHaveProperty('needsReload');
    });
});
