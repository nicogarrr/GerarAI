import { beforeEach, expect, it, vi } from 'vitest';

const h = vi.hoisted(() => ({ request: vi.fn(), revalidate: vi.fn() }));
vi.mock('next/cache', () => ({ revalidatePath: h.revalidate }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: async () => ({ id: 'fixture-user' }) }));
vi.mock('@/lib/research/backend-error-locale', () => ({ requestLocale: async () => 'es', backendMessageForRequest: async (v: string) => v }));
vi.mock('@/lib/research/client', () => ({ researchRequest: h.request, jsonBody: JSON.stringify }));

import * as actions from '@/lib/actions/community-theses.actions';

beforeEach(() => {
    h.request.mockReset().mockResolvedValue({});
    h.revalidate.mockReset();
});

it.each([0, -1, 3.5, 2_147_483_648, '001', true])('rejects an invalid publication ID before calling the backend: %s', async (input) => {
    const id = input as number;
    const form = new FormData();
    form.set('file', new File(['fixture'], 'version.txt', { type: 'text/plain' }));
    form.set('visibility', 'private');
    form.set('body', 'Comentario de prueba');
    expect(await actions.getCommunityThesisDetail(id)).toBeNull();
    expect(await actions.getCommunityThesisComments(id)).toBeNull();
    const writes = await Promise.all([
        actions.uploadCommunityThesisVersion(id, form), actions.adoptCommunityThesis(id),
        actions.syncCommunityThesis(id), actions.unadoptCommunityThesis(id),
        actions.checkCommunityThesisCorrections(id), actions.checkoutCommunityThesis(id),
        actions.updateCommunityThesisVisibility(id, form), actions.toggleCommunityThesisLike(id),
        actions.forkCommunityThesis(id), actions.commentCommunityThesis(id, form),
        actions.deleteCommunityThesisComment(id, 5),
    ]);
    for (const result of writes) expect(result.ok).toBe(false);
    expect(h.request).not.toHaveBeenCalled();
    expect(h.revalidate).not.toHaveBeenCalled();
});

it('validates the comment ID separately and preserves valid endpoint/method', async () => {
    expect((await actions.deleteCommunityThesisComment(9, 2_147_483_648)).ok).toBe(false);
    expect(h.request).not.toHaveBeenCalled();
    expect((await actions.deleteCommunityThesisComment(9, 2_147_483_647)).ok).toBe(true);
    expect(h.request).toHaveBeenCalledWith('/api/community-theses/9/comments/2147483647', { method: 'DELETE' });
});
