'use client';

import { useEffect, useState } from 'react';
import Image from 'next/image';
import Link from 'next/link';
import { HELP_JOURNEYS, helpMatches, journeyKeys } from '@/lib/help/journeys';
import { glossaryEntry, type GlossaryKey } from '@/lib/glossary';
import { GLOSSARY_KEYS } from '@/lib/glossary-keys.generated';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { SUPPORT_EMAIL_DISPLAY } from '@/lib/config/brand';
import { useT } from '@/lib/i18n/client';
import { ONBOARDING_RESHOW_PARAM } from '@/lib/home/onboarding-completion';
import FeedbackForm from '@/components/support/FeedbackForm';
import { EmptyState } from '@/components/ui/empty-state';




export default function HelpTabs({ signedIn = false }: { signedIn?: boolean } = {}) {
  const t = useT();
  const [query, setQuery] = useState('');
  const [tab, setTab] = useState('faq');
  // Deep-links de ayuda: #docs-* vive en Documentación y #contacto en
  // Contacto; sin abrir su pestaña, el ancla no existe en el DOM y el
  // enlace no llevaba a ningún sitio. #recorrido-* está sobre las pestañas.
  useEffect(() => {
    const openFromHash = () => {
      const hash = window.location.hash.replace('#', '');
      if (!hash) return;
      const target = hash.startsWith('docs-') ? 'api' : hash === 'contacto' ? 'community' : null;
      if (target) setTab(target);
      requestAnimationFrame(() => {
        document.getElementById(hash)?.scrollIntoView({ block: 'start' });
      });
    };
    openFromHash();
    window.addEventListener('hashchange', openFromHash);
    return () => window.removeEventListener('hashchange', openFromHash);
  }, []);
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
  const glossary = (Object.keys(GLOSSARY_KEYS) as GlossaryKey[])
    .map((key) => ({ key, ...glossaryEntry(key, t) }))
    .filter((entry) => helpMatches(query, `${entry.term} ${entry.short}`));
  const matchedFaqs = faqs.filter((faq) => helpMatches(query, `${faq.question} ${faq.answer}`));
  const searching = query.trim().length > 0;
  const noResults = searching && journeys.length === 0 && glossary.length === 0 && matchedFaqs.length === 0;
  return (
    <main id="content" tabIndex={-1} className="mx-auto w-full max-w-4xl px-4 py-10 sm:py-14">
      <div className="mb-10 text-left sm:mb-12 sm:text-center">
        <h1 className="mb-4 text-4xl font-bold text-gray-100 sm:text-5xl">{t('help.title')}</h1>
        <p className="mb-4 text-lg leading-8 text-gray-200 sm:text-xl sm:leading-9">
          {t('help.subtitle')}
        </p>
        <p className="mt-4 text-base text-gray-400">
          {t('help.methodologyQuestion')}{' '}
          <Link href="/metodologia" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
            {t('help.methodologyLink')}
          </Link>
        </p>
        {/* El tour ya no sale solo al entrar; desde aquí se vuelve a ver
            cuando uno quiera (?tour=1). Solo con sesión: ambos enlaces
            llevan a /inicio y a una visita anónima la dejaban en el
            formulario de acceso sin aviso (Ayuda consciente de sesión). */}
        {signedIn ? (<>
        <p className="mt-2 text-base text-gray-400">
          <Link href="/inicio?tour=1" className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
            {t('help.tourReplay')}
          </Link>
          {' · '}
          {/* Vuelta atrás de «Primeros pasos» si se ocultó en Inicio:
              ?primeros-pasos=1 limpia la marca al llegar (la consume
              Inicio, que conoce al usuario; Ayuda es pública). */}
          <Link href={`/inicio?${ONBOARDING_RESHOW_PARAM}=1`} className="inline-flex min-h-11 items-center text-teal-400 underline underline-offset-4 hover:text-teal-300">
            {t('help.onboardingReplay')}
          </Link>
        </p>
        <p className="mt-1 text-sm leading-6 text-gray-500">{t('help.tourNote')}</p>
        </>) : null}
        {/* Esta página es pública, pero casi todos los módulos que documenta
            viven dentro de la app. Se avisa aquí para que nadie pulse un enlace
            y se encuentre de golpe con el formulario de acceso. */}
        {/* Los huecos entre fragmentos son {' '} explícitos: el espacio
            literal JSX es frágil ante un reformateo y ya pegó «watchlisty»
            (auditoría 7, hallazgo 17) y «aresearch,cartera,riesgo» (vivo
            A11). Ningún hueco de este párrafo depende del formato. */}
        {/* Con sesión iniciada el aviso de login contradice la visita: en su
            lugar se confirma la sesión activa y se enlaza al panel, para que
            Ayuda no trate como anónima a quien ya entró (móvil 2026-12-14). */}
        {signedIn ? (
          <p className="mx-auto mt-6 max-w-2xl rounded-2xl border border-teal-800/60 bg-teal-950/40 p-5 text-left text-base leading-7 text-gray-200">
            {t('help.session.active')}{' '}
            <Link href="/inicio" className="inline-flex min-h-11 items-center font-medium text-teal-300 underline underline-offset-4 hover:text-teal-200">
              {t('landing.header.dashboard')}
            </Link>
          </p>
        ) : (
        <p className="mx-auto mt-6 max-w-2xl rounded-2xl border border-gray-700/50 bg-gray-800/60 p-5 text-left text-base leading-7 text-gray-200">
          {t('help.login.prefix')}{' '}<span className="text-gray-100">research</span>,{' '}
          <span className="text-gray-100">{t('help.login.portfolio')}</span>,{' '}<span className="text-gray-100">{t('help.login.risk')}</span>,{' '}
          <span className="text-gray-100">ProPicks</span>,{' '}<span className="text-gray-100">{t('help.login.alerts')}</span>,{' '}
          <span className="text-gray-100">insiders</span>,{' '}<span className="text-gray-100">watchlist</span>{' '}{t('help.login.and')}{' '}
          <span className="text-gray-100">{t('help.login.export')}</span>{' '}{t('help.login.description')}{' '}
          <strong className="text-gray-100">{t('help.login.required')}</strong>{t('help.login.public')}
        </p>
        )}
      </div>

      {/* Buscador + recorridos: la ayuda se busca por tarea o término y
          cada recorrido enlaza a la pantalla real (sin muro de texto). */}
      <section className="mb-12" aria-label={t('help.journeysTitle')}>
        <label htmlFor="help-search" className="mb-2 block text-base font-medium text-gray-100">{t('help.searchLabel')}</label>
        <input
          id="help-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t('help.searchPlaceholder')}
          className="min-h-12 w-full rounded-xl border border-gray-700 bg-gray-800 px-4 py-3 text-base text-gray-100 placeholder:text-gray-500 focus:border-teal-500 focus-visible:ring-2 focus-visible:ring-ring"
        />
        <h2 className="mt-8 text-2xl font-semibold text-gray-100">{t('help.journeysTitle')}</h2>
        <p className="mt-2 text-base leading-7 text-gray-400">{t('help.journeysSubtitle')}</p>
        {noResults ? (
          <EmptyState
            action={(
              <button type="button" onClick={() => setQuery('')} className="inline-flex min-h-11 items-center rounded-md border border-teal-800 px-4 py-2 text-base text-teal-300 hover:border-teal-600">
                {t('help.searchClear')}
              </button>
            )}
            className="mt-6"
            title={t('help.searchEmpty')}
          />
        ) : null}
        <div className="mt-6 grid gap-4 md:grid-cols-2">
          {journeys.map((journey) => (
            <article key={journey.id} id={`recorrido-${journey.id}`} className="scroll-mt-24 rounded-2xl border border-gray-700/60 bg-surface-1 p-5 sm:p-6">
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
        {searching && matchedFaqs.length > 0 ? (
          <div className="mt-8 space-y-4">
            {matchedFaqs.map((faq) => (
              <div key={faq.question} className="rounded-2xl border border-gray-700/60 bg-surface-1 p-5 sm:p-6">
                <h3 className="font-semibold text-gray-100">{faq.question}</h3>
                <p className="mt-2 text-base leading-7 text-gray-200">{faq.answer}</p>
              </div>
            ))}
          </div>
        ) : null}
        {searching && glossary.length > 0 ? (
          <div className="mt-8 rounded-lg border bg-gray-800 p-5">
            <h3 className="font-semibold text-gray-100">{t('help.glossaryListTitle')}</h3>
            <dl className="mt-3 space-y-3">
              {glossary.map((entry) => (
                <div key={entry.key}>
                  <dt className="text-base font-semibold text-teal-300">{entry.term}</dt>
                  <dd className="text-base leading-7 text-gray-200">{entry.short}</dd>
                </div>
              ))}
            </dl>
          </div>
        ) : null}
      </section>

      {/* Tabs */}
      <Tabs value={tab} onValueChange={setTab} className="w-full min-w-0">
        <TabsList
          tabIndex={0}
          aria-label={t('help.tabsAria')}
          className="mb-8 border-gray-700 bg-gray-800 pb-2 text-gray-400 sm:h-9 sm:w-auto sm:pb-[3px]"
        >
          <TabsTrigger
            value="faq"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            FAQs
          </TabsTrigger>
          <TabsTrigger
            value="api"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            {t('help.tabDocs')}
          </TabsTrigger>
          <TabsTrigger
            value="community"
            className="min-h-[44px] min-w-fit flex-none snap-start whitespace-nowrap data-[state=active]:bg-gray-700 data-[state=active]:text-teal-300"
          >
            {t('help.tabContact')}
          </TabsTrigger>
        </TabsList>

        {/* FAQ Tab */}
        <TabsContent value="faq">
          {/* Help Philosophy */}
          <div className="grid md:grid-cols-3 gap-6 mb-12">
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
              <Link href="/privacidad" className="mt-2 inline-flex min-h-11 items-center text-base text-teal-300 underline underline-offset-4 hover:text-teal-300">
                {t('help.supportLink')}
              </Link>
            </div>

            <div className="rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
              <h2 className="text-lg font-semibold text-purple-400 mb-2">{t('help.sourcedTitle')}</h2>
              <p className="text-base leading-7 text-gray-200">
                {t('help.sourcedText')}
              </p>
            </div>
          </div>

          {/* Community FAQs */}
          <section className="mb-12">
            <h2 className="text-3xl font-bold text-gray-100 mb-8 text-center">{t('help.faqTitle')}</h2>
            <div className="space-y-4">
              {faqs.map((faq) => (
                <div key={faq.question} className="rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
                  <h3 className="text-lg font-semibold text-gray-100 mb-2">{faq.question}</h3>
                  <p className="text-base leading-7 text-gray-200">{faq.answer}</p>
                </div>
              ))}
            </div>
          </section>
        </TabsContent>

        {/* Documentation Tab */}
        <TabsContent value="api" className="mt-0">
          <div className="space-y-8">
            <div className="mb-8">
              <h2 className="text-3xl font-bold text-gray-100 mb-4">{t('help.docsTitle')}</h2>
              <p className="mb-4 text-lg leading-8 text-gray-200 sm:text-xl sm:leading-9">
                {t('help.docsSubtitle')}
              </p>
              <nav aria-label={t('help.docsIndexAria')} className="flex flex-wrap gap-x-4 gap-y-1 text-base">
                <a href="#docs-primeros-pasos" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexFirst')}</a>
                <a href="#docs-modulos" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexModules')}</a>
                <a href="#docs-glosario" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">{t('help.docsIndexGlossary')}</a>
              </nav>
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
            <section id="docs-primeros-pasos" className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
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
            <section id="docs-modulos" className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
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
            <section id="docs-glosario" className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-6">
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
          <section id="contacto" className="scroll-mt-32 rounded-2xl border border-gray-700/60 bg-surface-1 p-8 text-center">
            <h2 className="text-2xl font-bold text-gray-100 mb-4">{t('help.contactTitle')}</h2>
            <p className="text-gray-300 mb-3">
              {SUPPORT_EMAIL_DISPLAY
                ? t('help.contactWithEmail')
                : t('help.contactNoEmail')}
            </p>
            <p className="mx-auto mb-6 max-w-xl text-sm leading-6 text-gray-400">{t('help.contactResponse')}</p>
            {!SUPPORT_EMAIL_DISPLAY && (
            <div className="flex flex-col sm:flex-row gap-4 justify-center">
                <Link
                    href="/privacidad"
                    className="inline-flex min-h-12 items-center justify-center rounded-xl bg-gray-800 px-6 py-3 text-base font-medium text-gray-100 transition-colors hover:bg-gray-700"
                >
                    {t('help.contactPrivacyLink')}
                </Link>
            </div>
            )}
            {SUPPORT_EMAIL_DISPLAY && (
            <div className="flex flex-col sm:flex-row gap-4 justify-center">
                <a
                    href={`mailto:${SUPPORT_EMAIL_DISPLAY}`}
                    className="inline-flex min-h-12 items-center justify-center rounded-xl bg-gray-800 px-6 py-3 text-base font-medium text-gray-100 transition-colors hover:bg-gray-700"
                >
                    {t('help.emailTo')} {SUPPORT_EMAIL_DISPLAY}
                </a>
            </div>
            )}
            <p className="mt-6">
              <Link href="/estado" className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4 hover:text-teal-200">
                {t('help.status.link')}
              </Link>
            </p>
            <FeedbackForm />
          </section>
        </TabsContent>
      </Tabs>
    </main>
  );
}

