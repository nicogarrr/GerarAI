'use client';

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { RefreshCcw } from 'lucide-react';
import { Button } from '@/components/ui/button';

const DELAY_NOTICE_MS = 12_000;
// Sondeo acotado mientras el motor publica los precios en fondo: en frío
// la primera respuesta es refreshing sin filas y antes solo cabía esperar
// o pulsar Reintentar. 8 intentos cada 4 s (~32 s, la ventana del
// limitador del proveedor); agotado, queda el reintento manual.
const POLL_INTERVAL_MS = 4_000;
const POLL_MAX_ATTEMPTS = 8;

/** Prices are being published in the background: bounded polling, then manual retry. */
export function ScreenerPricesPending({ retryHref, labels }: {
    retryHref: string;
    labels: { initial: string; delayed: string; lastRead: string; retry: string };
}) {
    const router = useRouter();
    const [delayed, setDelayed] = useState(false);
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        const timer = window.setTimeout(() => setDelayed(true), DELAY_NOTICE_MS);
        return () => window.clearTimeout(timer);
    }, []);
    useEffect(() => {
        if (attempt >= POLL_MAX_ATTEMPTS) return;
        const timer = window.setTimeout(() => {
            // Pestaña oculta: no gastar lecturas; el siguiente tick visible retoma.
            if (document.visibilityState === 'visible') router.refresh();
            setAttempt((value) => value + 1);
        }, POLL_INTERVAL_MS);
        return () => window.clearTimeout(timer);
    }, [attempt, router]);

    return (
        <div className="rounded-xl border border-gray-800 bg-surface-1/60 p-4 text-sm sm:p-6">
            <div role="status" className="space-y-2">
                <p className="font-semibold text-gray-100">
                    {delayed ? labels.delayed : labels.initial}
                </p>
                <p className="text-gray-400">{labels.lastRead}</p>
            </div>
            {/* Full navigation also works on the same URL and never prefetches. */}
            <Button asChild className="mt-4 min-h-11 px-4" variant="outline">
                <a href={retryHref}>
                    <RefreshCcw aria-hidden="true" className="h-4 w-4" />
                    {labels.retry}
                </a>
            </Button>
        </div>
    );
}
