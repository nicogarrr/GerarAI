import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), showError: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: m.error } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));

import { MutationForm } from '@/components/forms/MutationForm';
import { isThesisSection, readHomeSection } from '@/lib/home/read-section';
import { sectionErrorKey } from '@/lib/section-error';
import { AppError, RateLimitError, classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';

/**
 * Criterio P0 (PDF de Nicolás): un 429 es recuperable sin perder la pantalla
 * ni los datos introducidos. Antes classifyError lo dejaba en 'unknown':
 * sin toast accionable en formularios y con el genérico «reintenta en unos
 * segundos» en las secciones de Inicio, que invita a martillear el límite.
 */
describe('429 recuperable: clasificación y mensaje', () => {
    it('AppError 429 y RateLimitError son rate_limited, no offline ni unknown', () => {
        expect(classifyError(new AppError('x', 'RESEARCH_API_ERROR', 429))).toBe('rate_limited');
        expect(classifyError(new RateLimitError())).toBe('rate_limited');
        expect(classifyError(new AppError('x', 'RESEARCH_API_ERROR', 502))).toBe('offline');
    });

    it('tras la frontera de una server action solo queda el mensaje: también clasifica', () => {
        expect(classifyError(new Error('Research engine unavailable for /api/x (429)'))).toBe('rate_limited');
        expect(classifyError(new Error('Too many requests'))).toBe('rate_limited');
        expect(classifyError(new Error('Demasiadas peticiones'))).toBe('rate_limited');
        // Un número que contiene 429 sin ser el estado no dispara la causa.
        expect(classifyError(new Error('precio 1429,50'))).toBe('unknown');
    });

    it('el mensaje dice esperar y reintentar, no «sin conexión»', () => {
        const msg = getFriendlyErrorMessage(new RateLimitError());
        expect(msg).toMatch(/demasiadas peticiones/i);
        expect(msg).not.toMatch(/conexión|motor/i);
    });

    it('sectionErrorKey distingue el 429 del genérico', () => {
        expect(sectionErrorKey(new Error('429'))).toBe('ui.sectionError.rateLimit');
        expect(sectionErrorKey(new Error('500'))).toBe('ui.sectionError.server');
    });
});

describe('429 en una sección de Inicio', () => {
    afterEach(() => vi.unstubAllGlobals());

    it('devuelve la clave rateLimit y el fallback (la caché visible no se pisa)', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ data: null, error: 'x' }, { status: 429 })));
        const fallback = { tickers: null };
        await expect(
            readHomeSection('/api/home/thesis', isThesisSection, fallback, new AbortController().signal),
        ).resolves.toEqual({ data: fallback, error: 'ui.sectionError.rateLimit' });
    });
});

describe('429 en un formulario: datos intactos y reintento ofrecido', () => {
    beforeEach(() => vi.clearAllMocks());

    it('conserva lo tecleado, avisa inline y ofrece toast con reintento', async () => {
        const action = vi.fn(async () => { throw new Error('Too many requests (429)'); });
        render(
            <MutationForm action={action} successMessage="Guardado">
                <input name="titulo" defaultValue="" aria-label="Título" />
                <button type="submit">Enviar</button>
            </MutationForm>,
        );
        fireEvent.change(screen.getByLabelText('Título'), { target: { value: 'Mi tesis de prueba' } });
        fireEvent.click(screen.getByRole('button', { name: 'Enviar' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent(/demasiadas peticiones/i));
        // Ni pantalla perdida ni datos borrados.
        expect(screen.getByLabelText('Título')).toHaveValue('Mi tesis de prueba');
        expect(m.success).not.toHaveBeenCalled();
        // Toast accionable con onRetry sobre los mismos datos.
        expect(m.showError).toHaveBeenCalledOnce();
        const [, options] = m.showError.mock.calls[0] as [unknown, { onRetry: () => Promise<void> }];
        action.mockResolvedValueOnce(undefined as never);
        await options.onRetry();
        expect(action).toHaveBeenCalledTimes(2);
        const retried = (action.mock.calls as unknown as [FormData][])[1][0];
        expect(retried.get('titulo')).toBe('Mi tesis de prueba');
    });
});
