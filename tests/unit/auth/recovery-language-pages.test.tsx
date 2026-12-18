import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }) }));
vi.mock('@/lib/auth/email', () => ({ isPasswordResetEmailConfigured: () => true }));
vi.mock('@/lib/actions/auth.actions', () => ({ signInWithEmail: vi.fn(), verifyTwoFactorTotp: vi.fn() }));
vi.mock('@/lib/actions/password.actions', () => ({ requestPasswordReset: vi.fn(), resetPasswordWithToken: vi.fn() }));
vi.mock('@/lib/i18n/server', async () => {
    const { createTranslator } = await import('@/lib/i18n/translate');
    return { getT: async () => createTranslator('es') };
});

import SignIn from '@/app/(auth)/sign-in/page';
import ForgotPasswordPage from '@/app/(public)/forgot-password/page';
import ResetPasswordPage from '@/app/(public)/reset-password/page';
import { LocaleProvider } from '@/lib/i18n/client';

describe('continuidad explícita de idioma en recuperación', () => {
    it.each(['es', 'en'] as const)('propaga solo lang=%s entre inicio y recuperación', async (lang) => {
        const signIn = await SignIn({ searchParams: Promise.resolve({ lang, next: '/inicio', error: undefined }) });
        const from = render(<LocaleProvider locale={lang}>{signIn}</LocaleProvider>);
        expect(screen.getByRole('link', { name: /forgot your password|olvidado tu contraseña/i })).toHaveAttribute('href', `/forgot-password?lang=${lang}`);
        from.unmount();
        const recovery = await ForgotPasswordPage({ searchParams: Promise.resolve({ lang }) });
        render(<LocaleProvider locale={lang}>{recovery}</LocaleProvider>);
        expect(screen.getByRole('link', { name: /back to sign in|volver a iniciar sesión/i })).toHaveAttribute('href', `/sign-in?lang=${lang}`);
    });

    it('una URL inválida de restablecimiento no copia el token al enlace de recuperación', async () => {
        const page = await ResetPasswordPage({ searchParams: Promise.resolve({ lang: 'en', token: 'fixture-only', error: 'invalid' }) });
        render(<LocaleProvider locale="en">{page}</LocaleProvider>);
        expect(screen.getByRole('link', { name: 'reset password' })).toHaveAttribute('href', '/forgot-password?lang=en');
    });
});
