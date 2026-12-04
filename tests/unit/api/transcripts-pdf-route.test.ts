// @vitest-environment node
import { NextRequest } from 'next/server';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { identity, user } = vi.hoisted(() => ({
    identity: vi.fn(),
    user: vi.fn(),
}));

vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: identity }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));

const TRANSCRIPT = {
    ticker: 'ASTS',
    title: 'ASTS Q3 2026 earnings call',
    period: '2026-Q3',
    source_url: 'https://ir.example.com/q3-2026-transcript',
    published_at: '2026-11-19T14:00:00+00:00',
    turns: [{ speaker: 'Operator', role: 'Operator', text: 'Good afternoon, everyone.' }],
};

function callGet(ticker: string) {
    return import('@/app/api/transcripts/[ticker]/pdf/route').then(({ GET }) =>
        GET(new NextRequest(`http://localhost/api/transcripts/${ticker}/pdf`), {
            params: Promise.resolve({ ticker }),
        }),
    );
}

describe('GET /api/transcripts/[ticker]/pdf', () => {
    beforeEach(() => {
        vi.resetModules();
        vi.clearAllMocks();
        vi.unstubAllEnvs();
        vi.unstubAllGlobals();
        vi.stubEnv('FMP_BACKEND_URL', 'https://backend.example');
        user.mockResolvedValue({ id: 'u1' });
        identity.mockResolvedValue({ 'x-research-user': 'u1' });
    });

    it('sirve el PDF con filename saneado (200)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
            new Response(JSON.stringify(TRANSCRIPT), { status: 200 }),
        ));
        const response = await callGet('asts');
        expect(response.status).toBe(200);
        expect(response.headers.get('Content-Type')).toBe('application/pdf');
        expect(response.headers.get('Content-Disposition')).toBe(
            'attachment; filename="transcripcion-asts-2026-Q3.pdf"',
        );
        expect(Buffer.from(await response.arrayBuffer()).subarray(0, 5).toString('latin1')).toBe('%PDF-');
    });

    it('un period con comillas, salto de linea y no-latin1 no rompe la cabecera (sin 500)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(
            new Response(JSON.stringify({ ...TRANSCRIPT, period: '2026-"Q3"\n≥' }), { status: 200 }),
        ));
        const response = await callGet('asts');
        expect(response.status).toBe(200);
        const disposition = response.headers.get('Content-Disposition') ?? '';
        expect(disposition).toMatch(/^attachment; filename="transcripcion-asts-[A-Za-z0-9._-]+\.pdf"$/);
        expect(disposition).toContain('2026-');
        expect(disposition).not.toContain('"Q3"');
    });

    it('devuelve 400 con un ticker no valido', async () => {
        const response = await callGet('bad ticker!');
        expect(response.status).toBe(400);
    });

    it('devuelve 404 cuando el backend no tiene transcripcion', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 404 })));
        const response = await callGet('nope');
        expect(response.status).toBe(404);
        await expect(response.json()).resolves.toEqual({
            error: 'Aún no hay ninguna transcripción de este ticker',
        });
    });

    it('devuelve 503 sin backend configurado', async () => {
        vi.stubEnv('FMP_BACKEND_URL', '');
        const response = await callGet('asts');
        expect(response.status).toBe(503);
    });
});
