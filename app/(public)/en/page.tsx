import type { Metadata } from 'next';
import { LocaleBoundaryLink } from '@/components/layout/LocaleBoundaryLink';
import { ArrowRight } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import PublicLanguageSwitcher from '@/components/layout/PublicLanguageSwitcher';
import { publicPageMetadata } from '@/lib/public/public-pages';
import { cn } from '@/lib/utils';

/**
 * English landing (`/en`).
 *
 * The main landing (`/`) follows the visitor's locale cookie /
 * Accept-Language, so an English-speaking visitor arriving from a
 * directory listing or a shared link could still land on the Spanish
 * copy. This route is always English, always public (no session, see
 * `lib/auth/session-gate.ts`) and points first at the no-login demo
 * (`/demo`) instead of asking for an account up front.
 *
 * Copy is intentionally hardcoded English rather than i18n keys: the
 * route's whole purpose is a fixed language, and the surrounding public
 * shell (header/footer) still follows the visitor's locale.
 */
export const metadata: Metadata = publicPageMetadata({
    title: 'GerarAI in English: investment research with traceable sources',
    description:
        'GerarAI, at gerarai.es, keeps company evidence, valuation, versioned theses and portfolio decisions together, with a thesis community, a public API and a no-account demo. Free beta, access by request.',
    path: '/en',
    locale: 'en',
});

const CATEGORIES = [
    {
        title: 'Company research & living theses',
        body: 'Narrative, evidence-backed theses with bottlenecks, milestones and invalidation rules. Every claim keeps its document and date; theses are versioned and checked against what happens next.',
    },
    {
        title: 'Valuation with the workings shown',
        body: 'Deterministic valuation engines per company type, with calculation traces and scenario ranges. Figures are labelled official, calculated or unavailable — never presented without provenance.',
    },
    {
        title: 'Screener & moat ranking',
        body: 'Filter companies by fundamentals and competitive-moat signals, then open the underlying evidence instead of trusting a score.',
    },
    {
        title: 'Portfolio, watchlist & alerts',
        body: 'Broker-statement import with reconciliation, one reconciled figure for what you own and what it is worth, watchlists, DCA tracking, personal finances (expenses and savings with a Sankey cash-flow diagram) and alerts inside the app that reopen only on new evidence.',
    },
    {
        title: 'News & filings, tied to your theses',
        body: 'Filings (SEC/EDGAR and other public sources) and news are woven into the company page and the thesis milestones, with source and date on each item.',
    },
    {
        title: 'Brain with citations',
        body: 'Answers grounded in your portfolio, theses and knowledge library, with citations you can open and check. Optionally connect OpenRouter in one click or store your own data-source keys in Settings; without them the platform configuration is used.',
    },
    {
        title: 'Thesis community',
        body: 'Upload your thesis and choose whether it is private or public. Adopt other authors\' theses into your Brain, create your own copy, comment, like and follow authors.',
    },
    {
        title: 'Public portfolio and detail levels',
        body: 'Share your portfolio only if you turn it on, and then only position weights, never amounts. Choose Simple, Intermediate or Expert, and adjust the text size; both are saved.',
    },
    {
        title: 'API, MCP and CLI',
        body: 'A public API at gerarai.es/api/v1, a read-only MCP server with 39 tools depending on your permissions, and a terminal CLI that installs from the repository.',
    },
] as const;

const STEPS = [
    {
        title: '1. Look at the evidence',
        body: 'Open a company page: published figures with their filing, date and XBRL concept, plus calculated figures with the formula in plain sight.',
    },
    {
        title: '2. Write the thesis',
        body: 'Why you own it (or would), what could break the case, and which milestones would confirm or invalidate it — versioned as evidence arrives.',
    },
    {
        title: '3. Review against reality',
        body: 'Outcomes are checked against the forecast you recorded, so your process improves instead of your memory rewriting it.',
    },
] as const;

