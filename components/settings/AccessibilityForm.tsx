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

    // El servidor no conoce la elección guardada: se lee tras montar para
    // no romper la hidratación (el script temprano ya pintó con ella).
    useEffect(() => {
        setPrefs(readAccessibilityPreferences());
    }, []);

    const update = (patch: Partial<AccessibilityPreferences>) => {
        const next = { ...prefs, ...patch };
        setPrefs(next);
        saveAccessibilityPreferences(next);
    };

    const groups: Array<{
        key: keyof AccessibilityPreferences;
        legendKey: TranslationKey;
        hintKey: TranslationKey;
        options: Array<{ value: string; labelKey: TranslationKey }>;
    }> = [
        {
            key: 'textSize',
            legendKey: 'shell.accessibility.textSize',
            hintKey: 'shell.accessibility.textSizeHint',
            options: [
                { value: 'normal', labelKey: 'shell.accessibility.textNormal' },
                { value: 'large', labelKey: 'shell.accessibility.textLarge' },
                { value: 'xlarge', labelKey: 'shell.accessibility.textXlarge' },
            ],
        },
        {
            key: 'contrast',
            legendKey: 'shell.accessibility.contrast',
            hintKey: 'shell.accessibility.contrastHint',
            options: [
                { value: 'auto', labelKey: 'shell.accessibility.auto' },
                { value: 'more', labelKey: 'shell.accessibility.contrastMore' },
            ],
        },
        {
            key: 'motion',
            legendKey: 'shell.accessibility.motion',
            hintKey: 'shell.accessibility.motionHint',
            options: [
                { value: 'auto', labelKey: 'shell.accessibility.auto' },
                { value: 'reduced', labelKey: 'shell.accessibility.motionReduced' },
            ],
        },
        {
            key: 'touch',
            legendKey: 'shell.accessibility.touch',
            hintKey: 'shell.accessibility.touchHint',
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
                    <legend className="text-base font-semibold text-gray-100">{t(group.legendKey)}</legend>
                    <p className="mt-1 text-sm leading-relaxed text-gray-400">{t(group.hintKey)}</p>
                    <div className="mt-3 flex flex-wrap gap-2">
                        {group.options.map((option) => {
                            const checked = prefs[group.key] === option.value;
                            return (
                                <label
                                    key={option.value}
                                    className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border px-4 py-2 text-base transition-colors ${
                                        checked
                                            ? 'border-teal-500/60 bg-teal-400/10 font-semibold text-gray-50'
                                            : 'border-gray-700/70 bg-surface-1 text-gray-300 hover:border-gray-500'
                                    }`}
                                >
                                    <input
                                        type="radio"
                                        name={`accessibility-${group.key}`}
                                        value={option.value}
                                        checked={checked}
                                        onChange={() => update({ [group.key]: option.value } as Partial<AccessibilityPreferences>)}
                                        className="size-5 shrink-0 accent-teal-400"
                                    />
                                    {t(option.labelKey)}
                                </label>
                            );
                        })}
                    </div>
                </fieldset>
            ))}
        </div>
    );
}
