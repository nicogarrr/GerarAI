import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowLeft, ArrowRight, ExternalLink } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import {
    MSFT_DEMO_COMPANY,
    MSFT_DEMO_DERIVED,
    MSFT_DEMO_FIGURES,
} from '@/lib/demo/msft-example';
import { publicPageMetadata } from '@/lib/public/public-pages';
import { cn } from '@/lib/utils';

/**
 * Public demo (`/demo`), usable without an account.
 *
 * English entry point to the same labelled sample data as `/ejemplo`
 * (Microsoft figures from public SEC filings, see
 * `lib/demo/msft-example.ts`): official figures keep their filing and
 * date, calculated figures show their formula, and anything that needs
 * an account or a market-data licence (live quotes, DCF valuation,
 * thesis) is marked as not included instead of being simulated. The
 * full research-page example, with shares and sources, lives at
 * `/ejemplo`.
 */
export const metadata: Metadata = publicPageMetadata({
    title: 'Demo: Microsoft (MSFT) research page, no account needed',
    description:
        'Public GerarAI demo built from SEC filings: every figure labelled official or calculated, with source and date. No live quotes, no sign-up required.',
    path: '/demo',
    locale: 'en',
});

const FIGURE_LABELS: Record<string, string> = {
    revenue: 'Revenue',
    grossProfit: 'Gross profit',
    operatingIncome: 'Operating income',
    netIncome: 'Net income',
    operatingCashFlow: 'Net cash from operating activities',
    capex: 'Payments to acquire property, plant and equipment',
    assets: 'Total assets',
};

const OFFICIAL_CHIP = 'border-teal-800/70 bg-teal-950/40 text-teal-300';
const CALCULATED_CHIP = 'border-sky-800/70 bg-sky-950/40 text-sky-300';
const NO_DATA_CHIP = 'border-gray-700 bg-surface-2/80 text-gray-400';

const usd = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    maximumFractionDigits: 0,
});
const percent = new Intl.NumberFormat('en-US', {
    style: 'percent',
    maximumFractionDigits: 1,
});
const longDate = new Intl.DateTimeFormat('en-US', {
    dateStyle: 'long',
    timeZone: 'UTC',
});

function chip(className: string, label: string) {
    return (
        <span
            className={cn(
                'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide',
                className,
            )}
        >
            {label}
        </span>
    );
}

