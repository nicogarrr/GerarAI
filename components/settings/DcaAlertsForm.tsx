'use client';

import { useEffect, useRef, useState } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { saveDcaAlertSettings, type DcaAlertSettings } from '@/lib/actions/dca-settings.actions';
import { dcaActiveValuesText } from '@/lib/settings/dca-active-values';
import { useLocale, useT } from '@/lib/i18n/client';
import type { TranslateFn } from '@/lib/i18n/translate';
import { showErrorToast } from '@/lib/toast';
import { classifyError, getFriendlyErrorMessage } from '@/lib/types/errors';

/** Solo se menciona si hay alguno: «(0) se conservan» describía algo que no existe. */
function legacyOverridesText(count: number, t: TranslateFn): string {
    return count === 1
        ? t('settings.dca.legacyOne')
        : t('settings.dca.legacyMany', { count });
}

export default function DcaAlertsForm({ initial }: { initial: DcaAlertSettings }) {
    const t = useT();
    const [up, setUp] = useState(initial.up_min_level);
    const [down, setDown] = useState(initial.down_max_level);
    const [saving, setSaving] = useState(false);
    const [saved, setSaved] = useState(initial);
    const [error, setError] = useState<string | null>(null);
    const alertRef = useRef<HTMLParagraphElement>(null);
    const locale = useLocale();
    // Reintentar desde el toast debe guardar los umbrales actuales, no los del
    // render que falló (el usuario pudo editarlos entre el fallo y Reintentar).
    const doSaveRef = useRef<() => Promise<void>>(async () => {});

    // El fallo de guardado no es de un campo concreto: el foco va a la alerta.
    useEffect(() => {
        if (error) alertRef.current?.focus();
    }, [error]);

    const doSave = async () => {
        // El Reintentar del toast puede llegar con un guardado en curso.
        if (saving) return;
        setError(null);
        setSaving(true);
        try {
            const result = await saveDcaAlertSettings(up, down);
            setSaved(result);
            // Toast como el resto de formularios de Ajustes (divisa, fiscal):
            // el aviso en linea bajo el boton quedaba lejos del foco en movil
            // y era el unico formulario de la pagina sin confirmacion flotante.
            toast.success(result.legacy_override_count > 0
                ? t('settings.dca.savedLegacy')
                : t('settings.dca.saved'));
        } catch (cause) {
            // Aviso persistente siempre; el toast solo cuando aporta una acción (Reintentar/Recargar) o es informativo.
            setError(getFriendlyErrorMessage(cause, { locale }));
            const kind = classifyError(cause);
            if (kind === 'offline' || kind === 'rate_limited' || kind === 'stale' || kind === 'duplicate') showErrorToast(cause, { onRetry: () => void doSaveRef.current() });
        } finally { setSaving(false); }
    };
    useEffect(() => {
        doSaveRef.current = doSave;
    });
    const save = (event: React.FormEvent) => {
        event.preventDefault();
        void doSave();
    };
    const options = [0, 1, 2, 3, 4];
    return <form onSubmit={save} className="space-y-4" aria-label={t('settings.dca.formAria')}>
        <p className="text-sm text-gray-300">{t('settings.dca.intro')}</p>
        <p className="text-sm text-gray-300">{t('settings.dca.noScheduler')}</p>
        <p className="text-xs text-gray-400">{dcaActiveValuesText(saved, t)} {saved.configured ? '' : t('settings.dca.defaults')}</p>
        {!saved.alerts_enabled ? <p role="status" className="text-sm text-amber-300">{t('settings.dca.serverOff')}</p> : null}
        {/* Modo DCA por defecto: el backend no
            expone un «modo» aparte de estos dos niveles, así que el control
            visible del modo son estos dos selectores, con su nombre. */}
        <h2 className="text-sm font-medium text-gray-100">{t('settings.dca.defaultModeTitle')}</h2>
        <p className="text-xs text-gray-400">{t('settings.dca.defaultModeHint')}</p>
        <div className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-2 text-sm text-gray-200">{t('settings.dca.upLabel')}
                <select value={up} onChange={(e) => { setUp(Number(e.target.value)); setError(null); }} disabled={saving} className="min-h-11 rounded border border-gray-600 bg-gray-900 px-3 text-base sm:text-sm">
                    {options.map((v) => <option key={v} value={v}>{v ? `${v}X` : t('settings.dca.disabled')}</option>)}
                </select>
            </label>
            <label className="grid gap-2 text-sm text-gray-200">{t('settings.dca.downLabel')}
                <select value={down} onChange={(e) => { setDown(Number(e.target.value)); setError(null); }} disabled={saving} className="min-h-11 rounded border border-gray-600 bg-gray-900 px-3 text-base sm:text-sm">
                    {options.map((v) => <option key={v} value={v}>{v ? `${v}X` : t('settings.dca.disabled')}</option>)}
                </select>
            </label>
        </div>
        <p className="text-xs text-gray-400">{t('settings.dca.rule')}</p>
        <p className="text-xs text-gray-400">{t('settings.dca.trims')}{saved.legacy_override_count > 0 ? ` ${legacyOverridesText(saved.legacy_override_count, t)}` : ''}</p>
        {error ? <p id="dca-alerts-error" role="alert" tabIndex={-1} ref={alertRef} className="text-xs text-amber-300">{error}</p> : null}
        {/* Una sola verdad (A12 en vivo): los valores solo son efectivos al
            pulsar Guardar (saveDcaAlertSettings persiste en el servidor; el
            test de éxito lo pincha). La frase «Se aplican sin guardar»
            contradecía al botón y se quitó junto con su clave i18n. */}
        <button type="submit" disabled={saving} aria-busy={saving} className="min-h-11 rounded border border-teal-600 px-4 text-sm text-teal-300 disabled:opacity-50">{saving ? t('settings.common.saving') : t('settings.dca.submit')}</button>
    </form>;
}
