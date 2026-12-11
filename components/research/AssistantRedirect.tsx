'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { queueBrainOpen, type OpenBrainDetail } from '@/lib/brain/open-brain';
import { useT } from '@/lib/i18n/client';

/**
 * Redirect del antiguo /research/assistant: la página ya no existe como tal,
 * la guía es el Cerebro. Deja el detalle en sessionStorage ANTES de navegar
 * (el Cerebro montado en el layout lo recoge sin carrera de efectos) y
 * lleva a la ficha del ticker o a /research.
 */
export function AssistantRedirect({ ticker, reviewId }: { ticker?: string; reviewId?: number }) {
    const router = useRouter();
    const t = useT();
    const href = ticker ? `/research/${encodeURIComponent(ticker)}` : '/research';
    useEffect(() => {
        const detail: OpenBrainDetail = { ...(ticker ? { ticker } : {}), ...(reviewId ? { review_id: reviewId } : {}) };
        queueBrainOpen(detail, href);
        router.replace(href);
    }, [router, href, ticker, reviewId]);
    return (
        <main id="content" tabIndex={-1} className="mx-auto flex w-full max-w-6xl flex-col gap-6 px-1 py-4 sm:px-4 sm:py-6">
            <p className="text-sm text-gray-400">
                {t('research.assistantRedirect.moved')}{' '}
                <Link className="text-teal-300 underline underline-offset-2 hover:text-teal-200" href={href}>{t('research.assistantRedirect.continue')}</Link>
            </p>
        </main>
    );
}
