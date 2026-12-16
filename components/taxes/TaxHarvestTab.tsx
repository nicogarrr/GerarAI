'use client';

import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card } from '@/components/ui/card';
import TaxHarvestView from '@/components/taxes/TaxHarvestView';
import { getTaxHarvest, type TaxRecord } from '@/lib/actions/taxes.actions';
import { useT } from '@/lib/i18n/client';

type HarvestState =
    | { status: 'loading' }
    | { status: 'error'; force: boolean }
    | { status: 'ready'; harvest: TaxRecord | null; force: boolean };

/**
 * Cosecha fiscal dentro de /taxes: pide el escaneo al abrir la pestaña y
 * conserva la respuesta mientras el componente siga montado. El año es el
 * civil del usuario (el servicio solo calcula el ejercicio en curso).
 */
export default function TaxHarvestTab({ year }: { year: number }) {
    const t = useT();
    const [state, setState] = useState<HarvestState>({ status: 'loading' });

    const load = useCallback(async (force: boolean) => {
        if (!year) return;
        setState({ status: 'loading' });
        try {
            setState({ status: 'ready', harvest: await getTaxHarvest(year, force), force });
        } catch {
            setState({ status: 'error', force });
        }
    }, [year]);

    useEffect(() => {
        if (!year) return;
        let cancelled = false;
        getTaxHarvest(year, false).then(
            (harvest) => {
                if (!cancelled) setState({ status: 'ready', harvest, force: false });
            },
            () => {
                if (!cancelled) setState({ status: 'error', force: false });
            },
        );
        return () => {
            cancelled = true;
        };
    }, [year]);

    if (!year || state.status === 'loading') {
        return (
            <Card aria-busy="true" className="flex items-center justify-center gap-3 rounded-lg border border-gray-700 bg-gray-800/50 p-10 text-gray-400">
                <Loader2 aria-hidden="true" className="h-5 w-5 animate-spin text-teal-400" />
                <span>{t('taxes.harvest.loading')}</span>
            </Card>
        );
    }

    if (state.status === 'error') {
        return (
            <div role="alert" className="flex flex-wrap items-center gap-3 rounded-lg border border-gray-700/60 bg-gray-800/20 p-4 text-sm text-gray-300">
                <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
                <span className="min-w-0 flex-1">{t('taxes.harvest.loadError')}</span>
                <Button size="sm" variant="outline" onClick={() => void load(state.force)}>
                    {t('common.actions.retry')}
                </Button>
            </div>
        );
    }

    return (
        <TaxHarvestView
            harvest={state.harvest}
            year={year}
            force={state.force}
            onForce={() => void load(true)}
        />
    );
}
