import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    requireAuthenticatedUser: vi.fn(),
    getTaxReport: vi.fn(),
    buildTaxReportMarkdown: vi.fn(),
    buildMemoPdf: vi.fn(),
    researchRequest: vi.fn(),
}));

vi.mock('@/lib/auth/require-user', () => ({
    requireAuthenticatedUser: mocks.requireAuthenticatedUser,
}));
vi.mock('@/lib/actions/taxes.actions', () => ({ getTaxReport: mocks.getTaxReport }));
vi.mock('@/lib/taxes/report-markdown', () => ({
    buildTaxReportMarkdown: mocks.buildTaxReportMarkdown,
}));
vi.mock('@/lib/thesis/memo-pdf', () => ({ buildMemoPdf: mocks.buildMemoPdf }));
vi.mock('@/lib/i18n/server', () => ({
    getLocale: async () => 'es',
    getT: async () => (key: string) => key,
}));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.researchRequest }));

import { GET as thesisWatch } from '@/app/api/companies/[ticker]/thesis-watch/route';
import { POST as thesisWatchDecision } from '@/app/api/companies/[ticker]/thesis-watch/events/[eventId]/decision/route';
import { GET as taxReportPdf } from '@/app/api/taxes/report/[year]/pdf/route';
import { AuthenticationError } from '@/lib/types/errors';

const req = (url: string, init?: RequestInit) => new Request(url, init);

beforeEach(() => {
    vi.clearAllMocks();
    mocks.requireAuthenticatedUser.mockResolvedValue({ id: 'user_1' });
});

describe('GET /api/taxes/report/[year]/pdf', () => {
    const ctx = (year: string) => ({ params: Promise.resolve({ year }) });

    it('año inválido: 400 sin pedir el informe (ni 2026abc ni fuera de rango)', async () => {
        for (const year of ['2026abc', 'abc', '1999', '2201', '202']) {
            const res = await taxReportPdf(req(`https://app.example/api/taxes/report/${year}/pdf`), ctx(year));
            expect(res.status).toBe(400);
            expect(res.headers.get('cache-control')).toBe('no-store');
        }
        expect(mocks.getTaxReport).not.toHaveBeenCalled();
        expect(mocks.buildMemoPdf).not.toHaveBeenCalled();
    });

    it('sin informe no hay PDF con ceros: 503', async () => {
        mocks.getTaxReport.mockRejectedValue(new Error('backend caído'));
        const res = await taxReportPdf(req('https://app.example/api/taxes/report/2026/pdf'), ctx('2026'));
        expect(res.status).toBe(503);
        expect(mocks.buildMemoPdf).not.toHaveBeenCalled();
    });

    it('informe todavía no generado: 503, sin transformar ni renderizar cifras', async () => {
        mocks.getTaxReport.mockResolvedValue({ state: 'not_generated', persisted: false, generated_at: null, summary: null });
        const res = await taxReportPdf(req('https://app.example/api/taxes/report/2026/pdf'), ctx('2026'));
        expect(res.status).toBe(503);
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(mocks.buildTaxReportMarkdown).not.toHaveBeenCalled();
        expect(mocks.buildMemoPdf).not.toHaveBeenCalled();
    });

    it('informe ok: PDF adjunto con las mismas cifras (markdown del informe)', async () => {
        const report = { state: 'generated', persisted: true, summary: { total_realized_gain_base: 123 } };
        mocks.getTaxReport.mockResolvedValue(report);
        mocks.buildTaxReportMarkdown.mockReturnValue('# Informe 2026');
        mocks.buildMemoPdf.mockResolvedValue(new Uint8Array([37, 80, 68, 70]));
        const res = await taxReportPdf(req('https://app.example/api/taxes/report/2026/pdf'), ctx('2026'));
        expect(res.status).toBe(200);
        expect(res.headers.get('content-type')).toBe('application/pdf');
        expect(res.headers.get('content-disposition')).toBe('attachment; filename="informe-renta-2026.pdf"');
        expect(mocks.buildTaxReportMarkdown).toHaveBeenCalledWith(report, 2026, 'es');
        expect(mocks.buildMemoPdf).toHaveBeenCalledWith('# Informe 2026', { locale: 'es' });
        expect(new Uint8Array(await res.arrayBuffer())).toEqual(new Uint8Array([37, 80, 68, 70]));
    });

    it('sin sesión: 401 sin pedir el informe', async () => {
        mocks.requireAuthenticatedUser.mockRejectedValue(new AuthenticationError('No autenticado'));
        const res = await taxReportPdf(req('https://app.example/api/taxes/report/2026/pdf'), ctx('2026'));
        expect(res.status).toBe(401);
        expect(mocks.getTaxReport).not.toHaveBeenCalled();
    });
});

