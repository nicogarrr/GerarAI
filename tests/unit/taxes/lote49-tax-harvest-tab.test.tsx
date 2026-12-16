import { fireEvent, render, screen, waitFor, cleanup } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ getTaxHarvest: vi.fn() }));
vi.mock('@/lib/actions/taxes.actions', () => ({ getTaxHarvest: m.getTaxHarvest }));

import TaxHarvestTab from '@/components/taxes/TaxHarvestTab';

const HARVEST = {
    available: false,
    next_season: '2026-12-31',
    temporada: null,
    resumen: null,
    candidatos: [],
    sin_perdida_latente: [],
    sin_datos: [],
    metodo: null,
    fuentes: [],
};

beforeEach(() => {
    vi.clearAllMocks();
    m.getTaxHarvest.mockResolvedValue(HARVEST);
});
afterEach(cleanup);

describe('TaxHarvestTab (lote 49)', () => {
    it('arranca cargando (aria-busy) y pide el escaneo del año sin forzar', async () => {
        render(<TaxHarvestTab year={2026} />);
        expect(document.querySelector('[aria-busy="true"]')).toBeTruthy();
        expect(screen.getByText('Cargando cosecha fiscal…')).toBeTruthy();
        await waitFor(() => expect(m.getTaxHarvest).toHaveBeenCalledWith(2026, false));
        expect(await screen.findByText('Fuera de temporada')).toBeTruthy();
    });

    it('un fallo de carga muestra el aviso y Reintentar vuelve a pedirlo', async () => {
        m.getTaxHarvest.mockRejectedValueOnce(new Error('backend caido')).mockResolvedValueOnce(HARVEST);
        render(<TaxHarvestTab year={2026} />);
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(screen.getByText(/No se pudo cargar la cosecha fiscal/)).toBeTruthy();
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(m.getTaxHarvest).toHaveBeenCalledTimes(2));
        expect(m.getTaxHarvest).toHaveBeenLastCalledWith(2026, false);
        expect(await screen.findByText('Fuera de temporada')).toBeTruthy();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('«Calcular bajo demanda» fuerza el escaneo con force=true', async () => {
        render(<TaxHarvestTab year={2026} />);
        fireEvent.click(await screen.findByRole('button', { name: 'Calcular bajo demanda' }));
        await waitFor(() => expect(m.getTaxHarvest).toHaveBeenCalledWith(2026, true));
        expect(m.getTaxHarvest).toHaveBeenCalledTimes(2);
    });

    it('Reintentar conserva el escaneo bajo demanda cuando falla fuera de temporada', async () => {
        m.getTaxHarvest.mockResolvedValueOnce(HARVEST).mockRejectedValueOnce(new Error('backend caido'));
        render(<TaxHarvestTab year={2026} />);
        fireEvent.click(await screen.findByRole('button', { name: 'Calcular bajo demanda' }));
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(screen.getByText(/No se pudo cargar la cosecha fiscal/)).toBeTruthy();
        m.getTaxHarvest.mockResolvedValueOnce({ available: true, as_of: '2026-03-20' });
        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        await waitFor(() => expect(m.getTaxHarvest).toHaveBeenCalledTimes(3));
        expect(m.getTaxHarvest).toHaveBeenLastCalledWith(2026, true);
        expect(await screen.findByText(/Calculado bajo demanda/)).toBeTruthy();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('sin año no pide nada y queda en carga', () => {
        render(<TaxHarvestTab year={0} />);
        expect(screen.getByText('Cargando cosecha fiscal…')).toBeTruthy();
        expect(m.getTaxHarvest).not.toHaveBeenCalled();
    });
});
