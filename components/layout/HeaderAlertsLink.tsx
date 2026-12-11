'use client';

import { Bell } from 'lucide-react';
import { usePathname } from 'next/navigation';
import IntentLink from '@/components/layout/IntentLink';

export default function HeaderAlertsLink({ label }: { label: string }) {
    const current = usePathname() === '/alerts';
    return (
        <IntentLink href="/alerts" aria-current={current ? 'page' : undefined} aria-label={label} title={label} className="flex h-11 w-11 items-center justify-center rounded-lg border border-transparent text-gray-400 transition-colors hover:border-gray-700/70 hover:bg-surface-2/80 hover:text-teal-300 aria-[current=page]:border-gray-700/70 aria-[current=page]:bg-surface-2 aria-[current=page]:text-gray-100">
            <Bell aria-hidden="true" className="h-5 w-5" />
        </IntentLink>
    );
}
