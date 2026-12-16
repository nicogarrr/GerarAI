import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import ApiKeysForm from '@/components/settings/ApiKeysForm';
import { LocaleProvider } from '@/lib/i18n/client';

const calls = vi.hoisted(() => ({ posts: [] as Array<{ url: string; body: string }> }));

vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (init?.method === 'POST') {
        calls.posts.push({ url, body: String(init.body) });
        return new Response(JSON.stringify({ secret: 'gerar_live_x.y', id: 1 }), { status: 201 });
    }
    return new Response(JSON.stringify({ keys: [] }), { status: 200 });
}));

describe.each(['es', 'en'] as const)('ApiKeysForm · %s', (locale) => {
    afterEach(() => { calls.posts.length = 0; });
    it('ofrece el límite configurable que promete /developers y lo envía al crear', async () => {
        render(<LocaleProvider locale={locale}><ApiKeysForm /></LocaleProvider>);
        const limit = await screen.findByLabelText(locale === 'es' ? 'Límite de peticiones por minuto' : 'Request limit per minute');
        expect(limit).toHaveValue(60);
        expect(limit).toHaveAttribute('max', '120');
        expect(limit).toHaveAccessibleDescription();
        fireEvent.change(limit, { target: { value: '90' } });
        fireEvent.change(screen.getByLabelText(locale === 'es' ? 'Nombre de la clave' : 'Key name'), { target: { value: 'ci' } });
        fireEvent.click(screen.getByRole('button', { name: locale === 'es' ? /crear/i : /create/i }));
        await waitFor(() => expect(calls.posts.length).toBe(1));
        expect(JSON.parse(calls.posts[0].body)).toMatchObject({ rate_limit_per_minute: 90 });
    });
});