export default function EnglishLandingPage() {
    return (
        <main id="content" tabIndex={-1} className="w-full">
            <article className="container mx-auto py-8 sm:py-12">
                <header className="max-w-3xl">
                    <div className="flex flex-wrap items-center gap-2">
                        <Badge className="border-teal-700/60 text-teal-200" variant="outline">
                            Free beta · access by request
                        </Badge>
                        <span className="text-sm text-gray-400">
                            No card required · no billing enabled
                        </span>
                    </div>
                    <h1 className="mt-4 text-3xl font-semibold tracking-tight text-gray-50 sm:text-5xl">
                        Investment research that keeps its sources
                    </h1>
                    <p className="mt-4 text-base leading-7 text-gray-300 sm:text-lg">
                        GerarAI is a research workspace for retail investors: company
                        evidence, valuation, versioned theses and portfolio decisions in
                        one place, with every figure traceable to its document and date.
                        Built in Spain, with a full English interface.
                    </p>
                    <div className="mt-6 flex flex-wrap items-center gap-3">
                        <LocaleBoundaryLink
                            className={cn(buttonVariants({ size: 'lg' }), 'h-auto min-h-11 max-w-full whitespace-normal py-2 text-center')}
                            href="/demo?lang=en"
                        >
                            <span className="min-w-0">Try the demo — no account needed</span>
                            <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink
                            className={cn(buttonVariants({ size: 'lg', variant: 'outline' }), 'h-auto min-h-11 max-w-full whitespace-normal py-2 text-center')}
                            href="/sign-up?lang=en"
                        >
                            <span className="min-w-0">Request free beta access</span>
                        </LocaleBoundaryLink>
                    </div>
                    <p className="mt-3 text-sm text-gray-400">
                        Accounts are approved manually, in batches. The demo uses public
                        SEC data, clearly labelled, with no live quotes.
                    </p>
                </header>

                <section aria-label="What GerarAI covers" className="mt-12">
                    <h2 className="text-xl font-semibold text-gray-100 sm:text-2xl">
                        What it covers
                    </h2>
                    <ul className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                        {CATEGORIES.map((category) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                key={category.title}
                            >
                                <h3 className="text-base font-semibold text-gray-100">
                                    {category.title}
                                </h3>
                                <p className="mt-1 text-base leading-7 text-gray-400">
                                    {category.body}
                                </p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section aria-label="How it works" className="mt-12">
                    <h2 className="text-xl font-semibold text-gray-100 sm:text-2xl">
                        How it works
                    </h2>
                    <ol className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
                        {STEPS.map((step) => (
                            <li
                                className="rounded-xl border border-gray-800 bg-surface-1 p-4"
                                key={step.title}
                            >
                                <h3 className="text-base font-semibold text-gray-100">
                                    {step.title}
                                </h3>
                                <p className="mt-1 text-base leading-7 text-gray-400">{step.body}</p>
                            </li>
                        ))}
                    </ol>
                </section>

                <section aria-label="Start here" className="mt-12 border-t border-gray-800 pt-8">
                    <h2 className="text-xl font-semibold text-gray-100">Start with the demo</h2>
                    <p className="mt-2 max-w-2xl text-base leading-7 text-gray-400">
                        The public demo is a Microsoft (MSFT) research page built only from
                        public SEC filings: official figures with source and date,
                        calculated figures with their formula, and anything that needs an
                        account honestly marked as not included.
                    </p>
                    <div className="mt-4 flex flex-wrap items-center gap-3">
                        <LocaleBoundaryLink className={cn(buttonVariants({ size: 'lg' }), 'h-11')} href="/demo?lang=en">
                            Open the demo
                            <ArrowRight aria-hidden="true" className="h-4 w-4" />
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/metodologia?lang=en"
                        >
                            Read the methodology
                        </LocaleBoundaryLink>
                        <LocaleBoundaryLink
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                            href="/developers?lang=en"
                        >
                            API, MCP and CLI documentation
                        </LocaleBoundaryLink>
                        {/* Acción explícita de idioma (misma que el selector
                            de la cabecera): escribe la preferencia ES y cruza
                            a la portada. Un enlace pasivo a «/» aterrizaba en
                            inglés con preferencia EN (revisión QA 2026-12-16). */}
                        <PublicLanguageSwitcher
                            locale="en"
                            label="Versión en español"
                            ariaLabel="Cambiar el idioma a español e ir a la portada"
                            className="inline-flex min-h-11 items-center px-2 text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                        />
                    </div>
                    <p className="mt-6 max-w-2xl text-base leading-7 text-gray-400">
                        GerarAI is a research tool, not a broker and not financial advice:
                        it places no orders and makes no promise of returns. Market data
                        may be delayed, incomplete or wrong, and AI-generated text can
                        contain mistakes. Do your own research before deciding.
                    </p>
                </section>
            </article>
        </main>
    );
}
