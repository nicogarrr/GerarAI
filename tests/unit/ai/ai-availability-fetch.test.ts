import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchAiAvailability } from '@/lib/ai/ai-availability-fetch';

const allowed = { feature: 'chat', state: 'unverified', can_start: true, reason: 'not_probed', retry_after_seconds: null };
function respond(data: object) {
    const fetchMock = vi.fn().mockResolvedValue(Response.json({ data, error: null }));
    vi.stubGlobal('fetch', fetchMock);
    return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe('availability transport', () => {
    it('accepts the requested feature and attaches a bounded abort signal', async () => {
        const fetchMock = respond(allowed);
        // resets_at se normaliza a null cuando el backend no lo rellena (#8065).
        await expect(fetchAiAvailability('chat')).resolves.toEqual({ ...allowed, resets_at: null, provider: null });
        expect(fetchMock).toHaveBeenCalledWith('/api/ai/availability?feature=chat', { cache: 'no-store', signal: expect.any(AbortSignal) });
    });

    it.each([{ feature: 'analysis' }, { state: 'paused' }, { can_start: 'true' }, { state: 'unknown' }])('rejects an invalid allow: %o', async overrides => {
        respond({ ...allowed, ...overrides });
        await expect(fetchAiAvailability('chat')).rejects.toThrow('ai_availability_invalid');
    });
});
