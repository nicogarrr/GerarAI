'use client';

import { useEffect, useState } from 'react';

import { ANALYTICS_OPT_OUT_KEY } from '@/lib/analytics/aggregate';
import { useT } from '@/lib/i18n/client';

/**
 * Interruptor de opt-out de la analítica agregada (en /security, junto a
 * exportar/borrar datos). La preferencia vive solo en este navegador:
 * no hay cuenta ni cookie asociada al contador agregado.
 */
export default function AnalyticsOptOut() {
    const t = useT();
    const [optedOut, setOptedOut] = useState<boolean | null>(null);

    useEffect(() => {
        try {
            // eslint-disable-next-line react-hooks/set-state-in-effect -- lectura única de la preferencia local al montar.
            setOptedOut(window.localStorage.getItem(ANALYTICS_OPT_OUT_KEY) === '1');
        } catch {
            setOptedOut(true);
        }
    }, []);

    const toggle = () => {
        const next = !optedOut;
        try {
            if (next) window.localStorage.setItem(ANALYTICS_OPT_OUT_KEY, '1');
            else window.localStorage.removeItem(ANALYTICS_OPT_OUT_KEY);
        } catch {
            // Sin almacenamiento local no se puede guardar la preferencia;
            // el beacon tampoco puede leerla y DNT/GPC siguen mandando.
        }
        setOptedOut(next);
    };

    return (
        <div className="min-w-0">
            <h3 className="text-base font-semibold text-gray-100">{t('security.analytics.title')}</h3>
            <p className="mt-1 text-sm text-gray-400">{t('security.analytics.text')}</p>
            <button
                type="button"
                role="switch"
                aria-checked={optedOut === true}
                disabled={optedOut === null}
                onClick={toggle}
                className="mt-3 inline-flex min-h-11 items-center rounded-md border border-gray-700 px-4 py-2 text-sm text-gray-200 hover:border-teal-600 disabled:opacity-50"
            >
                {optedOut ? t('security.analytics.optedOut') : t('security.analytics.optedIn')}
            </button>
        </div>
    );
}
