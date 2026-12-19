import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import DataProvidersForm from '@/components/settings/DataProvidersForm';
import type { DataProviderView } from '@/lib/actions/data-providers.actions';
import { LocaleProvider } from '@/lib/i18n/client';

const actions = vi.hoisted(() => ({
    save: vi.fn(),
    remove: vi.fn(),
    probe: vi.fn(),
}));

vi.mock('@/lib/actions/data-providers.actions', () => ({
    saveDataProviderKey: actions.save,
    deleteDataProviderKey: actions.remove,
    probeDataProviderKey: actions.probe,
}));

function view(provider_id: string, name: string, configured = false): DataProviderView {
    return {
        provider_id,
        name,
        auth_location: 'query',
        license_note: null,
        api_key_configured: configured,
        api_key_last4: configured ? 'wxyz' : null,
    };
}

const INITIAL: DataProviderView[] = [
    view('fred', 'FRED'),
    view('fmp', 'Financial Modeling Prep'),
    view('finnhub', 'Finnhub', true),
    view('alpha_vantage', 'Alpha Vantage'),
];

function renderForm() {
    return render(
        <LocaleProvider locale="es">
            <DataProvidersForm initial={INITIAL} />
        </LocaleProvider>,
    );
}

describe('DataProvidersForm', () => {
    beforeEach(() => {
        actions.save.mockReset();
        actions.remove.mockReset();
        actions.probe.mockReset();
    });

    it('distingue FRED para WACC de Alpha Vantage solo almacenada', () => {
        renderForm();
        expect(screen.getByText(/Guardada sin verificar ····wxyz/)).toBeInTheDocument();
        expect(screen.getByText(/ninguna consulta usa todavía la clave/)).toBeInTheDocument();
        expect(screen.getByText(/CSV público de FRED/)).toBeInTheDocument();
        expect(screen.getByText(/tipo libre de riesgo/)).toBeInTheDocument();
        expect(screen.getAllByRole('link', { name: 'Crear mi clave' })).toHaveLength(4);
    });

    it('revisa antes de guardar y envía cada clave por separado', async () => {
        actions.save.mockImplementation(async (id: string) =>
            view(id, INITIAL.find((p) => p.provider_id === id)?.name ?? id, true),
        );
        renderForm();
        fireEvent.change(screen.getByLabelText('Clave de FRED'), {
            target: { value: 'clave-fred-123456' },
        });
        fireEvent.change(screen.getByLabelText('Clave de Financial Modeling Prep'), {
            target: { value: 'clave-fmp-123456' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Revisar y guardar \(2\)/ }));
        expect(screen.getByText('Revisa antes de guardar')).toBeInTheDocument();
        expect(actions.save).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar estas claves' }));
        await waitFor(() => expect(actions.save).toHaveBeenCalledTimes(2));
        expect(actions.save).toHaveBeenCalledWith('fred', 'clave-fred-123456', undefined);
        expect(actions.save).toHaveBeenCalledWith('fmp', 'clave-fmp-123456', undefined);
        expect(await screen.findByText(/2 clave\(s\) guardada\(s\) sin verificar/)).toBeInTheDocument();
    });

    it('un fallo parcial deja esa clave pendiente y guarda la otra', async () => {
        actions.save.mockImplementation(async (id: string) => {
            if (id === 'fred') throw new Error('503');
            return view(id, INITIAL.find((p) => p.provider_id === id)?.name ?? id, true);
        });
        renderForm();
        fireEvent.change(screen.getByLabelText('Clave de FRED'), {
            target: { value: 'clave-fred-123456' },
        });
        fireEvent.change(screen.getByLabelText('Clave de Financial Modeling Prep'), {
            target: { value: 'clave-fmp-123456' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Revisar y guardar \(2\)/ }));
        fireEvent.click(screen.getByRole('button', { name: 'Guardar estas claves' }));
        expect(await screen.findByText(/quedan pendientes/)).toBeInTheDocument();
        expect(screen.getByLabelText('Clave de FRED')).toHaveValue('clave-fred-123456');
        expect(screen.getByLabelText('Clave de Financial Modeling Prep')).toHaveValue('');
    });

    it('importa pegando líneas en campo vacío y rechaza las ajenas', () => {
        renderForm();
        const fred = screen.getByLabelText('Clave de FRED');
        fireEvent.paste(fred, {
            clipboardData: {
                getData: () =>
                    'FMP_API_KEY=clave-fmp-123456\nDATABASE_URL=postgres://secreto\nFINNHUB_API_KEY=clave-fin-123456',
            },
        });
        expect(screen.getByLabelText('Clave de Financial Modeling Prep')).toHaveValue('clave-fmp-123456');
        expect(screen.getByLabelText('Clave de Finnhub')).toHaveValue('clave-fin-123456');
        expect(screen.getByText(/rechazada\(s\)/)).toBeInTheDocument();
        expect(document.body.textContent).not.toContain('postgres://secreto');
    });

    it('pegar una clave que encaja avanza al siguiente campo vacío', () => {
        renderForm();
        const fred = screen.getByLabelText('Clave de FRED');
        fireEvent.paste(fred, {
            clipboardData: { getData: () => 'clave-fred-123456' },
        });
        expect(fred).toHaveValue('clave-fred-123456');
        expect(document.activeElement).toBe(screen.getByLabelText('Clave de Financial Modeling Prep'));
    });

    it('sustituir avisa de que la anterior sigue viva en el proveedor', () => {
        renderForm();
        fireEvent.change(screen.getByLabelText('Clave de Finnhub'), {
            target: { value: 'clave-fin-nueva-123456' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Revisar y guardar \(1\)/ }));
        expect(screen.getByText(/seguirá viva en el proveedor hasta que la revoques/)).toBeInTheDocument();
        expect(actions.save).not.toHaveBeenCalled();
    });

    it('eliminar avisa de que no revoca en el proveedor', async () => {
        actions.remove.mockResolvedValue(view('finnhub', 'Finnhub'));
        renderForm();
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        expect(screen.getByText(/sigue existiendo en el proveedor/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }));
        expect(actions.remove).not.toHaveBeenCalled();
        expect(screen.queryByRole('button', { name: 'Confirmar eliminación' })).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Eliminar' }));
        fireEvent.click(screen.getByRole('button', { name: 'Confirmar eliminación' }));
        await waitFor(() => expect(actions.remove).toHaveBeenCalledWith('finnhub'));
    });

    it('Alpaca pide clave y secreto: con solo la clave no se puede guardar', async () => {
        actions.save.mockResolvedValue({
            ...view('alpaca', 'Alpaca (precios EE. UU. IEX/SIP)', true),
            requires_secret: true,
            api_secret_configured: true,
            api_secret_last4: 'sxyz',
        });
        render(
            <LocaleProvider locale="es">
                <DataProvidersForm
                    initial={[{ ...view('alpaca', 'Alpaca (precios EE. UU. IEX/SIP)'), requires_secret: true }]}
                />
            </LocaleProvider>,
        );
        fireEvent.change(screen.getByLabelText('Clave de Alpaca (precios EE. UU. IEX/SIP)'), {
            target: { value: 'PKALPACA123456' },
        });
        expect(screen.queryByRole('button', { name: /Revisar y guardar/ })).not.toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('Secreto de Alpaca (precios EE. UU. IEX/SIP)'), {
            target: { value: 'secreto-alpaca-123456' },
        });
        fireEvent.click(screen.getByRole('button', { name: /Revisar y guardar \(1\)/ }));
        fireEvent.click(screen.getByRole('button', { name: 'Guardar estas claves' }));
        await waitFor(() =>
            expect(actions.save).toHaveBeenCalledWith(
                'alpaca', 'PKALPACA123456', 'secreto-alpaca-123456',
            ),
        );
        expect(await screen.findByText(/secreto ····sxyz/)).toBeInTheDocument();
    });
});
