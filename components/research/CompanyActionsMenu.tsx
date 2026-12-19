'use client';

import Link from 'next/link';
import { useState } from 'react';
import { MoreHorizontal } from 'lucide-react';

import { GuideBrainButton } from '@/components/research/GuideBrainButton';
import { DecisionJournalEntryLink } from '@/components/research/DecisionJournalEntryLink';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useT } from '@/lib/i18n/client';

const ITEM = 'flex min-h-[44px] items-center rounded-md px-2 text-sm text-teal-300 transition-colors hover:bg-gray-800/70 hover:text-teal-200 focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-teal-400 active:bg-gray-800';

/** Enlaces secundarios de la ficha en un único menú de cabecera (antes seis enlaces sueltos). */
export default function CompanyActionsMenu({ ticker, changeCount }: { ticker: string; changeCount: number }) {
    const t = encodeURIComponent(ticker);
    const tr = useT();
    // Controlado: con el Popover sin controlar, la navegación cliente no
    // desmonta el componente y el menú quedaba abierto sobre la página nueva
    // (auditorías 9/10/11). Cualquier clic dentro lo cierra.
    const [open, setOpen] = useState(false);
    return (
        <Popover open={open} onOpenChange={setOpen}>
            <PopoverTrigger asChild>
                <button
                    aria-label={tr('research.companyMenu.moreActions')}
                    className="flex size-11 items-center justify-center rounded-lg text-gray-300 transition-colors hover:bg-gray-800/70 hover:text-teal-300 focus-visible:outline-2 focus-visible:outline-teal-400 active:bg-gray-800"
                    type="button"
                >
                    <MoreHorizontal aria-hidden="true" className="h-5 w-5" />
                </button>
            </PopoverTrigger>
            <PopoverContent align="end" sideOffset={8} collisionPadding={12} className="max-h-[min(75dvh,34rem,var(--radix-popover-content-available-height))] w-[min(92vw,15rem)] overflow-y-auto overscroll-contain border-gray-700 bg-gray-900 p-2 shadow-xl">
                <nav aria-label={tr('research.companyMenu.navLabel')} className="flex flex-col [&>button]:rounded-md [&>button]:px-2 [&>button]:focus-visible:outline-2 [&>button]:focus-visible:outline-offset-[-2px] [&>button]:focus-visible:outline-teal-400" onClick={() => setOpen(false)}>
                    <GuideBrainButton ticker={ticker} />
                    <Link className={ITEM} href={`/research/${t}?view=fuentes#cambios`}>
                        {tr('research.companyMenu.whatChanged')}{changeCount ? ` (${changeCount})` : ''}
                    </Link>
                    <DecisionJournalEntryLink className={ITEM} ticker={ticker} />
                    <p className="mt-1 border-t border-gray-700/60 px-2 pb-0.5 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500">{tr('research.companyMenu.deepAnalysis')}</p>
                    <Link className={ITEM} href={`/research/${t}/informe`}>{tr('research.informe.link')}</Link>
                    <Link className={ITEM} href={`/research/${t}?view=valoracion#terminal`}>{tr('research.companyMenu.terminal')}</Link>
                    <Link className={ITEM} href={`/research/${t}?view=valoracion#supuestos`}>{tr('research.companyMenu.driverAssumptions')}</Link>
                    <Link className={ITEM} href={`/research/${t}?view=fuentes#lecciones`}>{tr('research.companyMenu.decisionLessons')}</Link>
                    <Link className={ITEM} href={`/research/${t}?view=fuentes#directiva`}>{tr('research.companyMenu.managementCredibility')}</Link>
                    <Link className={ITEM} href={`/research/${t}?view=valoracion#dilucion`}>{tr('research.companyMenu.dilution')}</Link>
                    <p className="mt-1 border-t border-gray-700/60 px-2 pb-0.5 pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500">{tr('research.companyMenu.externalSignals')}</p>
                    <Link className={ITEM} href={`/research/${t}/shorts`}>{tr('research.companyMenu.publicShorts')}</Link>
                    <Link className={ITEM} href={`/research/news?ticker=${t}`}>{tr('research.companyMenu.news')}</Link>
                    <Link className={ITEM} href={`/insider?ticker=${t}`}>{tr('research.companyMenu.insiders')}</Link>
                    <Link className={ITEM} href={`/corporate-actions?ticker=${t}`}>{tr('research.companyMenu.dividends')}</Link>
                </nav>
            </PopoverContent>
        </Popover>
    );
}
