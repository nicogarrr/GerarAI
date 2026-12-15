import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

const { push, refresh, getTaxHarvest } = vi.hoisted(() => ({
    push: vi.fn(),
    refresh: vi.fn(),
    getTaxHarvest: vi.fn(),
}));

vi.mock('next/navigation', () => ({ useRouter: () => ({ push, refresh }) }));
vi.mock('@/lib/actions/taxes.actions', () => ({
    regenerateTaxReport: vi.fn(),
    getTaxReport: vi.fn(),
    getTaxHoldings: vi.fn(),
    getTaxHarvest,
    previewTaxFiling: vi.fn(),
    getTaxAdvisorPack: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn() } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: vi.fn() }));
vi.mock('@/components/taxes/TaxHarvestView', () => ({
    default: (props: { harvest: { available?: boolean } | null; year: number; force: boolean; onForce?: () => void }) => (
        <div>
            cosecha:{props.harvest?.available === false ? 'sin-temporada' : 'datos'}:{props.year}:{props.force ? 'forzada' : 'normal'}
            <button type="button" onClick={props.onForce}>forzar</button>
        </div>
    ),
}));

import TaxesView from '@/components/taxes/TaxesView';

const currentYear = Number(
    new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid', year: 'numeric' }).format(new Date()),
);

function view(props: Partial<React.ComponentProps<typeof TaxesView>> = {}) {
    return render(
        <TaxesView
            initialHoldings={[]}
            initialReport={null}
            initialThresholds720={null}
            initialFile720={null}
            year={2025}
            {...props}
        />,
    );
}

function openTab(name: string) {
    fireEvent.mouseDown(screen.getByRole('tab', { name }), { button: 0 });
}

beforeEach(() => {
    vi.clearAllMocks();
    getTaxHarvest.mockResolvedValue({ available: false, next_season: '2026-11-01' });
});

describe('TaxesView pestañas', () => {
    it('muestra las 4 pestañas y arranca en Resumen y checklist', () => {
        view();
        expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual([
            'Resumen y checklist',
            'IRPF y operaciones',
            'Modelo 720',
            'Cosecha fiscal',
        ]);
        expect(screen.getByRole('tab', { name: 'Resumen y checklist' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByRole('heading', { name: 'Informe fiscal 2025' })).toBeVisible();
    });

    it('un enlace directo a IRPF abre esa pestaña y enseña operaciones y posiciones', () => {
        view({ initialTab: 'irpf' });
        expect(screen.getByRole('tab', { name: 'IRPF y operaciones' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByText(/N\/D: genera el informe fiscal/)).toBeVisible();
        expect(screen.getByRole('heading', { name: 'Posiciones fiscales' })).toBeVisible();
    });

    it('cambiar a Modelo 720 la selecciona y deja la pestaña en la URL', () => {
        const replaceState = vi.spyOn(window.history, 'replaceState');
        view();
        openTab('Modelo 720');
        expect(screen.getByRole('tab', { name: 'Modelo 720' })).toHaveAttribute('aria-selected', 'true');
        expect(screen.getByText(/bienes en el extranjero/)).toBeVisible();
        expect(replaceState).toHaveBeenCalled();
        const url = String(replaceState.mock.calls.at(-1)?.[2]);
        expect(url).toContain('tab=modelo720');
    });

    it('cambiar de ejercicio conserva la pestaña activa en la URL', () => {
        view();
        openTab('IRPF y operaciones');
        const select = screen.getByRole('combobox', { name: 'Ejercicio' }) as HTMLSelectElement;
        const otherYear = Array.from(select.options).find((option) => option.value !== '2025');
        expect(otherYear).toBeDefined();
        fireEvent.change(select, { target: { value: otherYear!.value } });
        expect(push).toHaveBeenCalledWith(`/taxes?year=${otherYear!.value}&tab=irpf`);
    });

    it('la cosecha no se pide hasta abrir su pestaña y se conserva al volver', async () => {
        view({ year: currentYear });
        expect(getTaxHarvest).not.toHaveBeenCalled();

        openTab('Cosecha fiscal');
        expect(await screen.findByText(/cosecha:sin-temporada/)).toBeInTheDocument();
        await waitFor(() => expect(getTaxHarvest).toHaveBeenCalledWith(currentYear, false));

        openTab('Resumen y checklist');
        openTab('Cosecha fiscal');
        await screen.findByText(/cosecha:sin-temporada/);
        expect(getTaxHarvest).toHaveBeenCalledTimes(1);
    });

    it('si la cosecha falla avisa y el reintento vuelve a pedirla', async () => {
        getTaxHarvest.mockRejectedValueOnce(new Error('boom'));
        view({ year: currentYear });
        openTab('Cosecha fiscal');
        expect(await screen.findByRole('alert')).toHaveTextContent('No se pudo cargar la cosecha fiscal');

        fireEvent.click(screen.getByRole('button', { name: 'Reintentar' }));
        expect(await screen.findByText(/cosecha:sin-temporada/)).toBeInTheDocument();
        expect(getTaxHarvest).toHaveBeenCalledTimes(2);
    });

    it('la cosecha fuera de temporada se puede recalcular bajo demanda sin salir', async () => {
        view({ year: currentYear });
        openTab('Cosecha fiscal');
        await screen.findByText(/cosecha:sin-temporada/);

        fireEvent.click(screen.getByRole('button', { name: 'forzar' }));
        expect(await screen.findByText(/cosecha:sin-temporada:\d+:forzada/)).toBeInTheDocument();
        expect(getTaxHarvest).toHaveBeenLastCalledWith(currentYear, true);
    });
});


it('no muestra ni pide la cosecha actual cuando se escoge otro ejercicio', async () => {
    const previousYear = currentYear - 1;
    view({ year: previousYear, initialTab: 'cosecha' });
    expect(await screen.findByText(/La cosecha fiscal solo se calcula para el ejercicio en curso/)).toBeVisible();
    expect(screen.getByText(new RegExp(`No hay simulación de cosecha para ${previousYear}`))).toBeVisible();
    expect(getTaxHarvest).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: `Ver ejercicio ${currentYear}` }));
    expect(push).toHaveBeenCalledWith(`/taxes?year=${currentYear}&tab=cosecha`);
});