export default function PublicDemoPage() {
    const company = MSFT_DEMO_COMPANY;
    const derived = MSFT_DEMO_DERIVED;
    const filed = longDate.format(new Date(`${MSFT_DEMO_FIGURES[0].filed}T00:00:00Z`));
    const fyEnd = longDate.format(new Date(`${MSFT_DEMO_FIGURES[0].periodEnd}T00:00:00Z`));

    const margins = [
        { key: 'gross', label: 'Gross margin / revenue', value: derived.margins.gross },
        { key: 'operating', label: 'Operating margin / revenue', value: derived.margins.operating },
        { key: 'net', label: 'Net margin / revenue', value: derived.margins.net },
        { key: 'fcf', label: 'FCF margin / revenue', value: derived.margins.freeCashFlow },
    ];

    const notIncluded = [
        {
            title: 'Live quote',
            body: 'This demo is a fixed snapshot of SEC filings. It contains no real-time or delayed market price, and does not pretend to.',
        },
        {
            title: 'DCF valuation',
            body: 'You can see the inputs (FCF and margins) and their formulas, but the valuation itself — growth and WACC assumptions, scenario range — lives in the account workspace.',
        },
        {
            title: 'Investment thesis',
            body: 'No thesis, recommendation or price target is shown here. GerarAI is research tooling, not financial advice.',
        },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full">
            <article className="container mx-auto py-8 sm:py-12">
                <Link
                    className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-gray-400 hover:text-gray-200"
                    href="/en"
                >
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    GerarAI in English
                </Link>

                <header className="mt-6 border-b border-gray-800 pb-6">
                    <div className="flex flex-wrap items-center gap-2">
                        <Badge className="border-teal-700/60 text-teal-200" variant="outline">
                            Public demo · sample data · no account needed
                        </Badge>
                        {chip(OFFICIAL_CHIP, 'Official')}
                        <span className="text-xs text-gray-400">
                            Source: SEC EDGAR · 10-K filed {filed}
                        </span>
                    </div>
                    <h1 className="mt-3 text-3xl font-semibold tracking-tight text-gray-50 sm:text-4xl">
                        {company.name}
                    </h1>
                    <p className="mt-1 font-mono text-sm text-gray-400">
                        {company.ticker} · {company.exchange} · {company.currency}
                    </p>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-300">
                        This is what a GerarAI research page looks like, built only from
                        public SEC data. Every figure links to its original document and
                        states its date; anything the public page cannot honestly show is
                        labelled as not included.
                    </p>
                </header>

                <section aria-label={`Published figures, fiscal year ended ${fyEnd}`} className="mt-8">
                    <h2 className="text-xl font-semibold text-gray-100">
                        Published figures: fiscal year ended {fyEnd}
                    </h2>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        {MSFT_DEMO_FIGURES.map((figure) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                data-demo-figure={figure.labelKey}
                                key={figure.labelKey}
                            >
                                <div className="flex items-start justify-between gap-3">
                                    <p className="text-sm font-medium text-gray-400">
                                        {FIGURE_LABELS[figure.labelKey] ?? figure.labelKey}
                                    </p>
                                    {chip(OFFICIAL_CHIP, 'Official')}
                                </div>
                                <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                    {usd.format(figure.value)}
                                </p>
                                <p className="mt-1 text-xs text-gray-400">
                                    {figure.form} filed{' '}
                                    {longDate.format(new Date(`${figure.filed}T00:00:00Z`))} ·
                                    XBRL concept: {figure.concept}
                                </p>
                                <a
                                    className="mt-2 inline-flex min-h-11 items-center gap-1.5 text-sm font-medium text-teal-300 hover:text-teal-200"
                                    href={figure.sourceUrl}
                                    rel="noopener noreferrer"
                                    target="_blank"
                                >
                                    View document at the SEC
                                    <ExternalLink aria-hidden="true" className="h-3.5 w-3.5" />
                                </a>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label="Calculated from the 10-K" className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        Calculated from the 10-K: FCF and margins
                    </h2>
                    <p className="mt-2 max-w-2xl text-sm leading-6 text-gray-400">
                        Microsoft does not publish these figures: GerarAI calculates them in
                        code from the official figures above, with the formula in plain
                        sight. FCF = operating cash flow − capex, same fiscal year.
                    </p>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <li className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <div className="flex items-start justify-between gap-3">
                                <p className="text-sm font-medium text-gray-400">
                                    Free cash flow (FCF)
                                </p>
                                {chip(CALCULATED_CHIP, 'Calculated')}
                            </div>
                            <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                {usd.format(derived.freeCashFlow)}
                            </p>
                            <p className="mt-1 text-xs text-gray-400">
                                FCF per diluted share:{' '}
                                {derived.freeCashFlowPerDilutedShare.toLocaleString('en-US', {
                                    style: 'currency',
                                    currency: 'USD',
                                    minimumFractionDigits: 2,
                                    maximumFractionDigits: 2,
                                })}
                            </p>
                        </li>
                        {margins.map((margin) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                key={margin.key}
                            >
                                <div className="flex items-start justify-between gap-3">
                                    <p className="text-sm font-medium text-gray-400">
                                        {margin.label}
                                    </p>
                                    {chip(CALCULATED_CHIP, 'Calculated')}
                                </div>
                                <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100 sm:text-2xl">
                                    {percent.format(margin.value)}
                                </p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label="What this demo does not show" className="mt-10">
                    <h2 className="text-xl font-semibold text-gray-100">
                        What this demo does not show, and why
                    </h2>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {notIncluded.map((item) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                key={item.title}
                            >
                                <div className="flex items-start justify-between gap-3">
                                    <h3 className="text-base font-semibold text-gray-100">
                                        {item.title}
                                    </h3>
                                    {chip(NO_DATA_CHIP, 'Not included')}
                                </div>
                                <p className="mt-1 text-sm leading-6 text-gray-400">{item.body}</p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label="Next steps" className="mt-12 border-t border-gray-800 pt-8">
                    <div className="flex flex-wrap items-center gap-3">
                        <Link
                            className={cn(buttonVariants({ size: 'lg' }), 'h-11')}
                            href="/sign-up"
                        >
                            Request free beta access
                            <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </Link>
                        <Link
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/ejemplo"
                        >
                            Full example page (shares, sources, DCF inputs)
                        </Link>
                        <Link
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/metodologia"
                        >
                            Methodology
                        </Link>
                    </div>
                    <p className="mt-6 max-w-2xl text-xs leading-5 text-gray-500">
                        Sample data for illustration only, from public SEC filings. Not
                        investment advice and no promise of returns. GerarAI is a research
                        tool: it places no orders and the decisions are yours.
                    </p>
                </section>
            </article>
        </main>
    );
}
