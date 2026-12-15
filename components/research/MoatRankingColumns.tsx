'use client';

import { type ReactNode, useState, useSyncExternalStore } from 'react';

const MOBILE = '(max-width: 767px)';
const KEYS = ['evidence', 'structure', 'policy'] as const;
type Column = (typeof KEYS)[number];

function subscribe(onChange: () => void) {
    const media = window.matchMedia?.(MOBILE);
    media?.addEventListener('change', onChange);
    return () => media?.removeEventListener('change', onChange);
}

function mobile() {
    return window.matchMedia?.(MOBILE).matches ?? false;
}

/** Preferencia de esta visita: no usa localStorage ni el perfil. */
export function MoatRankingColumns({ children, labels }: {
    children: ReactNode;
    labels: Record<Column | 'button' | 'reset', string>;
}) {
    const compact = useSyncExternalStore(subscribe, mobile, () => false);
    const [choices, setChoices] = useState<Partial<Record<Column, boolean>>>({});
    const visible = (key: Column) => choices[key] ?? (key !== 'policy' || !compact);

    return <div
        className="group/moat min-w-0"
        data-moat-columns
        data-hide-moat-evidence={choices.evidence === false || undefined}
        data-hide-moat-structure={choices.structure === false || undefined}
        data-hide-moat-policy={choices.policy === false || undefined}
        data-moat-policy-default={choices.policy === undefined || undefined}
    >
        <details className="mb-2">
            <summary className="inline-flex min-h-11 cursor-pointer list-none items-center rounded-lg border border-gray-700/60 px-4 text-sm text-gray-300 hover:bg-surface-2/60 [&::-webkit-details-marker]:hidden">
                {labels.button}
            </summary>
            <div className="mt-2 w-fit max-w-full rounded-lg border border-gray-700/60 bg-surface-1 px-3 pb-2 text-sm text-gray-200">
                {KEYS.map((key) => <label key={key} className="flex min-h-11 cursor-pointer items-center gap-2">
                    <input type="checkbox" className="size-4 accent-teal-400" checked={visible(key)} onChange={(event) => {
                        const checked = event.currentTarget.checked;
                        setChoices((previous) => ({ ...previous, [key]: checked }));
                    }} />
                    {labels[key]}
                </label>)}
                <button type="button" className="min-h-11 rounded-lg border border-gray-700/60 px-3 text-sm" onClick={() => setChoices({})}>{labels.reset}</button>
            </div>
        </details>
        {children}
    </div>;
}
