// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchPublicShare } from '@/lib/research/public-share-fetch';
import { createTranslator } from '@/lib/i18n/translate';

vi.mock('server-only', () => ({}));

afterEach(() => vi.unstubAllGlobals());

describe('public share Retry-After', () => {
    it.each([
        ['30', 30], [null, null], ['not-a-delay', null], ['0', null],
    ])('preserves %s without consulting or returning the upstream error body', async (header, seconds) => {
        const fetch = vi.fn().mockResolvedValue(new Response('private proxy body', {
            status: 429,
            headers: header ? { 'Retry-After': header } : {},
        }));
        vi.stubGlobal('fetch', fetch);
        const usable = vi.fn();
        expect(await fetchPublicShare('https://fixture.example.test/share', '203.0.113.7', usable))
            .toEqual({ kind: 'limited', retryAfterSeconds: seconds });
        expect(usable).not.toHaveBeenCalled();
        expect(fetch).toHaveBeenCalledTimes(1);
        expect(fetch.mock.calls[0][1]).toMatchObject({ cache: 'no-store', headers: { 'X-Forwarded-For': '203.0.113.7' } });
    });

    it('does not lose the duration in either supported locale', () => {
        expect(createTranslator('en')('errors.friendly.rateLimitWait', { seconds: 30 })).toContain('30 seconds');
        expect(createTranslator('es')('errors.friendly.rateLimitWait', { seconds: 30 })).toContain('30 segundos');
    });
});
