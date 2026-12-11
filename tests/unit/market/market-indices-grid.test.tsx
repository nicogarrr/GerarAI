import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// getT/getFormat leen la cookie de locale via next/headers; sin cookie, «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }) }));

import { MarketIndicesGrid } from '@/components/market/MarketIndicesGrid';
import { getFormat, getT } from '@/lib/i18n/server';
import { createTranslator } from '@/lib/i18n/translate';
import type { MarketIndex } from '@/lib/actions/market.actions';

const index = (symbol: string, over: Partial<MarketIndex> = {}): MarketIndex => ({
    symbol,
    name: symbol,
    price: 100,
    change: 1,
    changePercent: 1,
    unit: 'index',
    priceAsOf: 1_764_000_000,
    ...over,
});

async function grid(over: Partial<Parameters<typeof MarketIndicesGrid>[0]> = {}) {
    const t = await getT();
    const fmt = await getFormat();
    return render(<MarketIndicesGrid indices={[index('SPX')]} error={null} t={t} fmt={fmt} locale="es" {...over} />);
}

describe('MarketIndicesGrid', () => {
    it('error: aviso con la etiqueta de la pantalla que la usa', async () => {
        await grid({ error: new Error('boom'), unavailableLabel: 'Índices no disponibles ahora' });
        expect(screen.getByText('Índices no disponibles ahora')).toBeInTheDocument();
        expect(screen.queryByRole('list')).not.toBeInTheDocument();
    });

    it('sin filas válidas (precio ausente o no positivo): aviso de vacío', async () => {
        await grid({ indices: [index('ROTO', { price: NaN }), index('CERO', { price: 0 })], emptyLabel: 'Sin índices que pintar' });
        expect(screen.getByText('Sin índices que pintar')).toBeInTheDocument();
        expect(screen.queryByRole('list')).not.toBeInTheDocument();
    });

    it('tono por regla redondeada: lo que se ve «0,00 %» va neutro', async () => {
        const { container } = await grid({
            indices: [
                index('PLANO', { changePercent: 0.004 }),
                index('SUBE', { changePercent: 0.005 }),
                index('BAJA', { changePercent: -0.005 }),
            ],
        });
        // La celda de variación es la única p.font-mono con tono (la sesión no es font-mono).
        expect(container.querySelectorAll('p.font-mono.text-gray-500')).toHaveLength(1);
        expect(container.querySelectorAll('p.font-mono.text-good')).toHaveLength(1);
        expect(container.querySelectorAll('p.font-mono.text-bad')).toHaveLength(1);
        expect(screen.getByText('0,00 %')).toBeInTheDocument();
        expect(screen.getByText('+0,01 %')).toBeInTheDocument();
        expect(screen.getByText('-0,01 %')).toBeInTheDocument();
    });

    it('variación rota (NaN): se declara N/D, nunca en verde', async () => {
        const { container } = await grid({ indices: [index('NAN', { changePercent: NaN })] });
        expect(screen.getByText('Variación N/D')).toBeInTheDocument();
        expect(container.querySelectorAll('p.font-mono.text-gray-500')).toHaveLength(1);
    });

    it('unidad: índice en puntos, cotización en su divisa; sin fecha, se declara', async () => {
        await grid({
            indices: [
                index('SPX', { unit: 'index' }),
                index('ORO', { unit: 'usd', price: 2500 }),
                index('SINFECHA', { priceAsOf: null }),
            ],
        });
        expect(screen.getAllByText(/ptos\./)).toHaveLength(2);
        expect(screen.getByText(/2\.500,00/)).toBeInTheDocument();
        expect(screen.getByText('Fecha N/D')).toBeInTheDocument();
        // La fecha de sesión es UNA para la
        // rejilla (cabecera) y cada cifra lleva su hora (priceAsOf 1764000000
        // = 24 nov 2025, 11:00 en la zona de mercado).
        expect(screen.getAllByText(/Sesión del /)).toHaveLength(1);
        expect(screen.getByText('Sesión del 24 nov')).toBeInTheDocument();
        expect(screen.getAllByText('Actualizado 11:00')).toHaveLength(2);
    });

    it('una cifra con vela de otro día muestra su propia fecha y hora', async () => {
        await grid({
            indices: [
                index('SPX', { priceAsOf: 1_764_000_000 }),
                // Vela anterior (23 nov, 11:00): no hereda la fecha de sesión
                // del 24 nov; su frescura es su propio día y hora.
                index('VIEJO', { priceAsOf: 1_763_913_600 }),
            ],
        });
        expect(screen.getAllByTestId('market-reference-session')).toHaveLength(1);
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('Sesión de referencia: 24 nov. Las tarjetas de otras sesiones');
        expect(screen.getByText('Actualizado 11:00')).toBeInTheDocument();
        expect(screen.getByText('Sesión del 23 nov · 11:00')).toBeInTheDocument();
    });

    it('shows one English reference and treats an invalid timestamp as unknown', async () => {
        await grid({ locale: 'en', t: createTranslator('en'), indices: [index('SPX'),
            index('OLD', { priceAsOf: 1_763_913_600 }), index('UNKNOWN', { priceAsOf: Infinity })] });
        expect(screen.getAllByTestId('market-reference-session')).toHaveLength(1);
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent(/Reference session: .*Cards from other sessions/);
        expect(screen.getByText('Date N/A')).toBeInTheDocument();
    });

    it('preserves the full date and clock across years without truncating the freshness row', async () => {
        await grid({ indices: [index('NEW', { priceAsOf: Date.UTC(2026, 0, 2, 16) / 1000 }),
            index('OLD', { priceAsOf: Date.UTC(2025, 11, 31, 16) / 1000 })] });
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('2026');
        const old = screen.getByTestId('market-reference-session').parentElement?.querySelectorAll('[data-testid="market-row-freshness"]')[1];
        expect(old).toHaveTextContent(/2025.*11:00/);
        expect(old).toHaveClass('break-words');
        expect(old).not.toHaveClass('truncate');
    });

    it('la cifra y la unidad van con espacio normal, siempre (sin espacio duro pegado)', async () => {
        // Intl es-ES separa la divisa con un espacio duro («47.054,06 US$») y
        // en la captura real se leía pegado («47.054,06US$»),
        // mientras los puntos ya llevaban espacio normal («7.046,57 ptos.»).
        // textContent, sin normalizar: el normalizador de Testing Library
        // convertiría el espacio duro en normal y el test no discriminaría.
        const { container } = await grid({
            indices: [
                index('BTC-USD', { unit: 'usd', price: 47054.06 }),
                index('SPX', { unit: 'index', price: 7046.57 }),
            ],
        });
        const values = [...container.querySelectorAll('p.font-mono.text-base')].map((el) => el.textContent);
        expect(values).toContain('47.054,06 US$');
        expect(values).toContain('7.046,57 ptos.');
        for (const value of values) expect(value).not.toMatch(/[\u00a0\u202f]/);
    });

    it('el valor cabe en móvil: baja a text-sm solo en <sm y conserva truncate de guarda', async () => {
        const { container } = await grid({ indices: [index('NDX', { price: 24689.01 })] });
        // A 375px la tarjeta útil mide ~136px y «24.689,01 ptos.» a 16px son ~138px
        // (la Nasdaq quedaba «24.689,01 pto…», medido en prod el 3 dic 2026).
        const value = container.querySelector('p.font-mono.text-base');
        expect(value).not.toBeNull();
        expect(value!.className).toContain('max-sm:text-sm');
        expect(value!.className).toContain('truncate');
        // En /discover la tarjeta útil mide ~115px (surface-card con p-5): solo
        // text-sm no bastaba (121px medido); gap y px también bajan en <sm.
        expect(container.querySelector('ul')!.className).toContain('max-sm:gap-2');
        expect(container.querySelector('li')!.className).toContain('max-sm:px-2');
    });
});