describe('GET /api/companies/[ticker]/thesis-watch', () => {
    const ctx = (ticker: string) => ({ params: Promise.resolve({ ticker }) });

    it('ticker inválido: 400 sin llamar al backend', async () => {
        for (const ticker of ['..', 'A/B', '', 'x'.repeat(33), 'MSFT;DROP']) {
            const res = await thesisWatch(req('https://app.example/api/companies/x/thesis-watch'), ctx(ticker));
            expect(res.status).toBe(400);
        }
        expect(mocks.researchRequest).not.toHaveBeenCalled();
    });

    it('ok: proxya al backend con el ticker codificado y sin caché', async () => {
        mocks.researchRequest.mockResolvedValue({ status: 'ok', events: [] });
        const res = await thesisWatch(req('https://app.example/api/companies/BRK.B/thesis-watch'), ctx('BRK.B'));
        expect(res.status).toBe(200);
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(await res.json()).toEqual({ status: 'ok', events: [] });
        expect(mocks.researchRequest).toHaveBeenCalledWith('/api/companies/BRK.B/thesis-watch');
    });

    it('backend caído: 502 unavailable, nunca un 200 vacío', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('timeout'));
        const res = await thesisWatch(req('https://app.example/api/companies/MSFT/thesis-watch'), ctx('MSFT'));
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ status: 'unavailable' });
    });
});

describe('POST /api/companies/[ticker]/thesis-watch/events/[eventId]/decision', () => {
    const ctx = (ticker: string, eventId: string) => ({ params: Promise.resolve({ ticker, eventId }) });
    const post = (body: unknown) => req('https://app.example/api/companies/MSFT/thesis-watch/events/7/decision', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: typeof body === 'string' ? body : JSON.stringify(body),
    });

    it('ticker/eventId/decisión inválidos: 400 sin llamar al backend', async () => {
        expect((await thesisWatchDecision(post({ decision: 'mantener' }), ctx('..', '7'))).status).toBe(400);
        expect((await thesisWatchDecision(post({ decision: 'mantener' }), ctx('MSFT', 'abc'))).status).toBe(400);
        expect((await thesisWatchDecision(post({ decision: 'vender' }), ctx('MSFT', '7'))).status).toBe(400);
        expect((await thesisWatchDecision(post('no-json'), ctx('MSFT', '7'))).status).toBe(400);
        expect(mocks.researchRequest).not.toHaveBeenCalled();
    });

    it('decisión válida: POST al backend con actor user y solo la decisión', async () => {
        mocks.researchRequest.mockResolvedValue({ status: 'ok' });
        const res = await thesisWatchDecision(post({ decision: 'actualizar', actor: 'admin', extra: 1 }), ctx('MSFT', '7'));
        expect(res.status).toBe(200);
        expect(mocks.researchRequest).toHaveBeenCalledWith(
            '/api/companies/MSFT/thesis-watch/events/7/decision',
            expect.objectContaining({
                method: 'POST',
                body: JSON.stringify({ decision: 'actualizar', actor: 'user' }),
            }),
        );
    });

    it('backend caído: 502 unavailable', async () => {
        mocks.researchRequest.mockRejectedValue(new Error('timeout'));
        const res = await thesisWatchDecision(post({ decision: 'descartar' }), ctx('MSFT', '7'));
        expect(res.status).toBe(502);
        expect(await res.json()).toEqual({ status: 'unavailable' });
    });
});
