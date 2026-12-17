import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
const save = vi.hoisted(() => vi.fn());
const toastSuccess = vi.hoisted(() => vi.fn());
const showError = vi.hoisted(() => vi.fn());
vi.mock('@/lib/actions/dca-settings.actions', () => ({ saveDcaAlertSettings: save }));
vi.mock('sonner', () => ({ toast: { success: toastSuccess } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: showError }));
import DcaAlertsForm from '@/components/settings/DcaAlertsForm';
const initial = { configured: false, up_min_level: 3, down_max_level: 1, legacy_override_count: 2, legacy_min_level: 2, alerts_enabled: true, trims_enabled: false };

describe('global DCA directional settings', () => {
    it('shows effective defaults, explains thresholds and legacy overrides', () => {
        render(<DcaAlertsForm initial={initial} />);
        expect(screen.getByLabelText('Al subir, avisar desde')).toHaveValue('3');
        expect(screen.getByLabelText('Al bajar, avisar hasta')).toHaveValue('1');
        // Las explicaciones viven en la (i) del Panel de la pagina, no
        // como parrafos entre los controles del formulario.
        expect(screen.queryByText(/No cambia el veredicto ni realiza órdenes/)).not.toBeInTheDocument();
        expect(screen.queryByText(/no existe un programador de aportaciones periódicas/)).not.toBeInTheDocument();
        // Una sola verdad (A12 en vivo): la frase «Se aplican sin guardar»
        // contradecía al botón Guardar (el éxito solo llega tras persistir)
        // y el ejemplo repetía la regla casi literal: ninguno se pinta ya.
        expect(screen.queryByText(/Se aplican sin guardar/)).not.toBeInTheDocument();
        expect(screen.queryByText(/Ejemplo: con subida desde 3X/)).not.toBeInTheDocument();
        expect(screen.getByText(/Tienes 2 ajustes antiguos por empresa: se conservan, pero ya no se aplican/)).toBeInTheDocument();
    });
    it('saves independent thresholds, reports success only after persistence', async () => {
        save.mockResolvedValue({ ...initial, configured: true, up_min_level: 4, down_max_level: 0 });
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.change(screen.getByLabelText('Al subir, avisar desde'), { target: { value: '4' } });
        fireEvent.change(screen.getByLabelText('Al bajar, avisar hasta'), { target: { value: '0' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await waitFor(() => expect(save).toHaveBeenCalledWith(4, 0));
        // Exito via toast, como el resto de formularios de Ajustes.
        await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('Avisos por niveles (DCA) guardados para todas tus empresas. Los ajustes antiguos por empresa se conservan sin efecto.'));
        expect(screen.getByText(/Valores activos: subida desde 4X; bajada desactivada/)).toBeInTheDocument();
    });
    it('does not claim success when backend fails and keeps saved values', async () => {
        save.mockRejectedValue(new Error('Fallo'));
        render(<DcaAlertsForm initial={{ ...initial, alerts_enabled: false }} />);
        fireEvent.change(screen.getByLabelText('Al subir, avisar desde'), { target: { value: '4' } });
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('Fallo');
        expect(showError).not.toHaveBeenCalled();
        expect(toastSuccess).not.toHaveBeenCalled();
        expect(screen.getByText(/Valores activos: subida desde 3X/)).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('desactivados en el servidor');
    });
    it.each([['Al subir, avisar desde', '4'], ['Al bajar, avisar hasta', '0']])('backend failure: alert clears when %s changes', async (label, value) => {
        save.mockRejectedValue(new Error('Fallo'));
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await screen.findByRole('alert');
        fireEvent.change(screen.getByLabelText(label), { target: { value } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    it('backend failure: persistent alert takes focus and clears on change', async () => {
        save.mockRejectedValue(new Error('Fallo'));
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveAttribute('tabindex', '-1');
        expect(document.activeElement).toBe(alert);
        fireEvent.change(screen.getByLabelText('Al subir, avisar desde'), { target: { value: '4' } });
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    it.each([['Failed to fetch'], ['Failed to find Server Action']])('actionable failure (%s): alert plus one toast with retry', async (message) => {
        save.mockRejectedValueOnce(new Error(message)).mockResolvedValueOnce({ ...initial, configured: true });
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await screen.findByRole('alert');
        await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
        const retry = showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        await waitFor(() => expect(toastSuccess).toHaveBeenCalled());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    });
    it('retry saves the current thresholds, not the ones from the failed render', async () => {
        save.mockRejectedValueOnce(new Error('Failed to fetch')).mockResolvedValue({ ...initial, configured: true });
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await screen.findByRole('alert');
        await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
        fireEvent.change(screen.getByLabelText('Al subir, avisar desde'), { target: { value: '4' } });
        const retry = showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
        expect(save).toHaveBeenNthCalledWith(2, 4, 1);
    });
    it('retry during a pending save does not double-submit', async () => {
        let resolveSecond!: (v: unknown) => void;
        save.mockRejectedValueOnce(new Error('Failed to fetch')).mockReturnValueOnce(new Promise((r) => { resolveSecond = r; }));
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await screen.findByRole('alert');
        await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await waitFor(() => expect(save).toHaveBeenCalledTimes(2));
        const retry = showError.mock.calls[0][1].onRetry as () => void;
        await retry();
        expect(save).toHaveBeenCalledTimes(2);
        resolveSecond({ ...initial, configured: true });
    });
    it('duplicate exception (informative cause): alert plus one toast', async () => {
        save.mockRejectedValue(new Error('Alert already exists'));
        render(<DcaAlertsForm initial={initial} />);
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await screen.findByRole('alert');
        await waitFor(() => expect(showError).toHaveBeenCalledTimes(1));
    });
    it('without legacy overrides it does not talk about «(0)» of them', async () => {
        save.mockResolvedValue({ ...initial, legacy_override_count: 0, configured: true });
        render(<DcaAlertsForm initial={{ ...initial, legacy_override_count: 0 }} />);
        expect(screen.queryByText(/ajustes? antiguos? por empresa/)).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: 'Guardar avisos por niveles (DCA)' }));
        await waitFor(() => expect(toastSuccess).toHaveBeenCalledWith('Avisos por niveles (DCA) guardados para todas tus empresas.'));
    });
});

// /settings monta 4 forms en una página (3-dic-2026, prod 375px): IBKR e IA
// ya tenían nombre accesible (settings.ibkr/llm.formAria); Avisos por niveles (DCA) y
// Datos fiscales no, y un lector de pantalla los anunciaba como «formulario»
// indistinguibles. WCAG: landmarks/formularios repetidos necesitan nombre.

describe('nombre accesible del formulario', () => {
    it('el form de Avisos por niveles (DCA) se anuncia con su nombre', () => {
        render(<DcaAlertsForm initial={initial} />);
        expect(screen.getByRole('form', { name: 'Avisos por niveles (DCA)' })).toBeInTheDocument();
    });
});
