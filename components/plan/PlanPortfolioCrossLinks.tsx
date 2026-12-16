'use client';

import Link from 'next/link';
import { useT } from '@/lib/i18n/client';

const LINK_CLASS =
    'inline-flex min-h-11 items-center rounded-lg text-sm font-medium text-teal-300 underline underline-offset-2 hover:text-teal-200';

/** Enlace contextual Cartera → Plan/Gastos y ahorro (superficie existente). */
export function PlanFinanceLink() {
    const t = useT();
    return (
        <Link prefetch={false} href="/plan?tab=gastos-ahorro" className={LINK_CLASS}>
            {t('plan.personalFinance.linkFromPortfolio')}
        </Link>
    );
}

/** Enlace contextual Plan/Gastos y ahorro → Cartera/Movimientos. */
export function PortfolioMovementsLink() {
    const t = useT();
    return (
        <Link prefetch={false} href="/portfolio?tab=movimientos" className={LINK_CLASS}>
            {t('plan.personalFinance.linkToPortfolio')}
        </Link>
    );
}
