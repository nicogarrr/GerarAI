import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { signInWithEmail, signUpWithEmail } = vi.hoisted(() => ({
    signInWithEmail: vi.fn(), signUpWithEmail: vi.fn(),
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/actions/auth.actions', () => ({ signInWithEmail, signUpWithEmail, verifyTwoFactorTotp: vi.fn() }));
vi.mock('@/components/forms/AccessRequestForm', () => ({ default: () => null }));

import SignInForm from '@/components/forms/SignInForm';
import SignUpForm from '@/components/forms/SignUpForm';
import { LocaleProvider } from '@/lib/i18n/client';

const cases = [
    { route: 'sign-in', form: <SignInForm passwordResetAvailable />, input: '#email' },
    { route: 'sign-up', form: <SignUpForm signUpOpen />, input: '#email' },
];

const expectations = {
    es: { required: 'El email es obligatorio', invalid: 'Introduce un email válido' },
    en: { required: 'Email is required', invalid: 'Enter a valid email address' },
};

beforeEach(() => vi.clearAllMocks());

describe.each(['es', 'en'] as const)('validación local del email (%s)', (locale) => {
    describe.each(cases)('$route', ({ form, input }) => {
        it.each([['', 'required'], ['not-an-email', 'invalid']] as const)('muestra alerta para el valor %j sin enviar la acción', async (value, key) => {
            const rendered = render(<LocaleProvider locale={locale}>{form}</LocaleProvider>);
            const email = rendered.container.querySelector<HTMLInputElement>(input);
            if (!email) throw new Error(`Missing email input: ${input}`);
            fireEvent.change(email, { target: { value } });
            fireEvent.blur(email);
            const alert = await screen.findByRole('alert');
            expect(email).toHaveAttribute('aria-describedby', alert.id);
            expect(email).toHaveAttribute('aria-invalid', 'true');
            expect(signInWithEmail).not.toHaveBeenCalled();
            expect(signUpWithEmail).not.toHaveBeenCalled();
            expect(alert.textContent).toBe(expectations[locale][key]);
        });
    });
});
