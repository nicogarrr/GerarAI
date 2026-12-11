import { getRedirectUrl, unstable_getResponseFromNextConfig } from 'next/experimental/testing/server';
import { describe, expect, it } from 'vitest';
import nextConfig from '../../../next.config';
import { requiresSession } from '@/lib/auth/session-gate';

describe('methodology alias', () => {
    it('redirects without a session to the canonical public page and preserves query parameters', async () => {
        const response = await unstable_getResponseFromNextConfig({
            nextConfig, url: 'https://example.test/methodology?ref=old',
        });
        expect(response.status).toBe(308);
        expect(getRedirectUrl(response)).toBe('https://example.test/metodologia?ref=old');
        expect(requiresSession('/metodologia')).toBe(false);
    });

    it('does not redirect the canonical or nested path', async () => {
        for (const path of ['/metodologia', '/methodology/other']) {
            const response = await unstable_getResponseFromNextConfig({ nextConfig, url: `https://example.test${path}` });
            expect(getRedirectUrl(response)).toBeNull();
        }
    });
});
