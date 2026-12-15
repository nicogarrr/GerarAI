import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/i18n/client', () => ({ useT: () => (key: string) => key }));

import { InfoTip } from '@/components/ui/info-tip';

// #8469 (declutter deliberado): la advertencia «No es el filtro de calidad»
// vive tras la (i). El guard exige que al activarla se muestre COMPLETA.
const FULL_WARNING =
    'Estrategia Deep value: descuento a valor en libros y dividendo. No es el filtro de calidad ProPicks: acepta apalancamiento y ciclicidad que el embudo rechaza.';

describe('InfoTip: la (i) muestra la advertencia completa', () => {
    it('oculta en reposo, completa al activar', async () => {
        render(<InfoTip label="Estrategia Deep value"><p>{FULL_WARNING}</p></InfoTip>);
        expect(screen.queryByText(/No es el filtro de calidad/)).toBeNull();
        fireEvent.click(screen.getByRole('button'));
        expect(await screen.findByText(FULL_WARNING)).toBeTruthy();
    });
});
