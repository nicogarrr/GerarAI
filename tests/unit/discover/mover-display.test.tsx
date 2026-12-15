import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';

import { MoverName } from '@/components/discover/MoverName';
import { ExperienceModeProvider } from '@/components/ui/experience-mode';
import { moverDisplayName } from '@/lib/market/mover-display';

// Nico (15-dic-2026): «Explorar igual» y «tickers sin nombre» en Simple.
// La hoja cliente lee el nivel del provider del layout: sin lecturas nuevas
// en el servidor, la página y los bloques no cambian de composición.
describe('moverDisplayName', () => {
    it('nombre publicable: se destaca', () => {
        expect(moverDisplayName('NVIDIA', 'NVDA')).toBe('NVIDIA');
        expect(moverDisplayName('Amazon.com, Inc.', 'AMZN')).toBe('Amazon.com, Inc.');
        expect(moverDisplayName('Grupo Financiero Galicia', 'GGAL')).toBe('Grupo Financiero Galicia');
    });

    it('sin nombre, placeholder o nombre roto: null (fila como antes)', () => {
        expect(moverDisplayName(null, 'NVDA')).toBeNull();
        expect(moverDisplayName('', 'NVDA')).toBeNull();
        expect(moverDisplayName('NVDA', 'NVDA')).toBeNull();
        expect(moverDisplayName('CSL default.aspx.', 'CSL')).toBeNull();
        expect(moverDisplayName(42 as unknown, 'CSL')).toBeNull();
    });
});

describe('MoverName: Simple destaca la empresa, Intermedio no cambia', () => {
    it('Simple: enlace principal es el nombre, ticker debajo, destino intacto', () => {
        render(
            <ExperienceModeProvider mode="principiante">
                <MoverName name="NVIDIA" ticker="NVDA" />
            </ExperienceModeProvider>,
        );
        const link = screen.getByRole('link', { name: 'NVIDIA' });
        expect(link).toHaveAttribute('href', '/research/NVDA');
        expect(screen.getByText('NVDA')).toBeTruthy();
    });

    it('Intermedio: enlace principal es el ticker, nombre debajo', () => {
        render(
            <ExperienceModeProvider mode="intermedio">
                <MoverName name="NVIDIA" ticker="NVDA" />
            </ExperienceModeProvider>,
        );
        const link = screen.getByRole('link', { name: 'NVDA' });
        expect(link).toHaveAttribute('href', '/research/NVDA');
        expect(screen.getByText('NVIDIA')).toBeTruthy();
    });

    it('sin nombre sano, Simple es idéntico a Intermedio: solo el ticker', () => {
        render(
            <ExperienceModeProvider mode="principiante">
                <MoverName name="CSL default.aspx." ticker="CSL" />
            </ExperienceModeProvider>,
        );
        expect(screen.getByRole('link', { name: 'CSL' })).toBeTruthy();
        expect(screen.queryByText(/default\.aspx/)).toBeNull();
    });

    it('Intermedio con nombre roto: no se publica el placeholder del master', () => {
        render(
            <ExperienceModeProvider mode="intermedio">
                <MoverName name="CSL default.aspx." ticker="CSL" />
            </ExperienceModeProvider>,
        );
        expect(screen.getByRole('link', { name: 'CSL' })).toBeTruthy();
        expect(screen.queryByText(/default\.aspx/)).toBeNull();
    });
});
