'use client';

import { useEffect, useRef, useState } from 'react';
import { ChevronDown, X } from 'lucide-react';
import Image from 'next/image';
import Link from 'next/link';
import { HELP_JOURNEYS, helpMatches, journeyKeys, normalizeHelpQuery } from '@/lib/help/journeys';
import { glossaryEntry, type GlossaryKey } from '@/lib/glossary';
import { GLOSSARY_KEYS } from '@/lib/glossary-keys.generated';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useT } from '@/lib/i18n/client';
import { ONBOARDING_RESHOW_PARAM } from '@/lib/home/onboarding-completion';
import FeedbackForm from '@/components/support/FeedbackForm';
import { EmptyState } from '@/components/ui/empty-state';

export default function HelpTabs({ signedIn = false, supportEmailDisplay = '' }: { signedIn?: boolean; supportEmailDisplay?: string } = {}) {
  const t = useT();
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState('faq');
  const search = useRef<HTMLInputElement>(null);
  const [anchor, setAnchor] = useState<{ id: string } | null>(null);

  // Un enlace puede apuntar a otro panel o a un recorrido oculto por el filtro.
  // El destino recibe el foco una vez que Radix ha montado el panel correcto.
  function openSection(hash: string) {
    const target = hash.startsWith('docs-') ? 'api' : hash === 'contacto' ? 'community'
      : hash === 'recorridos' || hash.startsWith('recorrido-') ? 'faq' : null;
    if (!target) return;
    setQuery('');
    setTab(target);
    setAnchor({ id: hash });
  }
  useEffect(() => {
    const openFromHash = () => openSection(window.location.hash.slice(1));
    openFromHash();
    window.addEventListener('hashchange', openFromHash);
    return () => window.removeEventListener('hashchange', openFromHash);
  }, []);
  useEffect(() => {
    if (!anchor) return;
    const frame = requestAnimationFrame(() => {
      const target = document.getElementById(anchor.id);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView({ block: 'start' });
    });
    return () => cancelAnimationFrame(frame);
  }, [anchor]);

  const modules = [
    { href: '/research', title: t('help.modules.item0.title'), text: t('help.modules.item0.text') },
    { href: '/research', title: t('help.modules.item1.title'), text: t('help.modules.item1.text') },
    { href: '/portfolio', title: t('help.modules.item2.title'), text: t('help.modules.item2.text') },
    { href: '/risk', title: t('help.modules.item3.title'), text: t('help.modules.item3.text') },
    { href: '/screener', title: t('help.modules.item4.title'), text: t('help.modules.item4.text') },
    { href: '/propicks', title: t('help.modules.item5.title'), text: t('help.modules.item5.text') },
    { href: '/alerts', title: t('help.modules.item6.title'), text: t('help.modules.item6.text') },
    { href: '/insider', title: t('help.modules.item7.title'), text: t('help.modules.item7.text') },
    { href: '/knowledge', title: t('help.modules.item8.title'), text: t('help.modules.item8.text') },
    { href: '/watchlist', title: t('help.modules.item9.title'), text: t('help.modules.item9.text') },
    { href: '/metodologia', title: t('help.modules.item10.title'), text: t('help.modules.item10.text') }
  ];
  const faqs = [
    { question: t('help.faqs.item0.question'), answer: t('help.faqs.item0.answer') },
    { question: t('help.faqs.item1.question'), answer: t('help.faqs.item1.answer') },
    { question: t('help.faqs.item2.question'), answer: t('help.faqs.item2.answer') },
    { question: t('help.faqs.item3.question'), answer: t('help.faqs.item3.answer') },
    { question: t('help.faqs.item4.question'), answer: t('help.faqs.item4.answer') },
    { question: t('help.faqs.item5.question'), answer: t('help.faqs.item5.answer') },
    { question: t('help.faqs.item6.question'), answer: t('help.faqs.item6.answer') },
    { question: t('help.faqs.item7.question'), answer: t('help.faqs.item7.answer') },
    { question: t('help.faqs.item8.question'), answer: t('help.faqs.item8.answer') },
    { question: t('help.faqs.item9.question'), answer: t('help.faqs.item9.answer') }
  ];
  const journeys = HELP_JOURNEYS.map((journey) => {
    const keys = journeyKeys(journey.id);
    const item = { ...journey, title: t(keys.title), goal: t(keys.goal), steps: [t(keys.step1), t(keys.step2), t(keys.step3)], cta: t(keys.cta) };
    return item;
  }).filter((j) => helpMatches(query, `${j.title} ${j.goal} ${j.steps.join(' ')} ${j.keywords}`));
  const searching = query.trim().length > 0;
  // El glosario solo se pinta al buscar. No hay que traducirlo al abrir Ayuda.
  const normalizedQuery = normalizeHelpQuery(query).replace(/\s+/g, ' ');
  const glossary = searching ? (Object.keys(GLOSSARY_KEYS) as GlossaryKey[])
    .map((key) => {
      const entry = glossaryEntry(key, t);
      const title = normalizeHelpQuery(entry.term);
      // Los títulos como «WACC (coste medio ponderado de capital)» tienen
      // dos nombres exactos; «DCF» en la descripción es solo una mención.
      const parts = title.match(/^(.+?) \((.+)\)$/);
      const exact = title === normalizedQuery || parts?.[1] === normalizedQuery || parts?.[2] === normalizedQuery;
      return { key, ...entry, exact };
    })
    .filter((entry) => helpMatches(query, `${entry.term} ${entry.short}`))
    .sort((a, b) => Number(b.exact) - Number(a.exact)) : [];
  const matchedFaqs = faqs.filter((faq) => helpMatches(query, `${faq.question} ${faq.answer}`));
  const sections = searching ? [
    { id: 'docs-inicio', label: t('help.tabDocs'), text: t('help.docsSubtitle') },
    { id: 'docs-primeros-pasos', label: t('help.docsIndexFirst'), text: t('help.firstStepsTitle') },
    { id: 'docs-modulos', label: t('help.moduleGuideTitle'), text: modules.map((m) => m.title).join(' ') },
    { id: 'docs-glosario', label: t('help.glossaryTitle'), text: t('help.glossary.text') },
    { id: 'contacto', label: t('help.tabContact'), text: t('help.supportTitle') },
  ].filter((section) => helpMatches(query, `${section.label} ${section.text}`)) : [];
  const resultCount = journeys.length + glossary.length + matchedFaqs.length + sections.length;
  const noResults = searching && resultCount === 0;
  const exactGlossary = glossary.some((entry) => entry.exact);
  const glossaryResults = glossary.length > 0 ? (
    <div className="my-4 rounded-lg border bg-gray-800 p-5">
      <h2 className="font-semibold text-gray-100">{t('help.glossaryListTitle')}</h2>
      <dl className="mt-3 space-y-3">
        {glossary.map((entry) => (
          <div key={entry.key}>
            <dt className="text-base font-semibold text-teal-300">{entry.term}</dt>
            <dd className="text-base leading-7 text-gray-200">{entry.short}</dd>
          </div>
        ))}
      </dl>
    </div>
  ) : null;
  // Solo antes de enlaces a la aplicación. Contacto y las búsquedas sin
  // recorridos no necesitan ni un aviso de acceso ni las acciones de Inicio.
  const context = (
    <div className="my-4 space-y-2 text-sm leading-6 text-gray-300">
      {signedIn ? (<>
        <p>{t('help.session.active')}</p>
        <div className="flex flex-wrap gap-x-4" title={t('help.tourNote')}>
          <Link href="/inicio?tour=1" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
            {t('help.tourReplay')}
          </Link>
          <Link href={`/inicio?${ONBOARDING_RESHOW_PARAM}=1`} className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
            {t('help.onboardingReplay')}
          </Link>
        </div>
      </>) : null}
      {signedIn ? null : (
        <p className="rounded-xl border border-gray-700/60 bg-surface-1 px-4 py-3">
          {t('help.login.prefix')}{' '}<span className="text-gray-100">research</span>,{' '}
          <span className="text-gray-100">{t('help.login.portfolio')}</span>,{' '}<span className="text-gray-100">{t('help.login.risk')}</span>,{' '}
          <span className="text-gray-100">ProPicks</span>,{' '}<span className="text-gray-100">{t('help.login.alerts')}</span>,{' '}
          <span className="text-gray-100">insiders</span>,{' '}<span className="text-gray-100">watchlist</span>{' '}{t('help.login.and')}{' '}
          <span className="text-gray-100">{t('help.login.export')}</span>{' '}{t('help.login.description')}{' '}
          <strong className="text-gray-100">{t('help.login.required')}</strong>{t('help.login.public')}
        </p>
      )}
      <div className="flex flex-wrap gap-x-4">
        {tab === 'faq' && !searching && (
          <a href="#recorridos" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
            {t('help.journeysTitle')}
          </a>
        )}
        <Link href="/metodologia" title={t('help.methodologyQuestion')} className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
          {t('help.methodologyLink')}
        </Link>
      </div>
    </div>
  );

  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-4xl px-4 py-6 sm:py-12">
      {/* Con sesión, Ayuda no pierde el marco de la app: vuelta directa a
          las secciones principales sin pasar por la landing pública
          (auditoría 2026-12-15). */}
      {signedIn && (
        <nav aria-label={t('help.appNavAria')} className="mb-5 flex flex-wrap gap-2">
          {[
            { href: '/inicio', label: t('nav.items.inicio') },
            { href: '/portfolio', label: t('nav.portfolio') },
            { href: '/research', label: t('nav.research') },
            { href: '/watchlist', label: t('nav.items.watchlist') },
            { href: '/alerts', label: t('nav.items.alertas') },
          ].map((item) => (
            <Link key={item.href} href={item.href} className="inline-flex min-h-11 items-center rounded-lg border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:border-teal-500/40 hover:text-teal-200">
              {item.label}
            </Link>
          ))}
        </nav>
      )}
      <div className="mb-5 text-left sm:mb-8 sm:text-center">
        <h1 className="text-3xl font-bold text-gray-100 sm:text-5xl">{t('help.title')}</h1>
        <p className="mt-2 text-base leading-6 text-gray-300 sm:text-xl sm:leading-9">
          {t('help.subtitle')}
        </p>
      </div>

      {/* Buscador siempre visible, no solo en la pestaña FAQ. */}
        <div role="search">
          <div className="mb-2 flex min-h-11 items-center justify-between gap-2">
            <label htmlFor="help-search" className="text-base font-medium text-gray-100">{t('help.searchLabel')}</label>
            {/* One shortcut: when the search matches Contact, the link belongs
                in the results after the input. Keep the label row stable. */}
            {!sections.some(({ id }) => id === 'contacto') && (
              <a
                href="#contacto"
                onClick={(event) => { if (event.currentTarget.hash === window.location.hash) openSection('contacto'); }}
                className="inline-flex min-h-11 shrink-0 items-center rounded-lg border border-teal-500/40 px-3 text-sm font-medium text-teal-300 hover:border-teal-400 hover:text-teal-200"
              >
                {t('help.tabContact')}
              </a>
            )}
          </div>
          <div className="relative">
            <input
              ref={search}
              id="help-search"
              type="search"
              value={query}
              onChange={(event) => { setQuery(event.target.value); if (event.target.value.trim()) setTab('faq'); }}
              placeholder={t('help.searchPlaceholder')}
              className="min-h-12 w-full rounded-xl border border-gray-700 bg-gray-800 py-3 pl-4 pr-12 text-base text-gray-100 placeholder:text-gray-400 focus:border-teal-500 focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-search-cancel-button]:hidden"
            />
            {query && (
              <button
                type="button"
                aria-label={t('help.searchClear')}
                onClick={() => { setQuery(''); search.current?.focus(); }}
                className="absolute inset-y-0 right-1 my-auto inline-flex size-11 items-center justify-center rounded-lg text-gray-200 hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-ring"
              >
                <X aria-hidden="true" className="size-5" />
              </button>
            )}
          </div>
          <div role="status">
            {noResults && <EmptyState className="mt-4 py-6" title={t('help.searchEmpty')} />}
            {searching && !noResults && (
              <span className="sr-only">{resultCount === 1 ? t('help.searchResultOne') : t('help.searchResultMany', { count: resultCount })}</span>
            )}
          </div>
          {exactGlossary && tab === 'faq' && glossaryResults}
          {sections.length > 0 && (
            <ul className="mt-3 flex flex-wrap gap-x-4">
              {sections.map(({ id, label }) => (
                <li key={id}>
                  <a
                    href={`#${id}`}
                    className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200"
                    onClick={(event) => {
                      // Al volver desde otra pestaña el enlace puede tener
                      // el mismo hash: el navegador no emitirá hashchange.
                      if (event.currentTarget.hash === window.location.hash) openSection(id);
                    }}
                  >
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </div>

      <Tabs
        value={tab}
        onValueChange={(nextTab) => {
          setQuery('');
          setTab(nextTab);
        }}
        className="w-full min-w-0"
      >
        <TabsList
          tabIndex={0}
          aria-label={t('help.tabsAria')}
          className="mb-3 border-gray-700 bg-gray-800 text-gray-300"
        >
          <TabsTrigger
            value="faq"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2 sm:px-3 data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            FAQs
          </TabsTrigger>
          <TabsTrigger
            value="api"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2 sm:px-3 data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            {t('help.tabDocs')}
          </TabsTrigger>
          <TabsTrigger
            value="community"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap px-2 sm:px-3 data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            {t('help.tabContact')}
          </TabsTrigger>
        </TabsList>

        {/* FAQ Tab */}
        <TabsContent value="faq">
          {!searching || (!signedIn && journeys.length > 0) ? context : null}
          {matchedFaqs.length > 0 && (
            <section className="my-6">
              <h2 className="mb-3 text-2xl font-semibold text-gray-100">{t('help.faqTitle')}</h2>
              <div className="divide-y divide-gray-700/60 rounded-2xl border border-gray-700/60 bg-surface-1">
                {matchedFaqs.map((faq) => (
                  <details key={faq.question} open={searching} className="group">
                    <summary className="cursor-pointer list-none rounded-lg px-4 focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                      <h3 className="flex min-h-11 items-center justify-between gap-3 py-3 text-base font-semibold text-gray-100">
                        {faq.question}
                        <ChevronDown aria-hidden="true" className="size-4 shrink-0 text-teal-300 group-open:rotate-180" />
                      </h3>
                    </summary>
                    <p className="px-4 pb-4 text-base leading-7 text-gray-200">{faq.answer}</p>
                  </details>
                ))}
              </div>
            </section>
          )}
          {journeys.length > 0 && (
            <section id="recorridos" tabIndex={-1} aria-label={t('help.journeysTitle')} className="mb-6 scroll-mt-24">
              <h2 className="mt-5 text-2xl font-semibold text-gray-100">{t('help.journeysTitle')}</h2>
              <p className="mt-2 text-base leading-7 text-gray-400">{t('help.journeysSubtitle')}</p>
              <div className="mt-6 grid gap-4 md:grid-cols-2">
                {journeys.map((journey) => (
                  <article key={journey.id} id={`recorrido-${journey.id}`} tabIndex={-1} className="scroll-mt-24 rounded-2xl border border-gray-700/60 bg-surface-1 p-5 sm:p-6">
                    <h3 className="text-lg font-semibold text-gray-100">{journey.title}</h3>
                    <p className="mt-2 text-base leading-7 text-gray-300">{journey.goal}</p>
                    <details className="mt-3" open={searching}>
                      <summary aria-label={`${t('help.journeysStepsToggle')}: ${journey.title}`} className="inline-flex min-h-11 cursor-pointer items-center text-base font-medium text-teal-300">{t('help.journeysStepsToggle')}</summary>
                      <ol className="mt-3 list-decimal space-y-2.5 pl-6 text-base leading-7 text-gray-200">
                        {journey.steps.map((step) => <li key={step}>{step}</li>)}
                      </ol>
                    </details>
                    <Link href={journey.href} className="mt-2 inline-flex min-h-11 items-center text-base font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">
                      {journey.cta}
                    </Link>
                  </article>
                ))}
              </div>
            </section>
          )}
          {!exactGlossary && glossaryResults}
          {!searching && (
            <div className="grid gap-6 md:grid-cols-3">
              <div className="rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
                <h2 className="text-lg font-semibold text-blue-500 mb-2">{t('help.learnTitle')}</h2>
                <p className="text-base leading-7 text-gray-200">
                  {t('help.learnText')}
                </p>
              </div>

              <div className="rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
                <h2 className="text-lg font-semibold text-green-500 mb-2">{t('help.supportTitle')}</h2>
                <p className="text-base leading-7 text-gray-200">
                  {t('help.supportText')}
                </p>
                <a href="#contacto" onClick={(event) => { if (event.currentTarget.hash === window.location.hash) openSection('contacto'); }} className="mt-2 inline-flex min-h-11 items-center text-base text-teal-300 underline underline-offset-4 hover:text-teal-300">
                  {t('help.supportLink')}
                </a>
              </div>

              <div className="rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
                <h2 className="text-lg font-semibold text-purple-400 mb-2">{t('help.sourcedTitle')}</h2>
                <p className="text-base leading-7 text-gray-200">
                  {t('help.sourcedText')}
                </p>
              </div>
            </div>
          )}
        </TabsContent>

        {/* Documentation Tab */}
        <TabsContent value="api" className="mt-0">
          <div className="space-y-8">
            <div id="docs-inicio" tabIndex={-1} className="mb-8 scroll-mt-24">
              <h2 className="text-3xl font-bold text-gray-100 mb-4">{t('help.docsTitle')}</h2>
              <p className="mb-4 text-lg leading-8 text-gray-200 sm:text-xl sm:leading-9">
                {t('help.docsSubtitle')}
              </p>
              <nav aria-label={t('help.docsIndexAria')} className="flex flex-wrap gap-x-4 gap-y-1 text-base">
                <a href="#docs-primeros-pasos" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexFirst')}</a>
                <a href="#docs-modulos" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexModules')}</a>
                <a href="#docs-glosario" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexGlossary')}</a>
              </nav>
              {context}
              <figure className="mt-6 overflow-hidden rounded-2xl border border-gray-700/60 bg-surface-1">
                <Image
                  alt={t('help.docsShotAlt')}
                  className="block h-auto w-full"
                  height={900}
                  sizes="(min-width: 1024px) 896px, 100vw"
                  src="/landing/ficha-pc.png"
                  width={1440}
                />
                <figcaption className="px-5 py-3 text-sm leading-6 text-gray-400">{t('help.docsShotCaption')}</figcaption>
              </figure>
            </div>

            {/* Primeros pasos */}
            <section id="docs-primeros-pasos" tabIndex={-1} className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
              <h2 className="text-2xl font-semibold text-gray-100 mb-4">{t('help.firstStepsTitle')}</h2>
              <ol className="space-y-4 text-base leading-7 text-gray-200">
                <li><strong className="text-teal-400">{t('help.firstSteps.importTitle')}</strong>{' '}
                {t('help.steps.in')}{' '}<Link href="/portfolio" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300 sm:min-h-0">{t('help.firstSteps.importLink')}</Link>{': '}{t('help.firstSteps.importText')}</li>
                <li><strong className="text-teal-400">{t('help.steps.thesis')}</strong>{' '}
                {t('help.steps.in')}{' '}<Link href="/research" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300 sm:min-h-0">Research</Link>{' '}{t('help.steps.thesisText')}{' '}
                <Link href="/export" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300 sm:min-h-0">/export</Link>{' '}{t('help.steps.exportText')}</li>
                <li><strong className="text-teal-400">{t('help.steps.valuation')}</strong>{' '}{t('help.steps.valuationText')}</li>
                <li><strong className="text-teal-400">{t('help.steps.decision')}</strong>{' '}{t('help.steps.decisionText')}</li>
                <li>
                  <strong className="text-teal-400">{t('help.firstSteps.evidenceTitle')}</strong>{' '}
                  {t('help.firstSteps.evidenceText')}{' '}
                  <Link href="/knowledge?tab=subir" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300 sm:min-h-0">{t('help.firstSteps.evidenceLink')}</Link>
                </li>
                <li>
                  <strong className="text-teal-400">{t('help.firstSteps.taxTitle')}</strong>{' '}
                  {t('help.steps.in')}{' '}<Link href="/taxes" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300 sm:min-h-0">{t('help.firstSteps.taxLink')}</Link>{': '}{t('help.firstSteps.taxText')}
                </li>
              </ol>
            </section>

            {/* Guía por módulo */}
            <section id="docs-modulos" tabIndex={-1} className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
              <h2 className="text-2xl font-semibold text-gray-100 mb-4">{t('help.moduleGuideTitle')}</h2>
              <div className="grid md:grid-cols-2 gap-4">
                {modules.map((module) => (
                  <div className="rounded-xl bg-surface-2/60 p-5" key={module.title}>
                    <h3 className="font-semibold text-teal-400 mb-2">
                      <Link href={module.href} className="inline-flex min-h-11 items-center underline underline-offset-4 hover:text-teal-300 sm:min-h-0">
                        {module.title}
                      </Link>
                    </h3>
                    <p className="text-base leading-7 text-gray-200">{module.text}</p>
                  </div>
                ))}
              </div>
            </section>

            {/* Glosario y metodología */}
            <section id="docs-glosario" tabIndex={-1} className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
              <h2 className="text-2xl font-semibold text-gray-100 mb-4">{t('help.glossaryTitle')}</h2>
              <p className="text-gray-200 mb-4">
                {t('help.glossary.text')}{' '}
                <Link href="/metodologia" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">/metodologia</Link>.
              </p>
            </section>
          </div>
        </TabsContent>

        {/* Community Tab */}
        <TabsContent value="community" className="mt-0">
          <section id="contacto" tabIndex={-1} className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-5 text-center sm:p-8">
            <h2 className="text-2xl font-bold text-gray-100 mb-4">{t('help.contactTitle')}</h2>
            <p className="text-gray-300 mb-3">
              {supportEmailDisplay
                ? t('help.contactWithEmail')
                : t('help.contactNoEmail')}
            </p>
            <p className="mx-auto mb-6 max-w-xl text-sm leading-6 text-gray-400">{t('help.contactResponse')}</p>
            {/* Contacto visible aquí mismo: el formulario es la vía, no un
                viaje a Privacidad a buscar un correo (auditoría 2026-12-15).
                El correo legal sigue enlazado abajo, como secundario. */}
            {supportEmailDisplay && (
            <div className="flex flex-col sm:flex-row gap-4 justify-center">
                <a
                    href={`mailto:${supportEmailDisplay}`}
                    className="inline-flex min-h-12 items-center justify-center rounded-xl bg-gray-800 px-6 py-3 text-base font-medium text-gray-100 transition-colors hover:bg-gray-700"
                >
                    {t('help.emailTo')} {supportEmailDisplay}
                </a>
            </div>
            )}
            <FeedbackForm />
            <p className="mt-6 flex flex-wrap justify-center gap-x-5">
              <Link href="/estado" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
                {t('help.status.link')}
              </Link>
              <Link href="/privacidad" className="inline-flex min-h-11 items-center text-gray-400 underline underline-offset-4 hover:text-gray-200">
                {t('help.contactPrivacyLink')}
              </Link>
              {/* Legal en un solo sitio: al quitar el pie de la app, Términos
                  y Cookies quedan aquí junto a Privacidad. */}
              <Link href="/terminos" className="inline-flex min-h-11 items-center text-gray-400 underline underline-offset-4 hover:text-gray-200">
                {t('landing.nav.terms')}
              </Link>
              <Link href="/cookies" className="inline-flex min-h-11 items-center text-gray-400 underline underline-offset-4 hover:text-gray-200">
                {t('landing.nav.cookies')}
              </Link>
            </p>
          </section>
        </TabsContent>
      </Tabs>
    </main>
  );
}
