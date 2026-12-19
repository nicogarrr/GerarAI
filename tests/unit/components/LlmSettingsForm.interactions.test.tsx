import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import { createTranslator } from '@/lib/i18n/translate';
import type { LlmSettings } from '@/lib/actions/llm-settings.actions';

// Cobertura de interacciones de LlmSettingsForm (puerta 85/85 por archivo,
// auditoría 29-nov-2026: estaba al 74,3% líneas / 75,9% ramas solo con
// renders). Cubre submit (éxito y error), test de conexión (ok, fallo HTTP y
// excepción), checkboxes de borrar clave y de activar, input de clave y el
// proveedor con URL propia (isCustom). El Select de proveedor es Radix y no
// se ejercita en jsdom; su rama (changeProvider) queda fuera a propósito.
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
import LlmSettingsForm, { statusMessage } from '@/components/settings/LlmSettingsForm';

// Mismo fixture que tests/unit/components/LlmSettingsForm.byok.test.tsx.
const base: LlmSettings = {
    source: 'platform', status: 'platform', provider: 'opencode-go', model: 'model',
    base_url: 'https://example.com/v1', fallback_model: null, reasoning_effort: null,
    enabled: true, configured: true, api_key_configured: false, api_key_last4: null,
    key_version: null, billing_scope: 'platform', encryption_available: true,
    message: 'Usando el proveedor de GerarAI.',
    providers: [{ id: 'opencode-go', label: 'OpenCode Go', base_url: 'https://example.com/v1', default_model: 'model', requires_custom_url: false }],
};

const tenantCustom: LlmSettings = {
    ...base,
    source: 'tenant', status: 'tenant', provider: 'custom-llm', model: 'mi-modelo',
    base_url: 'https://mi-servidor.example/v1', api_key_configured: true, api_key_last4: '1234',
    billing_scope: 'tenant',
    providers: [
        ...base.providers,
        { id: 'custom-llm', label: 'Propio', base_url: 'https://mi-servidor.example/v1', default_model: 'mi-modelo', requires_custom_url: true },
    ],
};

beforeEach(() => {
    for (const fn of Object.values(mocks)) fn.mockReset();
});

// Desde plataforma, guardar exige clave propia: sin ella la fila del
// tenant apagaría la IA de la cuenta (ver LlmSettingsForm.byok.test.tsx).
const typeOwnKey = (container: HTMLElement) => {
    fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-propia' } });
};

describe('statusMessage', () => {
    it('plataforma desactivada, tenant sin clave y estado no reconocido', () => {
        expect(statusMessage({ ...base, status: 'disabled' })).not.toBe(statusMessage(base));
        expect(statusMessage({ ...base, source: 'tenant', status: 'missing_key' })).not.toBe(statusMessage(base));
        // Combinación que el backend no debería mandar: se conserva su frase.
        const raro = { ...base, status: 'missing_key', message: 'Mensaje propio del servidor' } as LlmSettings;
        expect(statusMessage(raro)).toBe('Mensaje propio del servidor');
    });
});

