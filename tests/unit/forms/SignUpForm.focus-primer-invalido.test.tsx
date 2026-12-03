import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Regresión (medido en prod a 375px, 3-dic-2026): al enviar el alta con
// varios campos inválidos y el checkbox de términos sin marcar, el foco caía
// SIEMPRE en el checkbox (último campo) y la página hacía scroll al final del
// formulario, en vez de ir al primer campo inválido (Nombre completo).
// Verificado 3 veces en prod: todos vacíos -> acceptTerms; repetición ->
// acceptTerms; fullName+username vacíos + checkbox desmarcado -> acceptTerms.
// Con campos de texto inválidos y checkbox marcado sí iba al primero.
// WCAG 3.3.1 / patrón WAI de validación de formularios: el foco va al primer
// campo inválido en el orden del formulario.

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
const signUpWithEmail = vi.fn();
vi.mock('@/lib/actions/auth.actions', () => ({ signUpWithEmail: (...a: unknown[]) => signUpWithEmail(...a) }));
vi.mock('@/components/forms/AccessRequestForm', () => ({ default: () => <form aria-label="Pedir acceso a GerarAI" /> }));

import SignUpForm from '@/components/forms/SignUpForm';

describe('Alta: foco al primer campo inválido', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        signUpWithEmail.mockResolvedValue({ success: true, accountStatus: 'pending' });
    });

    it('submit vacío: el foco va a Nombre completo, no al checkbox de términos', async () => {
        render(<SignUpForm signUpOpen />);
        fireEvent.click(screen.getByRole('button', { name: 'Crear cuenta' }));
        await waitFor(() => expect(screen.getByText('El nombre es obligatorio')).toBeInTheDocument());
        expect(document.activeElement).toBe(screen.getByLabelText('Nombre completo'));
        expect(signUpWithEmail).not.toHaveBeenCalled();
    });

    it('nombre y usuario vacíos + términos sin marcar: el foco va a Nombre completo', async () => {
        render(<SignUpForm signUpOpen />);
        fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'qa@example.com' } });
        fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'super-secreta-1' } });
        fireEvent.click(screen.getByRole('button', { name: 'Crear cuenta' }));
        await waitFor(() => expect(screen.getByText('El nombre es obligatorio')).toBeInTheDocument());
        expect(document.activeElement).toBe(screen.getByLabelText('Nombre completo'));
    });
});
