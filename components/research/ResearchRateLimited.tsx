'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';

/**
 * A known 429 is rendered on the server, not thrown through Next's redaction.
 *
 * The countdown deadline is fixed when the server response mounts (and only
 * re-armed when the SERVER sends a new `waitSeconds`, i.e. a new lockout):
 * clicking «Reintentar» must never restart it. Before this fix the click
 * handler reset the remaining time to the full wait and bumped an `attempt`
 * counter that re-ran the deadline effect, so every click put the timer back
 * at 60 s — the exact trap reported live on 2026-12-11 (NVDA/AAPL: «cada
 * clic en Reintentar reiniciaba el contador a 60 s»). The click now only
 * marks the button as refreshing and calls `router.refresh()`; the deadline
 * keeps running. If the refresh comes back 429, the server remounts this
 * component with a fresh key and its own new deadline (see
 * `renderWithRateLimit`); that restart belongs to the server, not to the
 * click. The refreshing flag clears itself after 10 s so a refresh that
 * neither remounts nor recovers cannot leave the button dead forever.
 */
export default function ResearchRateLimited({ waitSeconds, inline = false }: { waitSeconds: number; inline?: boolean }) {
    const t = useT();
    const router = useRouter();
    const [deadline, setDeadline] = useState(() => Date.now() + waitSeconds * 1000);
    const [remaining, setRemaining] = useState(waitSeconds);
    const [refreshing, setRefreshing] = useState(false);
    useEffect(() => {
        // Solo el servidor rearma la espera (nuevo 429 con su propio
        // `waitSeconds`): el clic nunca pasa por aquí.
        setDeadline(Date.now() + waitSeconds * 1000);
        setRemaining(waitSeconds);
    }, [waitSeconds]);
    useEffect(() => {
        const timer = setInterval(() => {
            setRemaining(Math.max(0, Math.ceil((deadline - Date.now()) / 1000)));
        }, 1000);
        return () => clearInterval(timer);
    }, [deadline]);

    const waiting = remaining > 0;
    // `inline`: dentro de una página que ya tiene su <main> y su <h1>
    // (la lista del calendario), el aviso es una sección más, no otra
    // pantalla; la cuenta atrás y el reintento bloqueado son los mismos.
    const section = (
            <section role="alert" className={inline ? "rounded-lg border border-amber-800/60 bg-amber-950/20 p-4" : "rounded-lg border border-amber-800/60 bg-amber-950/20 p-6"}>
                {inline
                    ? <h2 className="text-base font-semibold text-gray-100">{t('ui.rateLimit.title')}</h2>
                    : <h1 className="text-lg font-semibold text-gray-100">{t('ui.rateLimit.title')}</h1>}
                <p className="mt-2 text-sm leading-6 text-gray-300">{t('ui.rateLimit.message')}</p>
                <Button className="mt-4 min-h-11" variant="outline" disabled={waiting || refreshing} onClick={() => {
                    if (waiting || refreshing) return;
                    setRefreshing(true);
                    router.refresh();
                    window.setTimeout(() => setRefreshing(false), 10_000);
                }}>
                    {waiting ? t('ui.rateLimit.wait', { seconds: remaining }) : refreshing ? t('ui.rateLimit.retrying') : t('ui.rootError.retry')}
                </Button>
            </section>
    );
    if (inline) return section;
    return (
        <main id="content" tabIndex={-1} className="mx-auto w-full max-w-2xl px-4 py-12">
            {section}
        </main>
    );
}
