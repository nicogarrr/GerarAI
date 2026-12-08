// La página es un server component traducido con getT(): lib/i18n/server lee
// la cookie de locale vía next/headers; sin cookie el locale es «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));
import { render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const getCriptoSentiment = vi.fn();
vi.mock('@/lib/actions/cripto.actions', () => ({
    getCriptoSentiment: (...a: unknown[]) => getCriptoSentiment(...a),
}));

import CriptoPage from '@/app/(root)/cripto/page';
import { t } from '@/lib/i18n/t';

const fngOk = (over: object = {}) => ({
    status: 'ok',
    indicators: [{
        id: 'fng_cripto', nombre: 'x', unidad: 'x', fuente: 'alternative.me',
        fuente_url: 'https://alternative.me/crypto/fear-and-greed-index/',
        territorio: 'Global', actualizado: '2026-12-08', valor: 7,
        periodo: '2026-12-08', periodo_texto: 'x', clasificacion: 'Extreme Fear',
        estado: 'ok', aviso: null, ...over,
    }],
});

beforeEach(() => {
    getCriptoSentiment.mockReset();
    getCriptoSentiment.mockResolvedValue({ status: 'unavailable', indicators: [] });
});

describe('/cripto con Fear & Greed', () => {
    it('con dato: valor, clasificacion en español, fuente y fecha visibles', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        const { container } = render(await CriptoPage());
        expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Cripto');
        expect(screen.getByText('7')).toBeInTheDocument();
        expect(screen.getByText('Miedo extremo')).toBeInTheDocument();
        expect(container.textContent).toContain('índice de 0 (miedo extremo) a 100 (codicia extrema)');
        const link = screen.getByRole('link', { name: 'Fuente: alternative.me (Fear & Greed Index)' });
        expect(link).toHaveAttribute('href', 'https://alternative.me/crypto/fear-and-greed-index/');
    });
    it('sin dato de sentimiento: avisa y no inventa cifra', async () => {
        render(await CriptoPage());
        expect(screen.getAllByRole('status').length).toBeGreaterThan(0);
        expect(screen.queryByRole('link', { name: /alternative.me/ })).toBeNull();
    });
    it('la accion falla (backend caido): seccion no_disponible, sin cifra', async () => {
        getCriptoSentiment.mockRejectedValue(new Error('down'));
        render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.fngUnavailable'))).toBeInTheDocument();
    });
    it('el bloque de mercado sigue sin datos y sin cifras de mercado', async () => {
        getCriptoSentiment.mockResolvedValue(fngOk());
        const { container } = render(await CriptoPage());
        expect(screen.getByText(t('markets.cripto.unavailableTitle'))).toBeInTheDocument();
        expect(screen.getByText(t('markets.cripto.unavailableBody'))).toBeInTheDocument();
        expect(container.textContent).not.toMatch(/[$€]\s?\d/);
    });
});
