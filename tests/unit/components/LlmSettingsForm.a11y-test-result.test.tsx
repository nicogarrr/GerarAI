import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LlmSettings } from '@/lib/actions/llm-settings.actions';

const mocks = vi.hoisted(() => ({
    testLlmConnection: vi.fn(),
    saveLlmSettings: vi.fn(),
    showErrorToast: vi.fn(),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
}));
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    testLlmConnection: mocks.testLlmConnection,
    saveLlmSettings: mocks.saveLlmSettings,
}));
vi.mock('@/lib/toast', () => ({ showErrorToast: mocks.showErrorToast }));
vi.mock('sonner', () => ({ toast: { success: mocks.toastSuccess, error: mocks.toastError } }));
import LlmSettingsForm from '@/components/settings/LlmSettingsForm';

// Mismo fixture que tests/unit/components/LlmSettingsForm.byok.test.tsx.
const base: LlmSettings = {
    source: 'platform', status: 'platform', provider: 'opencode-go', model: 'model',
    base_url: 'https://example.com/v1', fallback_model: null, reasoning_effort: null,
    enabled: true, configured: true, api_key_configured: false, api_key_last4: null,
    key_version: null, billing_scope: 'platform', encryption_available: true,
    message: 'Usando el proveedor de GerarAI.',
    providers: [{ id: 'opencode-go', label: 'OpenCode Go', base_url: 'https://example.com/v1', default_model: 'model', requires_custom_url: false }],
};


const resultOf = (ok: boolean, message: string, status_code: number | null = null) => ({
    ok, status_code, provider: 'opencode-go', base_url: 'https://example.com/v1', model: 'model', message,
});

async function runTest() {
    const { container } = render(<LlmSettingsForm initial={base} />);
    fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'fixture-test-123' } });
    const button = screen.getByRole('button', { name: 'Probar conexión' });
    await waitFor(() => expect(button).not.toBeDisabled());
    fireEvent.click(button);
}

beforeEach(() => { for (const fn of Object.values(mocks)) fn.mockReset(); });

describe('LlmSettingsForm: resultado de la prueba accesible', () => {
    it('un fallo de la prueba se anuncia como alerta', async () => {
        mocks.testLlmConnection.mockResolvedValueOnce(resultOf(false, 'El proveedor respondio HTTP 401.', 401));
        await runTest();
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('HTTP 401');
        // Sufijo con el código, además del mensaje del proveedor.
        expect(alert.textContent).toMatch(/\(HTTP 401\)$/);
        expect(alert.className).toContain('text-ink-secondary');
    });

    it('una excepción en la prueba también es alerta, sin filtrar el error', async () => {
        mocks.testLlmConnection.mockRejectedValueOnce(new Error('boom sk-test-123'));
        await runTest();
        const alert = await screen.findByRole('alert');
        expect(alert.textContent).not.toContain('boom');
        expect(alert.textContent).not.toContain('sk-test-123');
    });

    it('una prueba correcta es estado cortés, no alerta', async () => {
        mocks.testLlmConnection.mockResolvedValueOnce(resultOf(true, 'Conexion correcta.', 200));
        await runTest();
        const status = await screen.findByRole('status');
        expect(status).toHaveTextContent('Conexión');
        expect(status.className).toContain('text-accent-ink');
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
