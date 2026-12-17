'use client';

import { useEffect, useState } from 'react';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/messages';
import {
    DEFAULT_ACCESSIBILITY_PREFERENCES,
    readAccessibilityPreferences,
    saveAccessibilityPreferences,
    type AccessibilityPreferences,
} from '@/lib/ui/accessibility-preferences';

/**
 * Ajustes de lectura y tacto elegibles en la propia app: tamaño de texto,
 * contraste, movimiento y tamaño de los botones. Antes solo existían los
 * del sistema operativo (prefers-* en globals.css), que quien usa poco el
 * móvil no sabe encontrar. Cada opción es una fila de 48 px con el texto
 * entero: se acierta con el dedo y se lee sin lupa. El cambio se aplica al
 * momento (data-* en <html>) y se guarda en el aparato.
 */
export default function AccessibilityForm() {
    const t = useT();
    const [prefs, setPrefs] = useState<AccessibilityPreferences>(DEFAULT_ACCESSIBILITY_PREFERENCES);
    // Confirmacion visible: antes el cambio se aplicaba en silencio y no
    // constaba que solo vive en este aparato (no en la cuenta).
    const [savedOnDevice, setSavedOnDevice] = useState<boolean | null>(null);

    // El servidor no conoce la elección guardada: se lee tras montar para
    // no romper la hidratación (el script temprano ya pintó con ella).
    useEffect(() => {
        setPrefs(readAccessibilityPreferences());
    }, []);

    const update = (patch: Partial<AccessibilityPreferences>) => {
        const next = { ...prefs, ...patch };
        setPrefs(next);
        setSavedOnDevice(saveAccessibilityPreferences(next));
    };

    const groups: Array<{
        key: keyof AccessibilityPreferences;
        legendKey: TranslationKey;
        options: Array<{ value: string; labelKey: TranslationKey }>;
    }> = [
        {
            key: 'contrast',
            legendKey: 'shell.accessibility.contrast',
            options: [
                { value: 'auto', labelKey: 'shell.accessibility.auto' },
                { value: 'more', labelKey: 'shell.accessibility.contrastMore' },
            ],
        },
        {
            key: 'motion',
            legendKey: 'shell.accessibility.motion',
            options: [
                { value: 'auto', labelKey: 'shell.accessibility.auto' },
                { value: 'reduced', labelKey: 'shell.accessibility.motionReduced' },
            ],
        },
        {
            key: 'touch',
            legendKey: 'shell.accessibility.touch',
            options: [
                { value: 'normal', labelKey: 'shell.accessibility.touchNormal' },
                { value: 'comfortable', labelKey: 'shell.accessibility.touchComfortable' },
            ],
        },
    ];

    return (
        <div className="flex flex-col gap-6">
            {groups.map((group) => (
                <fieldset key={group.key}>
                    <legend className="text-base font-semibold text-ink-heading">{t(group.legendKey)}</legend>
                    <div className="mt-2 flex flex-wrap gap-2">
                        {group.options.map((option) => {
                            const checked = prefs[group.key] === option.value;
                            return (
                                <label
                                    key={option.value}
                                    className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border px-4 py-2 text-base transition-colors ${
                                        checked
                                            ? 'border-accent-border/60 bg-nav-active/10 font-semibold text-ink-maximum'
                                            : 'border-theme-separator/70 bg-surface-1 text-chrome-ink hover:border-muted-foreground'
                                    }`}
                                >
                                    <input
                                        type="radio"
                                        name={`accessibility-${group.key}`}
                                        value={option.value}
                                        checked={checked}
                                        onChange={() => update({ [group.key]: option.value } as Partial<AccessibilityPreferences>)}
                                        className="size-5 shrink-0 accent-nav-active"
                                    />
                                    {t(option.labelKey)}
                                </label>
                            );
                        })}
                    </div>
                </fieldset>
            ))}
            {savedOnDevice !== null ? (
                <p role="status" className="text-base font-medium text-chrome-level">
                    {savedOnDevice
                        ? t('shell.accessibility.savedDevice')
                        : t('shell.accessibility.savedSessionOnly')}
                </p>
            ) : null}
        </div>
    );
}
