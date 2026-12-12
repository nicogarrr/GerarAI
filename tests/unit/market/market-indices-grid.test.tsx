import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

// getT/getFormat leen la cookie de locale via next/headers; sin cookie, «es».
vi.mock('next/headers', () => ({ cookies: async () => ({ get: () => undefined }), headers: async () => ({ get: () => null }) }));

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
        expect(container.querySelectorAll('span.text-gray-500')).toHaveLength(1);
        expect(container.querySelectorAll('span.text-good')).toHaveLength(1);
        expect(container.querySelectorAll('span.text-bad')).toHaveLength(1);
        expect(screen.getByText('0,00 %')).toBeInTheDocument();
        expect(screen.getByText('+0,01 %')).toBeInTheDocument();
        expect(screen.getByText('-0,01 %')).toBeInTheDocument();
    });

    it('variación rota (NaN): se declara N/D, nunca en verde', async () => {
        const { container } = await grid({ indices: [index('NAN', { changePercent: NaN })] });
        expect(screen.getByText('Variación N/D')).toBeInTheDocument();
        expect(container.querySelectorAll('span.text-gray-500')).toHaveLength(1);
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
        // Sesión y actualización, una sola línea para toda la tira
        // (priceAsOf 1764000000 = 24 nov 2025, 17:00 en Madrid).
        expect(screen.getAllByTestId('market-reference-session')).toHaveLength(1);
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('Sesión del 24 nov · Actualizado 24 nov, 17:00');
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
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('Sesión de referencia: 24 nov; otra sesión junto al nombre');
        // La serie vieja declara su día junto al nombre, sin hora huérfana.
        expect(screen.getByTestId('market-row-freshness')).toHaveTextContent('23 nov');
    });

    it('shows one English reference and treats an invalid timestamp as unknown', async () => {
        await grid({ locale: 'en', t: createTranslator('en'), indices: [index('SPX'),
            index('OLD', { priceAsOf: 1_763_913_600 }), index('UNKNOWN', { priceAsOf: Infinity })] });
        expect(screen.getAllByTestId('market-reference-session')).toHaveLength(1);
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent(/Reference session: .*other sessions by the name/);
        expect(screen.getByText('Date N/A')).toBeInTheDocument();
    });

    it('preserves the full date and clock across years without truncating the freshness row', async () => {
        await grid({ indices: [index('NEW', { priceAsOf: Date.UTC(2026, 0, 2, 16) / 1000 }),
            index('OLD', { priceAsOf: Date.UTC(2025, 11, 31, 16) / 1000 })] });
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('2026');
        const old = screen.getByTestId('market-reference-session').parentElement?.querySelectorAll('[data-testid="market-row-freshness"]')[0];
        expect(old).toHaveTextContent(/2025/);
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
        const values = [...container.querySelectorAll('li span.tabular-nums')].map((el) => el.textContent).filter((v) => v?.includes('US$') || v?.includes('ptos.'));
        expect(values).toContain('47.054,06 US$');
        expect(values).toContain('7.046,57 ptos.');
        for (const value of values) expect(value).not.toMatch(/[\u00a0\u202f]/);
    });

    it('tira compacta: sin monoespaciada, cifra y variación juntas, una sola actualización', async () => {
        const { container } = await grid({
            indices: [
                index('NDX', { price: 23587.96, changePercent: 1.09, sessionDate: '2026-12-11', priceAsOf: Date.UTC(2026, 11, 11, 21) / 1000 }),
                index('BTC-USD', { unit: 'usd', price: 47711.25, changePercent: 1.66, sessionDate: '2026-12-12', priceAsOf: Date.UTC(2026, 11, 12, 19, 9) / 1000 }),
            ],
        });
        expect(container.querySelector('.font-mono')).toBeNull();
        expect(screen.getByText('23.587,96 ptos.')).toBeInTheDocument();
        expect(screen.getByText('+1,09 %')).toBeInTheDocument();
        // BTC de otra sesión declara su día; la actualización va una vez, con
        // fecha y hora de Madrid (19:09 UTC = 20:09 CET).
        expect(screen.getByTestId('market-row-freshness')).toHaveTextContent('11 dic');
        expect(screen.getByTestId('market-reference-session')).toHaveTextContent('Actualizado 12 dic, 20:09');
        expect(screen.getAllByText(/Actualizado/)).toHaveLength(1);
    });
});
