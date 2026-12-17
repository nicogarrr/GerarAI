'use client';

import { useRouter } from 'next/navigation';
import { useState, useTransition } from 'react';
import {
    Select,
    SelectContent,
    SelectItem,
    SelectTrigger,
    SelectValue,
} from '@/components/ui/select';
import { useLocale, useT } from '@/lib/i18n/client';
import { saveLanguagePreference } from '@/lib/actions/language.actions';
import { isLocale, LOCALE_COOKIE, type Locale } from '@/lib/i18n/locale';

/**
 * Selector de idioma (Ajustes). Escribe la cookie `gerarai_locale`, persiste
 * la preferencia en el tenant del motor (workers y correos la leen de ahi) y
 * pide al servidor que re-renderice: cambio inmediato y persistente, sin
 * prefijos de URL. Los nombres de idioma se muestran en su propio idioma.
 * Si el motor no responde, la cookie ya cambio la UI y se avisa de que la
 * persistencia de fondo no se guardo, sin bloquear el cambio.
 */
export default function LanguageForm() {
    const t = useT();
    const locale = useLocale();
    const router = useRouter();
    const [pending, startTransition] = useTransition();
    const [persistFailed, setPersistFailed] = useState(false);

    const choose = (next: string) => {
        if (!isLocale(next) || next === locale) return;
        document.cookie = `${LOCALE_COOKIE}=${next}; path=/; max-age=31536000; samesite=lax`;
        setPersistFailed(false);
        void saveLanguagePreference(next).catch(() => setPersistFailed(true));
        startTransition(() => router.refresh());
    };

    return (
        <label className="flex flex-col gap-1 text-sm text-chrome-ink">
            {t('settings.language.label')}
            <Select disabled={pending} value={locale} onValueChange={choose}>
                <SelectTrigger className="w-64 data-[size=default]:h-11" aria-label={t('settings.language.label')}>
                    <SelectValue />
                </SelectTrigger>
                <SelectContent>
                    <SelectItem value={'es' satisfies Locale}>{t('settings.language.optionEs')}</SelectItem>
                    <SelectItem value={'en' satisfies Locale}>{t('settings.language.optionEn')}</SelectItem>
                </SelectContent>
            </Select>
            {pending ? <span className="text-xs text-muted-foreground">{t('settings.language.applying')}</span> : null}
            {persistFailed ? <span className="text-xs text-muted-foreground">{t('settings.language.persistError')}</span> : null}
        </label>
    );
}
