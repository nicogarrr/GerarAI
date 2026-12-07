import { beforeEach, describe, expect, it, vi } from 'vitest';

import { createTranslator } from '@/lib/i18n/translate';

const { summary, tearsheet, user, buildMemoPdf, locale, getT } = vi.hoisted(() => ({
    summary: vi.fn(), tearsheet: vi.fn(), user: vi.fn(), buildMemoPdf: vi.fn(), locale: vi.fn(), getT: vi.fn(),
}));
vi.mock('@/lib/i18n/server', () => ({ getLocale: locale, getT }));
vi.mock('@/lib/actions/portfolio.actions', () => ({ getPortfolioSummary: summary, getPortfolioTearsheet: tearsheet }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: user }));
vi.mock('@/lib/thesis/memo-pdf', () => ({ buildMemoPdf }));

const ok = {
    totalValue: 100, totalCost: 0, totalGain: 0, totalGainPercent: 0, holdings: [], equityValue: 0, cash: 100,
    baseCurrency: 'EUR', status: 'ok', missingFx: [], valuationHold: [],
};

describe('GET /api/portfolio/report/pdf', () => {
    beforeEach(() => {
        vi.resetModules(); vi.clearAllMocks();
        user.mockResolvedValue({ id: 'u1' });
        locale.mockResolvedValue('es');
        // Traductor real honrando el locale mockeado: el 503 pinta el error
        // en el idioma del usuario, no un literal fijo.
        getT.mockImplementation(async () => createTranslator(await locale()));
        summary.mockResolvedValue(ok);
        tearsheet.mockResolvedValue(null);
        buildMemoPdf.mockResolvedValue(Buffer.from('%PDF-'));
    });
    it('lee la cartera DEL USUARIO autenticado y entrega un PDF adjunto sin caché', async () => {
        const { GET } = await import('@/app/api/portfolio/report/pdf/route');
        const res = await GET();
        expect(res.status).toBe(200);
        expect(summary).toHaveBeenCalledWith('u1');
        expect(tearsheet).toHaveBeenCalledWith('u1');
        expect(res.headers.get('content-type')).toBe('application/pdf');
        expect(res.headers.get('cache-control')).toBe('no-store');
        expect(res.headers.get('content-disposition')).toMatch(/^attachment; filename="informe-cartera-\d{4}-\d{2}-\d{2}\.pdf"$/);
        expect(buildMemoPdf.mock.calls[0][0]).toContain('# Informe de cartera');
    });
    it('sin resumen responde 503 y NO fabrica un PDF con ceros', async () => {
        summary.mockRejectedValue(new Error('backend caído'));
        const { GET } = await import('@/app/api/portfolio/report/pdf/route');
        const res = await GET();
        expect(res.status).toBe(503);
        expect(buildMemoPdf).not.toHaveBeenCalled();
        expect(await res.json()).toEqual({ error: 'Informe no disponible' });
    });
    it('sin resumen responde 503 en el idioma del usuario (en)', async () => {
        locale.mockResolvedValue('en');
        summary.mockRejectedValue(new Error('backend caído'));
        const { GET } = await import('@/app/api/portfolio/report/pdf/route');
        const res = await GET();
        expect(res.status).toBe(503);
        expect(buildMemoPdf).not.toHaveBeenCalled();
        expect(await res.json()).toEqual({ error: 'Report unavailable' });
    });
    it('sin sesión no lee la cartera de nadie', async () => {
        // Tras resetModules la ruta carga su propia copia de la clase de error.
        const { AuthenticationError } = await import('@/lib/types/errors');
        user.mockRejectedValue(new AuthenticationError());
        const { GET } = await import('@/app/api/portfolio/report/pdf/route');
        const res = await GET();
        expect(res.status).toBe(401);
        expect(summary).not.toHaveBeenCalled();
    });
    it('el informe sale en el idioma del usuario', async () => {
        locale.mockResolvedValue('en');
        const { GET } = await import('@/app/api/portfolio/report/pdf/route');
        await GET();
        expect(buildMemoPdf.mock.calls[0][0]).toContain('# Portfolio report');
    });
    it('el pie del PDF sale en el idioma del usuario (en y es)', async () => {
        for (const l of ['en', 'es']) {
            buildMemoPdf.mockClear();
            locale.mockResolvedValue(l);
            const { GET } = await import('@/app/api/portfolio/report/pdf/route');
            await GET();
            expect(buildMemoPdf.mock.calls[0][1]).toEqual({ locale: l });
        }
    });
});
