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
        await grid({
            indices: [
                index('PLANO', { changePercent: 0.004 }),
                index('SUBE', { changePercent: 0.005 }),
                index('BAJA', { changePercent: -0.005 }),
            ],
        });
        // La fecha de sesión también usa gris. Verificar el tono de cada
        // variación, no el número de elementos grises de toda la pantalla.
        const flat = screen.getByText('0,00 %');
        expect(flat).toHaveClass('text-gray-500');
        expect(flat).not.toHaveClass('text-good');
        expect(flat).not.toHaveClass('text-bad');
        const gain = screen.getByText('+0,01 %');
        expect(gain).toHaveClass('text-good');
        expect(gain).not.toHaveClass('text-bad');
        const loss = screen.getByText('-0,01 %');
        expect(loss).toHaveClass('text-bad');
        expect(loss).not.toHaveClass('text-good');
    });

    it('variación rota (NaN): se declara N/D, nunca en verde', async () => {
        await grid({ indices: [index('NAN', { changePercent: NaN })] });
        const missing = screen.getByText('Variación N/D');
        expect(missing).toHaveClass('text-gray-500');
        expect(missing).not.toHaveClass('text-good');
        expect(missing).not.toHaveClass('text-bad');
    });

    it('unidad: índice en puntos, cotización en su divisa; fecha discreta por fila y sin frases explicativas', async () => {
        await grid({
            indices: [
                index('SPX', { unit: 'index' }),
                index('ORO', { unit: 'usd', price: 2500 }),
                index('SINFECHA', { priceAsOf: null }),
            ],
        });
        expect(screen.getAllByText(/ptos\./)).toHaveLength(2);
        expect(screen.getByText(/2\.500,00/)).toBeInTheDocument();
        // Cada fila con fecha lleva la suya junto al nombre
        // (priceAsOf 1764000000 = 24 nov 2025 en zona de mercado) y la fila
        // sin fecha propia DECLARA la ausencia: nunca heredada ni en blanco.
        const fechas = screen.getAllByTestId('market-row-freshness');
        expect(fechas).toHaveLength(3);
        expect(fechas[0]).toHaveTextContent('24 nov');
        expect(fechas[1]).toHaveTextContent('24 nov');
        expect(fechas[2]).toHaveTextContent('Fecha no disponible');
        expect(fechas[2]).not.toHaveTextContent('24 nov');
        // Ruido fuera: ni línea de sesión/actualización ni explicaciones.
        expect(screen.queryByTestId('market-reference-session')).not.toBeInTheDocument();
        expect(screen.queryByText(/Sesión|Actualizado|vela diaria/)).not.toBeInTheDocument();
    });

    it('una cifra con vela de otro día muestra su fecha en ámbar y la de referencia en gris', async () => {
        await grid({
            indices: [
                index('SPX', { priceAsOf: 1_764_000_000 }),
                index('VIEJO', { priceAsOf: 1_763_913_600 }),
            ],
        });
        const fechas = screen.getAllByTestId('market-row-freshness');
        expect(fechas).toHaveLength(2);
        expect(fechas[0]).toHaveTextContent('24 nov');
        expect(fechas[0].className).toContain('text-gray-500');
        expect(fechas[1]).toHaveTextContent('23 nov');
        expect(fechas[1].className).toContain('text-gray-300');
        expect(screen.queryByText(/Sesión de referencia/)).not.toBeInTheDocument();
    });

    it('shows each row date in English and nothing for an invalid timestamp', async () => {
        await grid({ locale: 'en', t: createTranslator('en'), indices: [index('SPX'),
            index('OLD', { priceAsOf: 1_763_913_600 }), index('UNKNOWN', { priceAsOf: Infinity })] });
        // Same contract in English: a row without its own date declares the
        // absence instead of inventing or inheriting one.
        const stamps = screen.getAllByTestId('market-row-freshness');
        expect(stamps).toHaveLength(3);
        expect(stamps[2]).toHaveTextContent('Date not available');
        expect(screen.queryByText(/Reference session|Updated/)).not.toBeInTheDocument();
    });

    it('preserves the full date across years in each row', async () => {
        await grid({ indices: [index('NEW', { priceAsOf: Date.UTC(2026, 0, 2, 16) / 1000 }),
            index('OLD', { priceAsOf: Date.UTC(2025, 11, 31, 16) / 1000 })] });
        const fechas = screen.getAllByTestId('market-row-freshness');
        expect(fechas[0]).toHaveTextContent(/2026/);
        expect(fechas[1]).toHaveTextContent(/2025/);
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

    it('tira compacta: sin monoespaciada, cifra y variación juntas, fecha por fila sin ruido', async () => {
        const { container } = await grid({
            indices: [
                index('NDX', { price: 23587.96, changePercent: 1.09, sessionDate: '2026-12-11', priceAsOf: Date.UTC(2026, 11, 11, 21) / 1000 }),
                index('BTC-USD', { unit: 'usd', price: 47711.25, changePercent: 1.66, sessionDate: '2026-12-12', priceAsOf: Date.UTC(2026, 11, 12, 19, 9) / 1000 }),
            ],
        });
        expect(container.querySelector('.font-mono')).toBeNull();
        expect(screen.getByText('23.587,96 ptos.')).toBeInTheDocument();
        expect(screen.getByText('+1,09 %')).toBeInTheDocument();
        // Cada dato con su fecha: NDX 11 dic en ámbar (otra sesión), BTC 12 dic en gris.
        const fechas = screen.getAllByTestId('market-row-freshness');
        expect(fechas[0]).toHaveTextContent('11 dic');
        expect(fechas[0].className).toContain('text-gray-300');
        expect(fechas[1]).toHaveTextContent('12 dic');
        expect(fechas[1].className).toContain('text-gray-500');
        expect(screen.queryByText(/Actualizado|Sesión|vela diaria/)).not.toBeInTheDocument();
    });

});