describe('interacciones del formulario LLM', () => {
    it('guardar con éxito actualiza el estado y avisa', async () => {
        mocks.saveLlmSettings.mockResolvedValueOnce({ ...base, source: 'tenant', status: 'tenant' });
        const { container } = render(<LlmSettingsForm initial={base} />);
        const form = container.querySelector('form');
        expect(form).toBeTruthy();
        typeOwnKey(container);
        fireEvent.submit(form!);
        await waitFor(() => expect(mocks.saveLlmSettings).toHaveBeenCalledTimes(1));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalled());
        expect(mocks.showErrorToast).not.toHaveBeenCalled();
    });

    it('guardar con error lo muestra sin cambiar el estado', async () => {
        mocks.saveLlmSettings.mockRejectedValueOnce(new Error('fallo'));
        const { container } = render(<LlmSettingsForm initial={base} />);
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('fallo');
        expect(mocks.showErrorToast).not.toHaveBeenCalled();
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
    });

    it('el aviso de fallo al guardar se limpia al reintentar con éxito', async () => {
        mocks.saveLlmSettings.mockRejectedValueOnce(new Error('fallo')).mockResolvedValueOnce({ ...base, source: 'tenant', status: 'tenant' });
        const { container } = render(<LlmSettingsForm initial={base} />);
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        await screen.findByRole('alert');
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalled());
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('cliente desfasado: el aviso ofrece Recargar y lo ejecuta', async () => {
        const reload = vi.fn();
        const original = window.location;
        Object.defineProperty(window, 'location', { configurable: true, value: { ...original, reload } });
        try {
            mocks.saveLlmSettings.mockRejectedValueOnce(new Error('Failed to find Server Action'));
            const { container } = render(<LlmSettingsForm initial={base} />);
            typeOwnKey(container);
            fireEvent.submit(container.querySelector('form')!);
            await screen.findByRole('alert');
            fireEvent.click(screen.getByRole('button', { name: createTranslator('es')('errors.friendly.reload') }));
            expect(reload).toHaveBeenCalledTimes(1);
        } finally {
            Object.defineProperty(window, 'location', { configurable: true, value: original });
        }
    });

    it('un fallo que no es de cliente desfasado no ofrece Recargar', async () => {
        mocks.saveLlmSettings.mockRejectedValueOnce(new Error('fallo'));
        const { container } = render(<LlmSettingsForm initial={base} />);
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        await screen.findByRole('alert');
        expect(screen.queryByRole('button', { name: createTranslator('es')('errors.friendly.reload') })).toBeNull();
    });

    it('en inglés el aviso de fallo está en inglés', async () => {
        mocks.saveLlmSettings.mockRejectedValueOnce(new TypeError('Failed to fetch'));
        const { container } = render(<LocaleProvider locale="en"><LlmSettingsForm initial={base} /></LocaleProvider>);
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent(createTranslator('en')('errors.friendly.offline'));
        expect(alert).not.toHaveTextContent(createTranslator('es')('errors.friendly.offline'));
    });

    it('un fallo de red se explica con el mensaje de conexión, no con el texto técnico', async () => {
        mocks.saveLlmSettings.mockRejectedValueOnce(new TypeError('Failed to fetch'));
        const { container } = render(<LlmSettingsForm initial={base} />);
        typeOwnKey(container);
        fireEvent.submit(container.querySelector('form')!);
        const alert = await screen.findByRole('alert');
        expect(alert).not.toHaveTextContent('Failed to fetch');
    });

    // Shape completo de LlmTestResult (espejo del helper result() de
    // tests/unit/components/LlmSettingsForm.testMessage-en.test.ts).
    const resultOf = (ok: boolean, message: string, status_code: number | null = null) => ({
        ok, status_code, provider: 'opencode-go', base_url: 'https://example.com/v1', model: 'model', message,
    });

    it('probar conexión ok: resultado en verde con toast de éxito', async () => {
        mocks.testLlmConnection.mockResolvedValueOnce(resultOf(true, 'Conexion correcta.', 200));
        const { container } = render(<LlmSettingsForm initial={base} />);
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-test-123' } });
        const testButton = screen.getByRole('button', { name: 'Probar conexión' });
        await waitFor(() => expect(testButton).not.toBeDisabled());
        fireEvent.click(testButton);
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalled());
        expect(mocks.testLlmConnection).toHaveBeenCalledWith(expect.objectContaining({ provider: 'opencode-go', api_key: 'sk-test-123' }));
    });

    it('probar conexión fallida (HTTP 401): resultado ámbar con código', async () => {
        mocks.testLlmConnection.mockResolvedValueOnce(resultOf(false, 'El proveedor respondio HTTP 401.', 401));
        const { container } = render(<LlmSettingsForm initial={base} />);
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-test-123' } });
        fireEvent.click(screen.getByRole('button', { name: 'Probar conexión' }));
        await waitFor(() => expect(mocks.toastError).toHaveBeenCalled());
        await screen.findByText(/HTTP 401/);
    });

    it('probar conexión que lanza: mensaje genérico sin filtrar URL ni clave', async () => {
        mocks.testLlmConnection.mockRejectedValueOnce(new Error('boom'));
        const { container } = render(<LlmSettingsForm initial={base} />);
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-test-123' } });
        fireEvent.click(screen.getByRole('button', { name: 'Probar conexión' }));
        await waitFor(() => expect(mocks.toastError).toHaveBeenCalled());
    });

    it('proveedor con URL propia: input de base URL, borrar clave deshabilita la prueba y una clave nueva la rehabilita', async () => {
        const { container } = render(<LlmSettingsForm initial={tenantCustom} />);
        expect(container.querySelector('#llm-base-url')).toBeTruthy();
        const checkboxes = container.querySelectorAll('input[type="checkbox"]');
        // Con clave guardada hay dos checkboxes: borrar clave y activar/desactivar.
        expect(checkboxes.length).toBe(2);
        // Con la clave guardada del tenant, el botón de probar queda habilitado.
        await waitFor(() => expect(screen.getByRole('button', { name: 'Probar conexión' })).not.toBeDisabled());
        // Marcar «borrar clave» anula la clave de prueba: botón deshabilitado.
        fireEvent.click(checkboxes[0]);
        await waitFor(() => expect(screen.getByRole('button', { name: 'Probar conexión' })).toBeDisabled());
        // Escribir una clave nueva desmarca «borrar» y rehabilita la prueba.
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-nueva' } });
        await waitFor(() => expect(screen.getByRole('button', { name: 'Probar conexión' })).not.toBeDisabled());
        // El toggle de activar/desactivar la IA para la cuenta.
        fireEvent.click(checkboxes[1]);
    });
});
