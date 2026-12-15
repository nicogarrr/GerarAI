'use client';

import { useCallback, useEffect, useState } from 'react';
import { Headphones, Loader2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

type AudioState = 'loading' | 'ready' | 'pending' | 'missing' | 'unpublished' | 'error' | 'unverified';

type Props = { ticker: string; version: number | null; sharedPublishedVersion?: number | null };

/** Never reuse generation eligibility from another ticker or thesis version. */
export default function ThesisAudioPlayer(props: Props) {
    return <AudioForVersion key={JSON.stringify([props.ticker, props.version])} {...props} />;
}

/** Play confirmed audio; poll only while the backend says generation is pending. */
function AudioForVersion({ ticker, version, sharedPublishedVersion = null }: Props) {
    const t = useT();
    const base = `/api/thesis/${encodeURIComponent(ticker)}/audio`;
    const query = version === null ? '' : `?version=${version}`;
    const [state, setState] = useState<AudioState>('loading');
    const [requesting, setRequesting] = useState(false);
    const [pollCycle, setPollCycle] = useState(0);

    const refresh = useCallback(async (): Promise<AudioState> => {
        try {
            const res = await fetch(`${base}/status${query}`, { cache: 'no-store', signal: AbortSignal.timeout(15_000) });
            if (!res.ok) return 'unverified';
            const body = (await res.json()) as { state?: AudioState; hasKey?: boolean };
            if (body.state === 'missing' && body.hasKey === false) return 'unpublished';
            if (body.hasKey === true && body.state && ['ready', 'pending', 'missing', 'error'].includes(body.state)) {
                return body.state;
            }
            return 'unverified';
        } catch {
            return 'unverified';
        }
    }, [base, query]);

    useEffect(() => {
        let cancelled = false;
        let timer: ReturnType<typeof setTimeout> | undefined;
        const tick = async () => {
            const next = await refresh();
            if (cancelled) return;
            setState(next);
            if (next === 'pending') timer = setTimeout(tick, 5000);
        };
        void tick();
        return () => {
            cancelled = true;
            if (timer) clearTimeout(timer);
        };
    }, [refresh, version, pollCycle]);

    function checkStatus() {
        setState('loading');
        setPollCycle(cycle => cycle + 1);
    }

    async function generate() {
        if (requesting || (state !== 'missing' && state !== 'error')) return;
        setRequesting(true);
        try {
            const res = await fetch(`${base}${query}`, { method: 'POST', signal: AbortSignal.timeout(30_000) });
            setState(res.ok ? 'pending' : 'unverified');
            // El sondeo inicial acaba en missing/error. Reiniciarlo tras el POST
            // permite llegar a ready sin tener que recargar la página.
            if (res.ok) setPollCycle(cycle => cycle + 1);
        } catch {
            setState('unverified');
        } finally {
            setRequesting(false);
        }
    }

    return (
        <div aria-label={t('research.thesisAudio.group')} className="flex flex-wrap items-center gap-3" role="group">
            <span className="inline-flex items-center gap-2 text-sm font-medium text-gray-200">
                <Headphones className="h-4 w-4" />{t('research.thesisAudio.group')}
            </span>
            {state === 'ready' ? (
                <audio className="h-10 max-w-full" controls key={version ?? 'latest'} onError={() => setState('unverified')} preload="none" src={`${base}${query}`} />
            ) : state === 'pending' ? (
                <span className="inline-flex flex-wrap items-center gap-2 text-sm text-gray-400" role="status">
                    <Loader2 aria-hidden="true" className="h-4 w-4 animate-spin" />
                    <span>
                        {t('research.thesisAudio.generating')}
                        <span className="block text-xs text-gray-500">{t('research.thesisAudio.generatingHint')}</span>
                    </span>
                </span>
            ) : state === 'missing' ? (
                <Button disabled={requesting} onClick={generate} type="button" variant="outline">{t('research.thesisAudio.generate')}</Button>
            ) : state === 'unpublished' ? (
                <span className="text-sm text-gray-400">{sharedPublishedVersion === null ? t('research.thesisAudio.unpublished') : t('research.thesisAudio.unpublishedShared', { version: sharedPublishedVersion })}</span>
            ) : state === 'error' ? (
                <>
                    <span className="text-sm text-red-300">{t('research.thesisAudio.failed')}</span>
                    <Button disabled={requesting} onClick={generate} type="button" variant="outline"
                        title={t('research.thesisAudio.generate')}>{t('research.thesisAudio.retry')}</Button>
                </>
            ) : state === 'unverified' ? (
                <>
                    <span role="status" className="text-sm text-gray-300">{t('watchlist.dca.fmt.unknownText')}</span>
                    <Button onClick={checkStatus} type="button" variant="outline">{t('research.thesisGenerate.checkNow')}</Button>
                </>
            ) : null}
        </div>
    );
}
