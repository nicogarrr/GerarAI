'use client';

import { Suspense, use, useState } from 'react';
import { RefreshCw } from 'lucide-react';

import FollowButton from '@/components/screener/FollowButton';
import { getCompanyFollowState } from '@/lib/actions/company-follow.actions';
import { useT } from '@/lib/i18n/client';

type Props = {
    symbol: string;
    company: string;
    membership: Promise<boolean | null>;
};

function FollowControl({ symbol, company, membership }: Props) {
    const t = useT();
    const initial = use(membership);
    const [retry, setRetry] = useState<{ source: Props['membership']; value: boolean | null } | null>(null);
    const [busy, setBusy] = useState(false);
    const followed = retry?.source === membership ? retry.value : initial;
    if (followed !== null) {
        return <FollowButton compact symbol={symbol} company={company} isFollowed={followed} membershipSnapshot={membership} />;
    }

    async function checkAgain() {
        if (busy) return;
        setBusy(true);
        try {
            const value = await getCompanyFollowState(symbol);
            setRetry({ source: membership, value });
        } catch {
            setRetry({ source: membership, value: null });
        } finally {
            setBusy(false);
        }
    }

    return (
        <button type="button" disabled={busy} aria-busy={busy} onClick={checkAgain}
            className="inline-flex min-h-11 items-center gap-1.5 px-2 text-sm text-gray-300 sm:text-xs">
            <RefreshCw aria-hidden="true" className="h-4 w-4" />
            {/* Etiqueta visible completa: un «Reintentar» a secas en la
                cabecera no dice qué se reintenta; el nombre accesible es el
                texto visible (sin sr-only que lo desincronice). */}
            <span aria-live="polite">{busy ? t('common.states.loading') : `${t('screener.follow.follow')} · ${t('common.actions.retry')}`}</span>
        </button>
    );
}

export default function FollowButtonSlot(props: Props) {
    const t = useT();
    return (
        <Suspense fallback={
            <span role="status" aria-busy="true" className="inline-flex min-h-11 w-24 items-center justify-center text-xs text-gray-400">
                <span className="sr-only">{t('screener.follow.follow')}: </span>{t('common.states.loading')}
            </span>
        }>
            <FollowControl key={props.symbol} {...props} />
        </Suspense>
    );
}
