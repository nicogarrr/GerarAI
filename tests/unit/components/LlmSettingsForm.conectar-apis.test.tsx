import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { LlmSettings } from '@/lib/actions/llm-settings.actions';

const mocks = vi.hoisted(() => ({
    testLlmConnection: vi.fn(),
    saveLlmSettings: vi.fn(),
}));
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    testLlmConnection: mocks.testLlmConnection,
    saveLlmSettings: mocks.saveLlmSettings,
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import LlmSettingsForm from '@/components/settings/LlmSettingsForm';
import { LocaleProvider } from '@/lib/i18n/client';

const base: LlmSettings = {
    source: 'platform', status: 'platform', provider: 'opencode-go',
    model: 'deepseek-v4.1-flash', base_url: 'https://opencode.ai/inference/go/openai/v1',
    fallback_model: null, reasoning_effort: null, enabled: true, configured: true,
    api_key_configured: false, api_key_last4: null, key_version: null,
    billing_scope: 'platform', encryption_available: true,
    message: 'Usando el proveedor de GerarAI.',
    providers: [
        { id: 'opencode-go', label: 'OpenCode Go', base_url: 'https://opencode.ai/inference/go/openai/v1', default_model: 'deepseek-v4.1-flash', requires_custom_url: false },
        { id: 'openrouter', label: 'OpenRouter', base_url: 'https://openrouter.ai/api/v1', default_model: 'google/gemma-4-31b-it:free', requires_custom_url: false },
        { id: 'gemini', label: 'Google Gemini', base_url: 'https://generativelanguage.googleapis.com/v1beta/openai', default_model: 'gemini-3.5-flash-lite', requires_custom_url: false },
        { id: 'openai', label: 'OpenAI', base_url: 'https://api.openai.com/v1', default_model: 'gpt-4.1-mini', requires_custom_url: false },
        { id: 'anthropic', label: 'Claude (Anthropic)', base_url: 'https://api.anthropic.com/v1', default_model: 'claude-haiku-5-5', requires_custom_url: false },
        { id: 'groq', label: 'Groq', base_url: 'https://api.groq.com/openai/v1', default_model: 'openai/gpt-oss-120b', requires_custom_url: false },
        { id: 'custom', label: 'Otro compatible con OpenAI', base_url: '', default_model: '', requires_custom_url: true },
    ],
};

beforeEach(() => {
    mocks.testLlmConnection.mockReset();
    mocks.saveLlmSettings.mockReset();
});

describe('asistente «Conectar APIs»', () => {
    it('enlaza crear clave del proveedor y conectar OpenRouter', () => {
        render(<LlmSettingsForm initial={base} />);
        const create = screen.getByRole('link', { name: /Crear clave en OpenCode Go/ });
        expect(create).toHaveAttribute('href', 'https://opencode.ai/console');
        expect(create).toHaveAttribute('target', '_blank');
        expect(screen.getByRole('link', { name: 'Conectar OpenRouter' }))
            .toHaveAttribute('href', '/api/settings/llm/openrouter/start');
    });

    it.each([
        ['es', 'Clave API', 'Conectar OpenRouter', /prueba con ese proveedor sin guardarla/, /proveedor activo de tu cuenta.*modelo de respaldo y el nivel de razonamiento/],
        ['en', 'API key', 'Connect OpenRouter', /tests it with that provider without saving it/, /active provider.*fallback model and reasoning level/],
    ] as const)('explica las dos acciones antes de realizarlas (%s)', async (locale, keyLabel, linkLabel, keyHelp, linkHelp) => {
        render(<LocaleProvider locale={locale}><LlmSettingsForm initial={base} /></LocaleProvider>);
        expect(await screen.findByLabelText(keyLabel, { exact: true })).toHaveAccessibleDescription(keyHelp);
        const connect = screen.getByRole('link', { name: linkLabel });
        expect(connect).toHaveAccessibleDescription(linkHelp);
        const help = document.getElementById('llm-openrouter-help');
        expect(help?.compareDocumentPosition(connect)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
        expect(mocks.testLlmConnection).not.toHaveBeenCalled();
        expect(mocks.saveLlmSettings).not.toHaveBeenCalled();
    });

    it('no muestra la advertencia de conexión sin un enlace de conexión', () => {
        render(<LlmSettingsForm initial={base} storedOnly />);
        expect(screen.queryByRole('link', { name: 'Conectar OpenRouter' })).not.toBeInTheDocument();
        expect(document.getElementById('llm-openrouter-help')).toBeNull();
    });

    it('al pegar una clave de Groq cambia proveedor y modelo por defecto y la prueba sola', async () => {
        mocks.testLlmConnection.mockResolvedValue({
            ok: true, status_code: 200, provider: 'groq',
            base_url: 'https://api.groq.com/openai/v1', model: 'openai/gpt-oss-120b',
            message: 'Conexion correcta.',
        });
        render(<LlmSettingsForm initial={base} />);
        const keyInput = screen.getByLabelText(/^Clave API/);
        fireEvent.paste(keyInput, { clipboardData: { getData: () => 'gsk_clave-de-prueba' } });
        fireEvent.change(keyInput, { target: { value: 'gsk_clave-de-prueba' } });
        expect(screen.getByText('Clave de Groq detectada.')).toBeVisible();
        expect(screen.getByLabelText('Modelo', { exact: true })).toHaveValue('openai/gpt-oss-120b');
        expect(screen.getByRole('link', { name: /Crear clave en Groq/ }))
            .toHaveAttribute('href', 'https://console.groq.com/keys');
        await waitFor(() => expect(mocks.testLlmConnection).toHaveBeenCalledWith({
            provider: 'groq', model: 'openai/gpt-oss-120b', base_url: null,
            api_key: 'gsk_clave-de-prueba',
        }), { timeout: 3000 });
        expect(mocks.saveLlmSettings).not.toHaveBeenCalled();
    });

    it('no pisa un modelo elegido a mano al detectar otro proveedor', () => {
        render(<LlmSettingsForm initial={{ ...base, model: 'mi-modelo' }} />);
        fireEvent.change(screen.getByLabelText(/^Clave API/), { target: { value: 'sk-proj-abc' } });
        expect(screen.getByText('Clave de OpenAI detectada.')).toBeVisible();
        expect(screen.getByLabelText('Modelo', { exact: true })).toHaveValue('mi-modelo');
    });

    it('sk- genérico no cambia el proveedor y avisa de la ambigüedad', () => {
        render(<LlmSettingsForm initial={base} />);
        fireEvent.change(screen.getByLabelText(/^Clave API/), { target: { value: 'sk-abc123' } });
        expect(screen.getByText(/puede ser de varios proveedores/)).toBeVisible();
        expect(screen.getByLabelText('Modelo', { exact: true })).toHaveValue('deepseek-v4.1-flash');
    });

    it('clave admin de Anthropic: aviso y guardar/probar deshabilitados', () => {
        render(<LlmSettingsForm initial={base} />);
        fireEvent.change(screen.getByLabelText(/^Clave API/), { target: { value: 'sk-ant-admin01-abc' } });
        expect(screen.getByRole('alert')).toHaveTextContent(/administración de Anthropic/);
        expect(screen.getByRole('button', { name: 'Guardar' })).toBeDisabled();
        expect(screen.getByRole('button', { name: 'Probar conexión' })).toBeDisabled();
    });
});
