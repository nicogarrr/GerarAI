import { render, screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/cripto' }));

import { FearGreedSection, fngClassificationLabel } from '@/components/cripto/FearGreedSection';
import type { CriptoSentimentIndicator, CriptoSentimentResult } from '@/lib/actions/cripto.actions';
import { t } from '@/lib/i18n/t';
import { createTranslator } from '@/lib/i18n/translate';

const base = {
    id: 'fng_cripto' as const,
    nombre: 'x',
    unidad: 'x',
    fuente: 'alternative.me' as const,
    fuente_url: 'https://alternative.me/crypto/fear-and-greed-index/',
    territorio: 'Global',
    actualizado: '2026-12-08',
    aviso: null,
};
const fng = (over: Partial<CriptoSentimentIndicator> = {}): CriptoSentimentIndicator => ({
    ...base, valor: 7, periodo: '2026-12-08', periodo_texto: 'x', clasificacion: 'Extreme Fear', estado: 'ok', ...over,
});
const data = (...indicators: CriptoSentimentIndicator[]): CriptoSentimentResult => ({ status: 'ok', indicators });
const view = (d: CriptoSentimentResult | null, ti = t) =>
    render(<FearGreedSection data={d} ti={ti} formatDate={(iso) => `FECHA ${iso}`} />);

describe('FearGreedSection', () => {
    it('valor, clasificacion traducida, unidad, fecha y fuente visibles', () => {
        const { container } = view(data(fng()));
        expect(screen.getByText('7')).toBeInTheDocument();
        expect(screen.getByText('Miedo extremo')).toBeInTheDocument();
        expect(container.textContent).toContain('Dato del FECHA 2026-12-08');
        const link = screen.getByRole('link', { name: 'Fuente: alternative.me (Fear & Greed Index)' });
        expect(link).toHaveAttribute('href', base.fuente_url);
    });
    it('las cinco clasificaciones se traducen; una desconocida se muestra tal cual', () => {
        expect(fngClassificationLabel('Extreme Fear', t)).toBe('Miedo extremo');
        expect(fngClassificationLabel('Fear', t)).toBe('Miedo');
        expect(fngClassificationLabel('Neutral', t)).toBe('Neutral');
        expect(fngClassificationLabel('Greed', t)).toBe('Codicia');
        expect(fngClassificationLabel('Extreme Greed', t)).toBe('Codicia extrema');
        expect(fngClassificationLabel('Pánico raro', t)).toBe('Pánico raro');
    });
    it('desfasado: cifra visible con aviso ambar', () => {
        view(data(fng({ estado: 'desfasado', aviso: 'x' })));
        expect(screen.getByText('7')).toBeInTheDocument();
        expect(screen.getByRole('status').textContent).toContain('desfasado');
    });
    it('sin_datos y no_disponible: aviso sin cifra', () => {
        view(data(fng({ valor: null, estado: 'sin_datos', aviso: 'x' })));
        expect(screen.getByText(t('markets.cripto.fngNoValue'))).toBeInTheDocument();
        view(data(fng({ valor: null, periodo: null, estado: 'no_disponible', aviso: 'x' })));
        expect(screen.getAllByText(t('markets.cripto.fngUnavailable')).length).toBeGreaterThan(0);
    });
    it.each([
        ['es', 'Reintentar', 'error', null],
        ['en', 'Retry', 'error', null],
        ['es', 'Reintentar', 'sin lecturas', data()],
        ['en', 'Retry', 'sin lecturas', data()],
    ] as const)('%s: muestra el aviso y el reintento por separado (%s, %s)', (locale, retry, _state, result) => {
        const ti = createTranslator(locale);
        view(result, ti);
        const panel = within(screen.getByRole('status'));
        expect(panel.getByText(ti(result === null ? 'markets.cripto.fngLoadError' : 'markets.cripto.fngUnavailable'), { exact: true })).toBeVisible();
        expect(panel.getByRole('link', { name: retry })).toHaveAttribute('href', '/cripto');
        expect(screen.queryByRole('listitem')).not.toBeInTheDocument();
    });
});

describe('atribucion obligatoria (licencia alternative.me)', () => {
    it('sin cifra (no_disponible) la fuente y el aviso de no afiliacion siguen visibles', () => {
        view(data(fng({ estado: 'no_disponible', valor: null, periodo: null, clasificacion: null })));
        expect(screen.getByRole('link', { name: 'Fuente: alternative.me (Fear & Greed Index)' }).closest('p')).toHaveTextContent('ni está afiliado a ellos');
    });
    it('enlace en el mismo contenedor que la cifra, text-sm y contraste normal', () => {
        view(data(fng()));
        const link = screen.getByRole('link', { name: 'Fuente: alternative.me (Fear & Greed Index)' });
        const block = link.closest('li');
        expect(block).not.toBeNull();
        // La atribucion va pegada al dato: mismo bloque <li> que el valor.
        expect(block).toContainElement(screen.getByText('7'));
        // Aviso de no afiliacion exigido por la licencia, en el MISMO bloque y el mismo parrafo que el enlace.
        expect(block).toHaveTextContent('GerarAI no es alternative.me ni está afiliado a ellos.');
        expect(link.closest('p')).toHaveTextContent('GerarAI no es alternative.me ni está afiliado a ellos.');
        const attr = link.closest('p');
        expect(attr?.className).toContain('text-sm');
        expect(attr?.className).not.toContain('text-xs');
        expect(attr?.className).not.toContain('text-gray-400');
    });
});
