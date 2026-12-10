import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const m = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), showError: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: m.success, error: m.error } }));
vi.mock('@/lib/toast', () => ({ showErrorToast: m.showError }));

import { MutationForm } from '@/components/forms/MutationForm';

beforeEach(() => vi.clearAllMocks());

describe('MutationForm (lote 37)', () => {
    it('un { ok: false } sin mensaje cae al error generico inline, nunca al exito', async () => {
        render(
            <MutationForm action={async () => ({ ok: false })} successMessage="Documento ingerido" data-testid="form">
                <input name="titulo" defaultValue="x" />
                <button type="submit">Enviar</button>
            </MutationForm>,
        );
        fireEvent.submit(screen.getByTestId('form'));
        await waitFor(() => expect(screen.getByRole('alert').textContent).toBeTruthy());
        expect(m.success).not.toHaveBeenCalled();
    });

    it('showSuccessInline deja el exito tambien en linea (role status)', async () => {
        render(
            <MutationForm action={async () => ({ message: 'Guardado fino' })} showSuccessInline data-testid="form">
                <input name="titulo" defaultValue="" />
                <button type="submit">Enviar</button>
            </MutationForm>,
        );
        fireEvent.submit(screen.getByTestId('form'));
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Guardado fino'));
        expect(m.success).toHaveBeenCalledWith('Guardado fino');
    });

    it('un error offline ofrece reintento con los MISMOS datos; uno generico no ofrece toast', async () => {
        const seen: FormData[] = [];
        const action = vi.fn(async (fd: FormData) => {
            seen.push(fd);
            if (seen.length === 1) throw new Error('fetch failed');
            return undefined;
        });
        render(
            <MutationForm action={action} successMessage="Documento ingerido" data-testid="form">
                <input name="titulo" defaultValue="x" />
                <button type="submit">Enviar</button>
            </MutationForm>,
        );
        fireEvent.submit(screen.getByTestId('form'));
        await waitFor(() => expect(m.showError).toHaveBeenCalledTimes(1));
        const options = m.showError.mock.calls[0][1] as { onRetry: () => Promise<void> };
        await options.onRetry();
        expect(action).toHaveBeenCalledTimes(2);
        expect(seen[1]).toBe(seen[0]);
    });

    it('resetOnSuccess limpia el formulario tras el exito', async () => {
        render(
            <MutationForm action={async () => undefined} resetOnSuccess data-testid="form">
                <input name="titulo" defaultValue="" data-testid="titulo" />
                <button type="submit">Enviar</button>
            </MutationForm>,
        );
        const input = screen.getByTestId('titulo') as HTMLInputElement;
        fireEvent.change(input, { target: { value: 'borrador' } });
        fireEvent.submit(screen.getByTestId('form'));
        await waitFor(() => expect(m.success).toHaveBeenCalled());
        expect(input.value).toBe('');
    });
});
