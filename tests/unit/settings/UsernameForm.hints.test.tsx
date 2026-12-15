import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LocaleProvider } from '@/lib/i18n/client';
import UsernameForm from '@/components/settings/UsernameForm';

const { updateUsername, checkUsernameAvailability } = vi.hoisted(() => ({ updateUsername: vi.fn(), checkUsernameAvailability: vi.fn() }));
vi.mock('@/lib/actions/username.actions', () => ({ updateUsername, checkUsernameAvailability }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ refresh: vi.fn() }) }));

const show = (initial: string | null = 'viejo_nombre') =>
    render(<LocaleProvider locale="es"><UsernameForm initial={initial} /></LocaleProvider>);

const input = () => screen.getByLabelText('Nombre de usuario') as HTMLInputElement;
const save = () => screen.getByTestId('username-save');

beforeEach(() => {
    vi.clearAllMocks();
    updateUsername.mockResolvedValue({ ok: true, username: 'nuevo_nombre' });
    checkUsernameAvailability.mockResolvedValue('free');
});

describe('Ajustes > nombre: placeholder y Guardar explicado (auditoría 6, hallazgo 12)', () => {
    it('el placeholder no parece un nombre guardado: no es «inversor_2026»', () => {
        show(null);
        expect(input().placeholder).toBe('Elige tu nombre de usuario');
        expect(input().placeholder).not.toBe('inversor_2026');
    });

    it('sin nombre, Guardar deshabilitado explica que hay que escribir uno', () => {
        show(null);
        expect(save()).toBeDisabled();
        expect(screen.getByText('Escribe un nombre de usuario para poder guardar.')).toBeInTheDocument();
    });

    it('con el mismo nombre, Guardar deshabilitado explica que no hay cambios', () => {
        show('viejo_nombre');
        expect(save()).toBeDisabled();
        expect(screen.getByText(/Es el mismo nombre que ya tienes/)).toBeInTheDocument();
    });

    it('la disponibilidad se lee en español, no como clave i18n en bruto', async () => {
        show(null);
        fireEvent.change(input(), { target: { value: 'nombre_libre' } });
        expect(await screen.findByText('Está libre.', {}, { timeout: 2000 })).toBeInTheDocument();
        expect(screen.queryByText(/settings\.username\./)).not.toBeInTheDocument();
    });

    it('al escribir un nombre distinto, la explicación desaparece y Guardar se habilita', () => {
        show('viejo_nombre');
        fireEvent.change(input(), { target: { value: 'otro_nombre' } });
        expect(save()).toBeEnabled();
        expect(screen.queryByText(/Es el mismo nombre que ya tienes/)).not.toBeInTheDocument();
    });
});
