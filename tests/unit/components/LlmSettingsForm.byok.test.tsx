import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { beforeAll, describe, expect, it, vi } from 'vitest';
import type { LlmSettings } from '@/lib/actions/llm-settings.actions';
vi.mock('@/lib/actions/llm-settings.actions', () => ({
    testLlmConnection: vi.fn(),
    saveLlmSettings: vi.fn(),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
import LlmSettingsForm from '@/components/settings/LlmSettingsForm';
import { saveLlmSettings } from '@/lib/actions/llm-settings.actions';

const base: LlmSettings = {
    source: 'platform', status: 'platform', provider: 'opencode-go', model: 'model',
    base_url: 'https://example.com/v1', fallback_model: null, reasoning_effort: null,
    enabled: true, configured: true, api_key_configured: false, api_key_last4: null,
    key_version: null, billing_scope: 'platform', encryption_available: true,
    message: 'Usando el proveedor de GerarAI.',
    providers: [{ id: 'opencode-go', label: 'OpenCode Go', base_url: 'https://example.com/v1', default_model: 'model', requires_custom_url: false }],
};

// Calentamiento del primer render; rojo de 5000 ms visto una vez en la suite
// completa, causa no reproducida.
beforeAll(() => {
    render(<LlmSettingsForm initial={base} />);
    cleanup();
});

// Orden de Nico (31-oct): un usuario nuevo debe ver claro que la IA funciona
// con SU clave y SU modelo, y que GerarAI no asume ese coste.
describe('aviso «tu IA, tu clave»', () => {
    it('sin clave propia explica que la clave y el coste son del usuario', () => {
        render(<LlmSettingsForm initial={base} />);
        expect(screen.getByText(/Tu IA, tu clave/)).toBeVisible();
        expect(screen.getByText(/GerarAI no asume tu consumo/)).toBeVisible();
    });
    it('con clave propia guardada el aviso desaparece', () => {
        render(<LlmSettingsForm initial={{ ...base, source: 'tenant', status: 'tenant', api_key_configured: true, billing_scope: 'tenant' }} />);
        expect(screen.queryByText(/Tu IA, tu clave/)).not.toBeInTheDocument();
    });
});

// Guardar crea la fila del tenant y con fila la plataforma ya no pone su
// clave: guardar desde plataforma sin clave dejaba la IA apagada en
// missing_key sin camino de vuelta, aunque se desmarcara «usar esta
// configuración».
describe('guardar sin clave no apaga la IA de la cuenta', () => {
    it('desde plataforma, Guardar exige clave y teclearla lo habilita', () => {
        const { container } = render(<LlmSettingsForm initial={base} />);
        const save = screen.getByRole('button', { name: 'Guardar' });
        expect(save).toBeDisabled();
        expect(screen.getByText(/Introduce tu clave API para guardar/)).toBeVisible();
        fireEvent.submit(container.querySelector('form')!);
        expect(saveLlmSettings).not.toHaveBeenCalled();
        // Desmarcar «usar esta configuración» no salva: la fila se crearía
        // igual y la plataforma dejaría de poner su clave.
        fireEvent.click(screen.getByRole('checkbox', { name: /Usar esta configuración/ }));
        expect(save).toBeDisabled();
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-propia' } });
        expect(save).toBeEnabled();
        expect(screen.queryByText(/Introduce tu clave API para guardar/)).not.toBeInTheDocument();
    });

    it('borrar la clave guardada desactiva la IA propia y una clave nueva la reactiva', () => {
        const { container } = render(
            <LlmSettingsForm initial={{ ...base, source: 'tenant', status: 'tenant', api_key_configured: true, api_key_last4: '1234', billing_scope: 'tenant' }} />,
        );
        const useOwn = screen.getByRole('checkbox', { name: /Usar esta configuración/ });
        expect(useOwn).toBeChecked();
        fireEvent.click(screen.getByRole('checkbox', { name: /Borrar la clave guardada/ }));
        expect(useOwn).not.toBeChecked();
        expect(screen.getByRole('button', { name: 'Guardar' })).toBeEnabled();
        fireEvent.change(container.querySelector('#llm-api-key')!, { target: { value: 'sk-nueva' } });
        expect(useOwn).toBeChecked();
        expect(screen.getByRole('button', { name: 'Guardar' })).toBeEnabled();
    });
});
