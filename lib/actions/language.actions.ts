'use server';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { isLocale, type Locale } from '@/lib/i18n/locale';
import { jsonBody, researchRequest } from '@/lib/research/client';

export type LanguagePreference = {
    language: Locale;
    supported: Locale[];
    generation_enabled: boolean;
};

/**
 * Persiste el idioma elegido en Ajustes en el tenant del motor
 * (PUT /api/settings/language). La cookie `gerarai_locale` manda en la UI de
 * este navegador, pero los flujos sin peticion (workers, tesis programadas,
 * correos de alerta) leen Tenant.metadata.language: sin esta llamada el
 * selector nunca llegaba ahi y todo lo de fondo seguia en espanol.
 */
export async function saveLanguagePreference(language: Locale): Promise<LanguagePreference> {
    await requireAuthenticatedUser();
    if (!isLocale(language)) {
        throw new Error('Idioma no válido');
    }
    return researchRequest<LanguagePreference>('/api/settings/language', {
        method: 'PUT',
        headers: { 'x-gerarai-language': language },
        body: jsonBody({ language }),
    });
}
