import path from 'node:path';
import { readFileSync } from 'node:fs';

import { NextRequest } from 'next/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { buildMemoPdf, identity, user } = vi.hoisted(() => ({
    buildMemoPdf: vi.fn(),
    identity: vi.fn(),
    user: vi.fn(),
}));

vi.mock('@/lib/thesis/memo-pdf', () => ({ buildMemoPdf }));
vi.mock('@/lib/auth/research-identity', () => ({ researchIdentityHeaders: identity }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));

const fixture = readFileSync(
    path.join(process.cwd(), 'data-engine/tests/release_thesis_matrix/fixtures/pdf_sparse_draft.md'),
    'utf8',
);

const memoType = { 'Content-Type': 'text/markdown; charset=utf-8' };

describe('GET /api/thesis/[ticker]/pdf', () => {
    afterEach(() => {
        vi.unstubAllEnvs();
        vi.unstubAllGlobals();
    });
    beforeEach(() => {
        vi.resetModules();
        vi.clearAllMocks();
        vi.stubEnv('FMP_BACKEND_URL', 'https://backend.example');
        user.mockResolvedValue({ id: 'u1' });
        identity.mockResolvedValue({ 'x-research-user': 'u1' });
        buildMemoPdf.mockResolvedValue(Buffer.from([0x25, 0x50, 0x44, 0x46]));
    });

    it('pasa el memo canónico del borrador al PDF sin añadir valoración', async () => {
        expect(fixture).toContain('BORRADOR sin publicar');
        for (const forbidden of ['999', '888', '40 %', '$', 'Valoración y escenarios', 'Margen de seguridad']) {
            expect(fixture).not.toContain(forbidden);
        }
        const fetchMock = vi.fn().mockResolvedValue(new Response(fixture, { status: 200, headers: memoType }));
        vi.stubGlobal('fetch', fetchMock);
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');

        const response = await GET(
            new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1'),
            { params: Promise.resolve({ ticker: 'pdft' }) },
        );

        expect(response.status).toBe(200);
        expect(fetchMock).toHaveBeenCalledWith(
            'https://backend.example/api/thesis/PDFT/memo.md?draft=1&pdf=1',
            { headers: { 'x-research-user': 'u1' }, cache: 'no-store', signal: expect.any(AbortSignal) },
        );
        expect(buildMemoPdf).toHaveBeenCalledTimes(1);
        expect(buildMemoPdf).toHaveBeenCalledWith(fixture, { cover: true, toc: true, locale: 'es' });
        expect(Buffer.from(await response.arrayBuffer()).toString('latin1')).toBe('%PDF');
        expect(response.headers.get('Content-Type')).toBe('application/pdf');
        expect(response.headers.get('Content-Disposition')).toBe('attachment; filename="tesis-pdft-v1-borrador.pdf"');
        expect(response.headers.get('Cache-Control')).toBe('no-store');
    });

    it('reads the version of an English memo for the file name', async () => {
        const english = '# Thesis memo — PDFT (Pdft)\n\nVersion 3 · status published · rating buy\n';
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(english, { status: 200, headers: memoType })));
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');

        const response = await GET(
            new NextRequest('http://localhost/api/thesis/pdft/pdf'),
            { params: Promise.resolve({ ticker: 'pdft' }) },
        );

        expect(response.status).toBe(200);
        expect(buildMemoPdf).toHaveBeenCalledWith(english, { cover: true, toc: true, locale: 'en' });
        expect(response.headers.get('Content-Disposition')).toBe('attachment; filename="thesis-pdft-v3.pdf"');
    });

    it('names an English draft or archived memo «thesis-…-draft.pdf»', async () => {
        const english = '# Thesis memo — PDFT (Pdft)\n\nVersion 2 · status draft · generated Oct 20, 2026, 14:03 UTC\n';
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(english, { status: 200, headers: memoType })));
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');

        const draft = await GET(
            new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1'),
            { params: Promise.resolve({ ticker: 'pdft' }) },
        );
        expect(draft.headers.get('Content-Disposition')).toBe('attachment; filename="thesis-pdft-v2-draft.pdf"');

        // Memo archivado en inglés: sin línea de versión, prefijo inglés igualmente.
        const archived = '# Thesis memo - PDFT\n\nArchived thesis v4 (2026-09-01): The model is not publishable.\n';
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(archived, { status: 200, headers: memoType })));
        const response = await GET(
            new NextRequest('http://localhost/api/thesis/pdft/pdf'),
            { params: Promise.resolve({ ticker: 'pdft' }) },
        );
        expect(response.headers.get('Content-Disposition')).toBe('attachment; filename="thesis-pdft.pdf"');
    });
    it('pins a labeled draft and renders only the version attested by the canonical memo', async () => {
        const reply = vi.fn().mockResolvedValue(new Response(fixture, {
            headers: { ...memoType, 'X-Thesis-Draft-Version': '1' },
        }));
        vi.stubGlobal('fetch', reply);
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const result = await GET(new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1&draft_version=1'), {
            params: Promise.resolve({ ticker: 'pdft' }),
        });
        expect(result.status).toBe(200);
        expect(reply.mock.calls[0][0]).toBe('https://backend.example/api/thesis/PDFT/memo.md?draft=1&pdf=1&draft_version=1');
        expect(buildMemoPdf).toHaveBeenCalledOnce();
        expect(result.headers.get('Content-Disposition')).toBe('attachment; filename="tesis-pdft-v1-borrador.pdf"');
    });

    it.each([
        ['es', 'Este borrador ya se publicó. Actualiza la ficha para descargar la versión publicada.'],
        ['en', 'This draft has already been published. Refresh the company page to download the published version.'],
    ])('orients the user when the exact draft has been published (%s)', async (locale, error) => {
        const reply = vi.fn().mockResolvedValue(Response.json({ detail: 'Requested version is no longer a draft' }, { status: 409 }));
        vi.stubGlobal('fetch', reply);
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const req = new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1&draft_version=1', {
            headers: { cookie: `gerarai_locale=${locale}` },
        });
        const result = await GET(req, { params: Promise.resolve({ ticker: 'pdft' }) });
        expect(result.status).toBe(409);
        expect(await result.json()).toEqual({ error });
        expect(reply).toHaveBeenCalledTimes(1);
        expect(buildMemoPdf).not.toHaveBeenCalled();
    });

    it('no muestra texto del backend ni confunde otros 409 con un borrador publicado', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ detail: 'fixture internal conflict' }, { status: 409 })));
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const result = await GET(new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1&draft_version=1'), {
            params: Promise.resolve({ ticker: 'pdft' }),
        });
        expect(result.status).toBe(409);
        expect(await result.json()).toEqual({ error: 'PDF no disponible' });
        expect(buildMemoPdf).not.toHaveBeenCalled();
    });

    it.each([null, '2'])('does not render a labeled draft without matching attestation (%s)', async attestation => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(fixture, {
            headers: attestation === null ? memoType : { ...memoType, 'X-Thesis-Draft-Version': attestation },
        })));
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const result = await GET(new NextRequest('http://localhost/api/thesis/pdft/pdf?draft=1&draft_version=1'), {
            params: Promise.resolve({ ticker: 'pdft' }),
        });
        expect(result.status).toBe(409);
        expect(buildMemoPdf).not.toHaveBeenCalled();
        expect(result.headers.has('Content-Disposition')).toBe(false);
    });

    it.each(['draft_version=1', 'draft=1&draft_version=0', 'draft=1&draft_version=2147483648', 'draft=1&draft_version=1&draft_version=2'])('rejects ambiguous or invalid draft pins before fetching (%s)', async query => {
        const reply = vi.fn().mockResolvedValue(new Response(fixture));
        vi.stubGlobal('fetch', reply);
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const result = await GET(new NextRequest(`http://localhost/api/thesis/pdft/pdf?${query}`), {
            params: Promise.resolve({ ticker: 'pdft' }),
        });
        expect(result.status).toBe(400);
        expect(reply).not.toHaveBeenCalled();
        expect(buildMemoPdf).not.toHaveBeenCalled();
    });

    it.each([
        ['non-Markdown payload', 'Maintenance fixture', { 'Content-Type': 'text/plain' }],
        ['blank Markdown', ' \n\t ', memoType],
    ])('rejects a %s before building or attaching a PDF', async (_name, body, headers) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { headers })));
        const { GET } = await import('@/app/api/thesis/[ticker]/pdf/route');
        const result = await GET(new NextRequest('http://localhost/api/thesis/pdft/pdf'), {
            params: Promise.resolve({ ticker: 'pdft' }),
        });
        expect(result.status).toBe(502);
        expect(result.headers.get('Content-Disposition')).toBeNull();
        expect(buildMemoPdf).not.toHaveBeenCalled();
        expect(await result.json()).toEqual({ error: 'PDF no disponible' });
    });
});
