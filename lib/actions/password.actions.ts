'use server';

import { headers } from 'next/headers';

import { getCredentialState } from '@/lib/auth/credential-account';
import { callAuthEndpoint } from '@/lib/auth/endpoint';
import { getAuth } from '@/lib/better-auth/auth';
import { isPasswordResetEmailConfigured } from '@/lib/auth/email';
import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { getLocale } from '@/lib/i18n/server';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { toAppError } from '@/lib/types/errors';

export type PasswordActionResult = {
    success: boolean;
    message: string;
    emailConfigured?: boolean;
};

function siteUrl(): string {
    const vercel = process.env.VERCEL_URL ? `https://${process.env.VERCEL_URL}` : '';
    const raw =
        process.env.NEXT_PUBLIC_SITE_URL
        || process.env.BETTER_AUTH_URL
        || vercel
        || 'http://localhost:3000';
    return raw.replace(/\/$/, '');
}

/**
 * Mensajes en el idioma de la petición (cookie de Ajustes → Idioma). Fuera de
 * una petición (tests, scripts) quedan en español.
 */
async function requestT(): Promise<TranslateFn> {
    let locale: 'es' | 'en' = 'es';
    try {
        locale = await getLocale();
    } catch {
        // Sin contexto de petición: español por defecto.
    }
    return createTranslator(locale);
}

type PasswordResetRequestResult = {
    kind: 'error' | 'neutral';
    message: string;
    emailConfigured: boolean;
};

export async function requestPasswordReset(email: string): Promise<PasswordResetRequestResult> {
    const t = await requestT();
    if (!isPasswordResetEmailConfigured()) {
        return {
            kind: 'error',
            emailConfigured: false,
            message: t('security.password.resetNotConfigured'),
        };
    }
    const normalized = email.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(normalized)) {
        return { kind: 'error', emailConfigured: true, message: t('security.password.invalidEmail') };
    }
    try {
        await callAuthEndpoint('/request-password-reset', {
            email: normalized,
            redirectTo: `${siteUrl()}/reset-password`,
        });
    } catch (error: unknown) {
        const code = toAppError(error).code;
        console.error('Password reset request failed:', code);
        if (code === 'AUTH_PRE_HANDLER_UNAVAILABLE') {
            return { kind: 'error', emailConfigured: true, message: t('auth.forgotPassword.requestError') };
        }
        // Tras entrar al handler, el resultado visible no distingue cuentas
        // ni promete que se haya enviado un correo.
    }
    return { kind: 'neutral', emailConfigured: true, message: t('security.password.resetRequested') };
}

export async function resetPasswordWithToken(input: {
    token: string;
    newPassword: string;
    confirmPassword: string;
}): Promise<PasswordActionResult> {
    const t = await requestT();
    if (!input.token.trim()) {
        return {
            success: false,
            message: t('security.password.invalidLink'),
        };
    }
    if (input.newPassword.length < 8 || input.newPassword.length > 128) {
        return {
            success: false,
            message: t('security.password.lengthError'),
        };
    }
    if (input.newPassword !== input.confirmPassword) {
        return { success: false, message: t('security.password.mismatch') };
    }
    try {
        await callAuthEndpoint('/reset-password', {
            newPassword: input.newPassword,
            token: input.token.trim(),
        });
        return {
            success: true,
            message: t('security.password.resetDone'),
        };
    } catch (error: unknown) {
        const appError = toAppError(error);
        console.error('Password reset failed:', appError.code);
        return {
            success: false,
            message: appError.statusCode === 429
                ? t('security.password.tooManyAttempts')
                : appError.statusCode === 400
                    ? t('security.password.invalidLink')
                    : t('auth.resetPassword.saveError'),
        };
    }
}

export async function changePassword(input: {
    currentPassword: string;
    newPassword: string;
    confirmPassword: string;
}): Promise<PasswordActionResult> {
    await requireAuthenticatedUser();
    const t = await requestT();
    // Cuenta OAuth-only: no hay contraseña actual que verificar; el camino
    // es crearla (setPassword), no este cambio (PAS-01).
    const state = await getCredentialState();
    if (state && !state.hasPassword) {
        return { success: false, message: t('security.password.setFirst') };
    }
    if (!input.currentPassword) {
        return { success: false, message: t('security.password.currentRequired') };
    }
    if (input.newPassword.length < 8 || input.newPassword.length > 128) {
        return {
            success: false,
            message: t('security.password.newLengthError'),
        };
    }
    if (input.newPassword !== input.confirmPassword) {
        return { success: false, message: t('security.password.newMismatch') };
    }
    if (input.newPassword === input.currentPassword) {
        return { success: false, message: t('security.password.sameAsCurrent') };
    }
    try {
        await callAuthEndpoint('/change-password', {
            currentPassword: input.currentPassword,
            newPassword: input.newPassword,
            // Mantiene la sesion actual y revoca las demas.
            revokeOtherSessions: true,
        });
        return {
            success: true,
            message: t('security.password.changed'),
        };
    } catch (error: unknown) {
        const appError = toAppError(error);
        console.error('Change password failed:', appError.code);
        return {
            success: false,
            message: appError.statusCode === 429
                ? t('security.password.tooManyAttempts')
                : appError.statusCode === 400 || appError.statusCode === 401
                    ? t('security.password.checkCurrent')
                    : t('security.password.changeFailed'),
        };
    }
}

/**
 * Crear la primera contraseña en una cuenta OAuth-only (PAS-01).
 *
 * `auth.api.setPassword` es server-only en better-auth y basta la sesión,
 * así que la prueba de identidad la pone esta acción: solo con una sesión
 * creada hace <=15 min por el proveedor (reautenticación OAuth) y solo si
 * la cuenta aún no tiene credential. Con contraseña ya creada manda
 * changePassword, que verifica la actual.
 */
export async function setPassword(input: {
    newPassword: string;
    confirmPassword: string;
}): Promise<PasswordActionResult> {
    await requireAuthenticatedUser();
    const t = await requestT();
    if (input.newPassword.length < 8 || input.newPassword.length > 128) {
        return { success: false, message: t('security.password.newLengthError') };
    }
    if (input.newPassword !== input.confirmPassword) {
        return { success: false, message: t('security.password.newMismatch') };
    }
    const state = await getCredentialState();
    if (!state) {
        return { success: false, message: t('security.password.sessionUnavailable') };
    }
    if (state.hasPassword) {
        return { success: false, message: t('security.password.alreadyHasPassword') };
    }
    if (!state.sessionFresh) {
        return { success: false, message: t('security.password.reauthRequired') };
    }
    try {
        const auth = await getAuth();
        await auth.api.setPassword({
            body: { newPassword: input.newPassword },
            headers: await headers(),
        });
        return { success: true, message: t('security.password.setDone') };
    } catch (error: unknown) {
        console.error('Set password failed:', toAppError(error).code);
        return { success: false, message: t('security.password.setFailed') };
    }
}
