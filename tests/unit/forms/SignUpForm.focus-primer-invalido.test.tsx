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

    it('el consentimiento y ambos enlaces legales tienen destinos y controles separados', () => {
        render(<SignUpForm signUpOpen />);
        const checkbox = screen.getByRole('checkbox', { name: /acepto los Términos de uso y la Política de privacidad/i });
        const label = checkbox.closest('label');
        expect(label).toHaveClass('min-h-11');
        for (const [name, href] of [['Términos de uso', '/terminos'], ['Política de privacidad', '/privacidad']]) {
            const link = screen.getByRole('link', { name });
            expect(link).toHaveAttribute('href', href);
            expect(link).toHaveAttribute('target', '_blank');
            expect(link).toHaveClass('min-h-11');
            expect(label).not.toContainElement(link);
        }
        expect(checkbox).not.toBeChecked();
    });

    it('submit vacío: el foco va a Nombre completo, no al checkbox de términos', async () => {
        render(<SignUpForm signUpOpen />);
        fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
        await waitFor(() => expect(screen.getByText('El nombre es obligatorio')).toBeInTheDocument());
        expect(document.activeElement).toBe(screen.getByLabelText('Nombre completo'));
        expect(signUpWithEmail).not.toHaveBeenCalled();
    });

    it('nombre y usuario vacíos + términos sin marcar: el foco va a Nombre completo', async () => {
        render(<SignUpForm signUpOpen />);
        fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'qa@example.com' } });
        fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'super-secreta-1' } });
        fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
        await waitFor(() => expect(screen.getByText('El nombre es obligatorio')).toBeInTheDocument());
        expect(document.activeElement).toBe(screen.getByLabelText('Nombre completo'));
    });

    // Un caso por campo del FIELD_FOCUS_ORDER (auditor 1, #6611): con todos
    // los anteriores válidos y solo ese inválido, el foco va a ESE campo.
    // Mata cualquier errata en su selector y cualquier swap de orden.
    // country no tiene caso: es inalcanzable como inválido (ver componente).
    it.each([
        {
            caso: 'username inválido (vacío)',
            rellenar: (f: (label: string, value: string) => void) => f('Nombre completo', 'QA Nombre'),
            esperado: 'Nombre de usuario',
        },
        {
            caso: 'email inválido (formato)',
            rellenar: (f: (label: string, value: string) => void) => {
                f('Nombre completo', 'QA Nombre');
                f('Nombre de usuario', 'qa_foco');
            },
            esperado: 'Email',
        },
        {
            caso: 'password inválida (corta)',
            rellenar: (f: (label: string, value: string) => void) => {
                f('Nombre completo', 'QA Nombre');
                f('Nombre de usuario', 'qa_foco');
                f('Email', 'qa@example.com');
                f('Contraseña', 'corta');
            },
            esperado: 'Contraseña',
        },
        {
            caso: 'solo términos sin marcar',
            rellenar: (f: (label: string, value: string) => void) => {
                f('Nombre completo', 'QA Nombre');
                f('Nombre de usuario', 'qa_foco');
                f('Email', 'qa@example.com');
                f('Contraseña', 'super-secreta-1');
            },
            esperado: null, // el checkbox se localiza por rol, no por label
        },
    ])('con $caso, el foco va a ese campo', async ({ rellenar, esperado }) => {
        render(<SignUpForm signUpOpen />);
        const fill = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
        rellenar(fill);
        if (esperado === 'Email') fill('Email', 'no-es-un-email');
        fireEvent.click(screen.getByRole('button', { name: 'Solicitar acceso' }));
        await waitFor(() => expect(screen.getAllByRole('alert').length).toBeGreaterThan(0));
        const objetivo = esperado === null ? screen.getByRole('checkbox') : screen.getByLabelText(esperado);
        expect(document.activeElement).toBe(objetivo);
        expect(signUpWithEmail).not.toHaveBeenCalled();
    });
});
