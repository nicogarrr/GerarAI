import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ usePathname: () => '/macro-calendar' }));

import { FngSection } from '@/components/calendar/FngIndicators';
import type { FngIndicator, FngIndicatorsResult } from '@/lib/actions/macro-calendar.actions';
import { t } from '@/lib/i18n/t';

// Atribucion exigida por Alternative.me (backend, fng_macro_service.ATRIBUCION).
const ATRIBUCION = 'Fuente: Alternative.me, Crypto Fear & Greed Index (alternative.me/crypto/fear-and-greed-index/). GerarAI no es Alternative.me ni está afiliado a ellos.';
const fng = (over: Partial<FngIndicator> = {}): FngIndicator => ({
    id: 'fng_cripto', nombre: 'Índice de miedo y codicia, mercado cripto', unidad: '0 (miedo extremo) a 100 (codicia extrema)',
    fuente: 'Alternative.me (Crypto Fear & Greed Index)', fuente_url: 'https://alternative.me/crypto/fear-and-greed-index/',
    territorio: null, actualizado: '2026-12-08', valor: 7, periodo: '2026-12-08', periodo_texto: '8 de diciembre de 2026',
    clasificacion: 'Miedo extremo', clasificacion_original: 'Extreme Fear', estado: 'ok', aviso: null, ...over,
});
const data = (item: FngIndicator): FngIndicatorsResult => ({ status: 'ok', atribucion: ATRIBUCION, indicators: [item] });
const view = (d: FngIndicatorsResult | null) => render(<FngSection data={d} formatValue={(v) => `V${v}`} />);

describe('FngSection', () => {
    it('cifra, clasificacion y dia del dato', () => {
        const { container } = view(data(fng()));
        expect(container.textContent).toContain('V7');
        expect(container.textContent).toContain('Miedo extremo');
        expect(container.textContent).toContain('Dato del 8 de diciembre de 2026');
    });
    it('la nota declara que solo la etiqueta esta traducida (no promete literalidad)', () => {
        const { container } = view(data(fng()));
        expect(container.textContent).toContain('solo la etiqueta (miedo, codicia) está traducida al español');
        expect(container.textContent).not.toContain('tal como lo publica');
    });
    it('la cifra 0 se muestra (no es ausencia)', () => {
        const { container } = view(data(fng({ valor: 0 })));
        expect(container.textContent).toContain('V0');
    });
    it('atribucion y enlace en el MISMO bloque que la cifra, como exige la licencia', () => {
        const { container } = view(data(fng()));
        const link = screen.getByRole('link', { name: 'Fuente: Alternative.me' });
        expect(link).toHaveAttribute('href', 'https://alternative.me/crypto/fear-and-greed-index/');
        const block = link.closest('div.rounded-xl');
        expect(block).not.toBeNull();
        expect(block?.textContent).toContain('V7');
        expect(block?.textContent).toContain(ATRIBUCION);
        expect(container.textContent).toContain('no es Alternative.me ni está afiliado');
    });
    it('desfasado: la cifra sale con el aviso del backend', () => {
        view(data(fng({ estado: 'desfasado', aviso: 'Dato desfasado: el último dato publicado es del 1 de diciembre de 2026.' })));
        expect(screen.getByRole('status')).toHaveTextContent('Dato desfasado');
    });
    it('sin_datos y no_disponible: ninguna cifra y su aviso propio', () => {
        view(data(fng({ estado: 'sin_datos', valor: null, periodo: null, clasificacion: null })));
        expect(screen.queryByText(/V\d/)).toBeNull();
        expect(screen.getByText(t('calendar.macro.fngNoValue'))).toBeInTheDocument();
    });
    it('no_disponible', () => {
        view(data(fng({ estado: 'no_disponible', valor: null, periodo: null })));
        expect(screen.getByText(t('calendar.macro.fngUnavailable'))).toBeInTheDocument();
    });
    it('payload incoherente (cifra con estado sin_datos): nunca se pinta', () => {
        const { container } = view(data(fng({ estado: 'sin_datos', valor: 9 })));
        expect(container.textContent).not.toContain('V9');
    });
    it('estado ok pero sin valor: ni cifra ni dia suelto', () => {
        const { container } = view(data(fng({ valor: null })));
        expect(container.textContent).not.toContain('Dato del');
    });
    it('data null o sin indicadores: aviso sin cifras', () => {
        view(null);
        expect(screen.getByRole('status')).toHaveTextContent(t('calendar.macro.fngUnavailable'));
    });
});
