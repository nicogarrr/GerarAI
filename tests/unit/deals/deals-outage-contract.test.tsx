import { prerender } from 'react-dom/static';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ auth: vi.fn(), request: vi.fn() }));
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => ({ value: 'es' }) }), headers: async () => new Headers() }));
vi.mock('@/lib/auth/require-user', () => ({ requireAuthenticatedUser: mocks.auth }));
vi.mock('@/lib/research/client', () => ({ researchRequest: mocks.request }));

import DealsPage from '@/app/(root)/deals/page';
import { AppError, AuthenticationError, ExternalAPIError } from '@/lib/types/errors';

const empty = 'Ahora mismo no hay deals en efectivo verificados en documentos oficiales.';
const unavailable = 'no está disponible ahora mismo';

async function renderPage() {
    const { prelude } = await prerender(await DealsPage());
    return new DOMParser().parseFromString(await new Response(prelude).text(), 'text/html');
}

beforeEach(() => {
    mocks.auth.mockReset().mockResolvedValue({ id: 'local-fixture' });
    mocks.request.mockReset();
});

describe('/deals no anuncia la sección apagada y distingue la lectura fallida', () => {
    it('el 404 explícito del API muestra el estado vacío, sin texto de no activada', async () => {
        mocks.request.mockRejectedValue(new AppError('public_deals_disabled', 'RESEARCH_API_ERROR', 404));
        const doc = await renderPage();
        expect(doc.querySelector('[role="status"]')?.textContent).toBe(empty);
        expect(doc.querySelector('a[href="/deals"]')).toBeNull();
        expect(mocks.request).toHaveBeenCalledWith('/api/public-deals');
    });

    it.each([
        new AppError('Not Found', 'RESEARCH_API_ERROR', 404),
        new AppError('public_deals_disabled', 'RESEARCH_API_ERROR', 503),
        new ExternalAPIError('sin conexión sintética', 'research'),
    ])('un error no confirma flag apagado: %s', async (error) => {
        mocks.request.mockRejectedValue(error);
        const doc = await renderPage();
        expect(doc.querySelector('[role="status"]')?.textContent).toContain(unavailable);
        expect(doc.querySelector('a[href="/deals"]')?.textContent).toBe('Reintentar');
        expect(doc.body.textContent).not.toContain('aún no está activada');
        expect(doc.body.textContent).not.toContain('Ahora mismo no hay deals');
    });

    it.each([
        null,
        {},
        { status: 'disabled', deals: [] },
        { status: 'ok', deals: {}, incomplete_hidden: false, disclaimer: '' },
        { status: 'ok', deals: [], incomplete_hidden: 'false', disclaimer: '' },
        { status: 'ok', deals: [{ id: 1, target_name: 'Acuerdo roto' }], incomplete_hidden: false, disclaimer: '' },
    ])('un cuerpo 200 mal formado muestra indisponibilidad: %j', async (body) => {
        mocks.request.mockResolvedValue(body);
        const doc = await renderPage();
        expect(doc.querySelector('[role="status"]')?.textContent).toContain(unavailable);
        expect(doc.querySelector('a[href="/deals"]')?.textContent).toBe('Reintentar');
        expect(doc.querySelector('a[href="/deals/1"]')).toBeNull();
    });

    it('conserva la decisión de lista válida y valores nulos o cero', async () => {
        const row = {
            id: 42, target_name: null, target_ticker: 'FIXTURE', buyer_name: null,
            cash_price: 10, currency: 'USD', announced_on: null, current_price: null,
            math: { spread_gross_pct: 0, spread_annualized_pct: null },
        };
        mocks.request.mockResolvedValue({ status: 'ok', deals: [row], incomplete_hidden: false, disclaimer: '' });
        const doc = await renderPage();
        expect(doc.querySelector('a[href="/deals/42"]')?.textContent).toContain('FIXTURE');
        expect(doc.querySelector('a[href="/deals/42"]')?.textContent).toContain('0,00');
        expect(doc.body.textContent).not.toContain(unavailable);
    });

    it('no convierte el fallo de sesión en una respuesta de producto ni lee el backend', async () => {
        const error = new AuthenticationError();
        mocks.auth.mockRejectedValue(error);
        await expect(DealsPage()).rejects.toBe(error);
        expect(mocks.request).not.toHaveBeenCalled();
    });
});
