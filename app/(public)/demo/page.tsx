import type { Metadata } from 'next';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import { ArrowLeft, ArrowRight, ExternalLink } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { InfoTip } from '@/components/ui/info-tip';
import { buttonVariants } from '@/components/ui/button';
import {
    MSFT_DEMO_COMPANY,
    MSFT_DEMO_DERIVED,
    MSFT_DEMO_FIGURES,
} from '@/lib/demo/msft-example';
import { isPublicSignUpOpen } from '@/lib/config/product';
import en from '@/lib/i18n/messages/en/landing.json';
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
                'inline-flex shrink-0 items-center rounded-full border px-2 py-0.5 text-xs font-semibold uppercase tracking-wide',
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

    // Simple reading first, from the same SEC figures: readable billions,
    // bars against revenue and free-cash sensitivity. Nothing invented.
    const figureValue = (key: string) =>
        MSFT_DEMO_FIGURES.find((figure) => figure.labelKey === key)?.value ?? 0;
    const revenueValue = figureValue('revenue');
    const billions = (value: number) =>
        `USD ${(value / 1_000_000_000).toLocaleString('en-US', { maximumFractionDigits: 1 })}bn`;
    const chartBars = [
        { key: 'revenue', label: 'Revenue', value: revenueValue },
        { key: 'grossProfit', label: 'Gross profit', value: figureValue('grossProfit') },
        { key: 'operatingIncome', label: 'Operating income', value: figureValue('operatingIncome') },
        { key: 'netIncome', label: 'Net income', value: figureValue('netIncome') },
        { key: 'freeCashFlow', label: 'Free cash flow (FCF)', value: derived.freeCashFlow },
    ];
    const scenarios = [
        { key: 'down', label: '20% less free cash', factor: 0.8 },
        { key: 'base', label: "The fiscal year's", factor: 1 },
        { key: 'up', label: '20% more free cash', factor: 1.2 },
    ];

    return (
        <main id="content" tabIndex={-1} className="w-full">
            <article className="container mx-auto py-8 sm:py-12">
                <LocaleBoundaryLink
                    className="inline-flex min-h-11 items-center gap-2 text-sm font-medium text-gray-400 hover:text-gray-200"
                    href="/en"
                >
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" />
                    Back to the English landing
                </LocaleBoundaryLink>

                <header className="mt-6 border-b border-gray-800 pb-6">
                    <div className="flex flex-wrap items-center gap-2">
                        <Badge className="border-teal-700/60 text-teal-200" variant="outline">
                            Public demo · sample data · no account needed
                        </Badge>
                        <span className="text-sm text-gray-400">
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
                        A GerarAI research page built only from public SEC data; every
                        figure links to its original document.
                    </p>
                </header>

                <section aria-label="Microsoft in plain words" className="mt-8">
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        Microsoft in plain words
                        <InfoTip label="Microsoft in plain words">
                            <p>
                                Price and fair value are not shown here: without a quote licensed
                                for redistribution and without growth and cost-of-capital
                                assumptions in plain sight, any figure would be invented. In the
                                signed-in page, scenario valuation shows those assumptions next
                                to the price and its time.
                            </p>
                        </InfoTip>
                    </h2>
                    <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2">
                        <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <h3 className="font-semibold text-gray-100">What it sells</h3>
                            <p className="mt-2 text-base leading-7 text-gray-300">
                                Azure cloud for companies, Microsoft 365 subscriptions (Word, Excel,
                                Teams), Windows and security, LinkedIn, Xbox gaming and Bing
                                advertising.
                            </p>
                        </div>
                        <div className="rounded-xl border border-gray-800 bg-surface-1 p-4">
                            <h3 className="font-semibold text-gray-100">How it makes money</h3>
                            <p className="mt-2 text-base leading-7 text-gray-300">
                                Mostly by charging every month or year: software subscriptions and
                                cloud usage. That makes revenue more repeatable than selling a
                                product once, although the cloud requires heavy investment in data
                                centres.
                            </p>
                        </div>
                    </div>
                    <p className="mt-4 max-w-2xl text-base leading-7 text-gray-300">
                        <span className="font-semibold text-gray-100">How to read these figures. </span>
                        Of every 100 USD it sold, {Math.round(derived.margins.net * 100)} USD
                        remained as net income and {Math.round(derived.margins.freeCashFlow * 100)}{' '}
                        USD as free cash after investing{' '}
                        {Math.round((figureValue('capex') / revenueValue) * 100)} USD in
                        infrastructure. It earns a lot on each sale, but it is also spending
                        heavily to grow in cloud and AI.
                    </p>
                    <p className="mt-2 text-sm leading-6 text-gray-400">
                        A fixed snapshot, not today&apos;s quote: fiscal year ended {fyEnd}, filed
                        with the SEC on {filed}. It teaches you to read the page; today&apos;s
                        price is not on this page.
                    </p>
                    <h3 className="mt-8 text-base font-semibold text-gray-100">
                        From what it sells to what it keeps
                    </h3>
                    <ul className="mt-3 space-y-3">
                        {chartBars.map((bar) => (
                            <li data-demo-bar={bar.key} key={bar.key}>
                                <div className="flex flex-wrap items-baseline justify-between gap-2">
                                    <span className="text-sm font-medium text-gray-300">{bar.label}</span>
                                    <span className="text-sm font-semibold tabular-nums text-gray-100">
                                        {billions(bar.value)} ·{' '}
                                        {percent.format(revenueValue ? bar.value / revenueValue : 0)}
                                    </span>
                                </div>
                                <div aria-hidden="true" className="mt-1 h-3 overflow-hidden rounded-full bg-gray-800">
                                    <div
                                        className="h-full rounded-full bg-teal-500"
                                        style={{ width: `${revenueValue ? Math.min(100, (bar.value / revenueValue) * 100) : 0}%` }}
                                    />
                                </div>
                            </li>
                        ))}
                    </ul>
                    <p className="mt-2 text-sm leading-6 text-gray-400">
                        Each bar compares the fiscal-year figure with revenue (100%).
                    </p>
                    <h3 className="mt-8 text-base font-semibold text-gray-100">Free-cash scenarios</h3>
                    <p className="mt-2 max-w-2xl text-sm leading-6 text-gray-400">
                        What free cash per share would have been if fiscal-year free cash had been
                        20% lower or higher, with the same share count. Sensitivity arithmetic, not
                        a forecast and not an estimate of what the share is worth.
                    </p>
                    <ul className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {scenarios.map((scenario) => (
                            <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" data-demo-scenario={scenario.key} key={scenario.key}>
                                <p className="text-sm font-medium text-gray-400">{scenario.label}</p>
                                <p className="mt-1 text-xl font-semibold tabular-nums text-gray-100">
                                    {(derived.freeCashFlowPerDilutedShare * scenario.factor).toLocaleString('en-US', {
                                        style: 'currency',
                                        currency: 'USD',
                                        minimumFractionDigits: 2,
                                        maximumFractionDigits: 2,
                                    })}
                                </p>
                            </li>
                        ))}
                    </ul>
                </section>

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
                        FCF = operating cash flow − capex, same fiscal year.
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
                    <h2 className="flex items-center gap-1 text-xl font-semibold text-gray-100">
                        What this demo does not show, and why
                        <InfoTip label="What this demo does not show, and why">
                            {notIncluded.map((item) => (
                                <div key={item.title}>
                                    <p className="font-semibold text-gray-100">
                                        {item.title} · Not included
                                    </p>
                                    <p>{item.body}</p>
                                </div>
                            ))}
                        </InfoTip>
                    </h2>
                </section>

                <section aria-label="Next steps" className="mt-12 border-t border-gray-800 pt-8">
                    <div className="flex flex-wrap items-center gap-3">
                        <LocaleBoundaryLink
                            className={cn(buttonVariants({ size: 'lg' }), 'h-11')}
                            href="/sign-up?lang=en"
                        >
                            {isPublicSignUpOpen() ? en.hero.ctaStart : en.hero.ctaAccess}
                            <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/ejemplo?lang=en"
                        >
                            Full example page (shares, sources, DCF inputs)
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/metodologia?lang=en"
                        >
                            Methodology
                        </LocaleBoundaryLink>
                    </div>
                    <p className="mt-6 max-w-2xl text-sm leading-6 text-gray-400">
                        Sample data from public SEC filings. Not investment advice.
                    </p>
                </section>
            </article>
        </main>
    );
}
