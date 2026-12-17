'use client';

import { useEffect, useState } from 'react';
import { RefreshCcw } from 'lucide-react';
import { Button } from '@/components/ui/button';

const DELAY_NOTICE_MS = 12_000;

/** The last read was waiting for prices. No polling or automatic navigation. */
export function ScreenerPricesPending({ retryHref, labels }: {
    retryHref: string;
    labels: { initial: string; delayed: string; lastRead: string; retry: string };
}) {
    const [delayed, setDelayed] = useState(false);
    useEffect(() => {
        const timer = window.setTimeout(() => setDelayed(true), DELAY_NOTICE_MS);
        return () => window.clearTimeout(timer);
    }, []);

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
