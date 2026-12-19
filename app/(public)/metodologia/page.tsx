import { Metadata } from 'next';
import Link from 'next/link';
import { headers } from 'next/headers';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import {
  Calculator,
  Database,
  LineChart,
  Scale,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  TriangleAlert,
  Users,
} from 'lucide-react';

import MetodologiaToc from '@/components/landing/MetodologiaToc';
import { GlossaryTerm } from '@/components/GlossaryTerm';
import { Button } from '@/components/ui/button';
import { getLocale, getT } from '@/lib/i18n/server';
import { publicNavHref, publicPageMetadata } from '@/lib/public/public-pages';
import { isPublicSignedIn } from '@/lib/auth/public-session';

export const dynamic = 'force-dynamic';

export async function generateMetadata(): Promise<Metadata> {
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  // Helper común: antes esta página declaraba solo canónico y heredaba
  // la tarjeta social genérica de la portada al compartirla.
  return publicPageMetadata({
    title: t('landing.metodologia.metaTitle'),
    description: t('landing.metodologia.metaDescription'),
    path: '/metodologia',
    locale,
  });
}

export default async function MetodologiaPage() {
  // Misma detección que Ayuda y el shell público: con sesión, esta página
  // no debe pedir crear cuenta ni avisar de que los enlaces exigen cuenta
  // (la cabecera ya decía «Ir a mi panel» y el cuerpo lo contradecía).
  const [t, locale, requestHeaders, signedIn] = await Promise.all([
    getT(), getLocale(), headers(), isPublicSignedIn(),
  ]);
  const requestedPath = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
  const navHref = (href: string) => publicNavHref(href, locale, requestedPath);

  const sources = [
    {
      icon: Database,
      title: t('landing.metodologia.sources.finnhub.title'),
      text: t('landing.metodologia.sources.finnhub.text'),
    },
    {
      icon: LineChart,
      title: t('landing.metodologia.sources.yahoo.title'),
      text: t('landing.metodologia.sources.yahoo.text'),
    },
    {
      icon: Users,
      title: t('landing.metodologia.sources.sec.title'),
      text: t('landing.metodologia.sources.sec.text'),
    },
    {
      icon: Database,
      title: t('landing.metodologia.sources.others.title'),
      text: t('landing.metodologia.sources.others.text'),
    },
  ];

  const engines = [
    {
      title: t('landing.metodologia.engines.dcf.title'),
      text: (
        <>
          {t('landing.metodologia.engines.dcf.textPre')}{' '}
          <GlossaryTerm k="wacc" icon={false}>
            {t('landing.metodologia.engines.dcf.textWacc')}
          </GlossaryTerm>{' '}
          {t('landing.metodologia.engines.dcf.textMid')}{' '}
          <GlossaryTerm k="reverse_dcf" icon={false}>
            {t('landing.metodologia.engines.dcf.textReverseDcf')}
          </GlossaryTerm>{' '}
          {t('landing.metodologia.engines.dcf.textPost')}
        </>
      ),
    },
    {
      title: t('landing.metodologia.engines.preRevenue.title'),
      text: t('landing.metodologia.engines.preRevenue.text'),
    },
    {
      title: t('landing.metodologia.engines.commodities.title'),
      text: t('landing.metodologia.engines.commodities.text'),
    },
    {
      title: t('landing.metodologia.engines.sotp.title'),
      text: t('landing.metodologia.engines.sotp.text'),
    },
    {
      title: t('landing.metodologia.engines.holding.title'),
      text: t('landing.metodologia.engines.holding.text'),
    },
  ];

  const steps = [
    {
      title: t('landing.metodologia.propicks.step1.title'),
      text: t('landing.metodologia.propicks.step1.text'),
    },
    {
      title: t('landing.metodologia.propicks.step2.title'),
      text: t('landing.metodologia.propicks.step2.text'),
    },
    {
      title: t('landing.metodologia.propicks.step3.title'),
      text: t('landing.metodologia.propicks.step3.text'),
    },
    {
      title: t('landing.metodologia.propicks.step4.title'),
      text: t('landing.metodologia.propicks.step4.text'),
    },
  ];

  const limits = [
    {
      icon: TriangleAlert,
      title: t('landing.metodologia.limits.delay.title'),
      text: t('landing.metodologia.limits.delay.text'),
    },
    {
      icon: ShieldAlert,
      title: t('landing.metodologia.limits.coverage.title'),
      text: t('landing.metodologia.limits.coverage.text'),
    },
    {
      icon: Scale,
      title: t('landing.metodologia.limits.pit.title'),
      text: (
        <>
          {t('landing.metodologia.limits.pit.textPre')}{' '}
          <GlossaryTerm k="look_ahead" icon={false}>
            {t('landing.metodologia.limits.pit.textLookAhead')}
          </GlossaryTerm>{' '}
          {t('landing.metodologia.limits.pit.textPost')}
        </>
      ),
    },
    {
      icon: Target,
      title: t('landing.metodologia.limits.advice.title'),
      text: t('landing.metodologia.limits.advice.text'),
    },
  ];

  // Claves literales: el guard i18n solo ve usos estáticos de t().
  const moatChecks = [
    [t('landing.metodologia.moat.check1'), t('landing.metodologia.moat.check1Threshold')],
    [t('landing.metodologia.moat.check2'), t('landing.metodologia.moat.check2Threshold')],
    [t('landing.metodologia.moat.check3'), t('landing.metodologia.moat.check3Threshold')],
    [t('landing.metodologia.moat.check4'), t('landing.metodologia.moat.check4Threshold')],
    [t('landing.metodologia.moat.check5'), t('landing.metodologia.moat.check5Threshold')],
    [t('landing.metodologia.moat.check6'), t('landing.metodologia.moat.check6Threshold')],
    [t('landing.metodologia.moat.check7'), t('landing.metodologia.moat.check7Threshold')],
    [t('landing.metodologia.moat.check8'), t('landing.metodologia.moat.check8Threshold')],
  ];

  return (
    <main id="content" tabIndex={-1} className="mx-auto flex w-full min-w-0 max-w-7xl flex-col gap-6 overflow-x-clip px-4 py-10 md:px-6 lg:px-8">
      <header className="flex flex-col gap-4 border-b border-surface-2 appearance-light:border-border pb-5 ">
        <div className="min-w-0">
          <p className="text-sm font-semibold uppercase text-accent-ink">{t('landing.metodologia.kicker')}</p>
          <h1 className="mt-1 break-words text-2xl font-bold text-ink-heading sm:text-3xl">{t('landing.metodologia.h1')}</h1>
          <p className="mt-2 max-w-3xl text-base leading-7 text-ink-secondary">
            {t('landing.metodologia.intro')}
          </p>
        </div>
      </header>

      {/* Índice fijo: acompaña la lectura sin tapar el contenido. En móvil
          es un selector plegable «Ir a una sección» (la fila desplazable solo
          mostraba 1 de 9 secciones a 320px sin señal de scroll); en sm+ se
          conserva la fila de pastillas. Las anclas no cambian. */}
      <MetodologiaToc
        ariaLabel={t('landing.metodologia.tocAria')}
        mobileLabel={t('landing.metodologia.tocMobile')}
        items={[
          { href: '#capas', label: t('landing.metodologia.layers.title') },
          { href: '#fuentes', label: t('landing.metodologia.sourcesTitle') },
          { href: '#motores', label: t('landing.metodologia.engines.title') },
          { href: '#propicks', label: t('landing.metodologia.propicks.title') },
          { href: '#valoracion', label: t('landing.metodologia.funnel.title') },
          { href: '#foso', label: t('landing.metodologia.moat.title') },
          { href: '#limites', label: t('landing.metodologia.limits.title') },
          { href: '#ejemplo', label: t('landing.metodologia.example.title') },
          { href: '#anexo', label: t('landing.metodologia.annex.title') },
        ]}
      />

      <section id="capas" className="min-w-0 scroll-mt-32 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.layers.title')}</h2>
        <p className="mt-2 text-base leading-7 text-ink-secondary">{t('landing.metodologia.layers.intro')}</p>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-3">
          {[
            [t('landing.metodologia.layers.evidenceTitle'), t('landing.metodologia.layers.evidenceText')],
            [t('landing.metodologia.layers.modelTitle'), t('landing.metodologia.layers.modelText')],
            [t('landing.metodologia.layers.thesisTitle'), t('landing.metodologia.layers.thesisText')],
          ].map(([title, text]) => (
            <article className="min-w-0 rounded-lg border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4 break-words" key={title}>
              <h3 className="font-semibold text-accent-ink">{title}</h3>
              <p className="mt-1 text-base leading-7 text-ink-secondary">{text}</p>
            </article>
          ))}
        </div>
      </section>

      <section id="fuentes" className="min-w-0 scroll-mt-32">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Database className="h-5 w-5 text-accent-ink" />
          <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.sourcesTitle')}</h2>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
          {sources.map((source) => (
            <article
              className="min-w-0 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 break-words sm:p-5"
              key={source.title}
            >
              <div className="flex items-center gap-2">
                <source.icon className="h-5 w-5 shrink-0 text-accent-ink" />
                <h3 className="font-semibold text-ink-heading">{source.title}</h3>
              </div>
              <p className="mt-2 text-base leading-7 text-ink-secondary">{source.text}</p>
            </article>
          ))}
        </div>
        <p className="mt-4 rounded-xl border border-theme-separator/60 bg-surface-2/20 p-4 text-base leading-7 text-chrome-ink">
          <strong>{t('landing.metodologia.fmpNotice.lead')}</strong> {t('landing.metodologia.fmpNotice.body')}
        </p>
      </section>

      <section id="motores" className="min-w-0 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Calculator className="h-5 w-5 text-accent-ink" />
          <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.engines.title')}</h2>
        </div>
        <p className="mb-4 text-base leading-7 text-ink-secondary">
          {t('landing.metodologia.engines.intro')}
        </p>
        <ol className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
          {engines.map((engine, index) => (
            <li
              className="flex min-w-0 gap-3 rounded-lg border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4 break-words"
              key={engine.title}
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-teal-950 appearance-light:bg-accent text-sm font-semibold text-accent-ink">
                {index + 1}
              </span>
              <div className="min-w-0">
                <h3 className="font-semibold text-ink-heading">{engine.title}</h3>
                <p className="mt-1 text-base leading-7 text-ink-secondary">{engine.text}</p>
              </div>
            </li>
          ))}
        </ol>
        <p className="mt-4 text-base leading-7 text-ink-secondary">
          {t('landing.metodologia.engines.footnote')}
        </p>
      </section>

      <section id="propicks" className="min-w-0 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Sparkles className="h-5 w-5 text-accent-ink" />
          <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.propicks.title')}</h2>
        </div>
        <ol className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
          {steps.map((step, index) => (
            <li
              className="flex min-w-0 gap-3 rounded-lg border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4 break-words"
              key={step.title}
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-teal-950 appearance-light:bg-accent text-sm font-semibold text-accent-ink">
                {index + 1}
              </span>
              <div className="min-w-0">
                <h3 className="font-semibold text-ink-heading">{step.title}</h3>
                <p className="mt-1 text-base leading-7 text-ink-secondary">{step.text}</p>
              </div>
            </li>
          ))}
        </ol>
        <p className="mt-4 text-base leading-7 text-ink-secondary">
          {t('landing.metodologia.propicks.footnote')}
        </p>
      </section>

      <section id="valoracion" className="min-w-0 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <Search className="h-5 w-5 text-accent-ink" />
          <h2 className="text-lg font-semibold text-ink-heading">
            {t('landing.metodologia.funnel.title')}
          </h2>
        </div>
        <div className="space-y-3 text-base leading-7 text-ink-secondary">
          <p>
            {t('landing.metodologia.funnel.introPre')}{' '}
            <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.introStrong')}</strong>{' '}
            {t('landing.metodologia.funnel.introPost')}
          </p>
          <ul className="list-disc space-y-2 pl-5">
            <li>
              <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.coverageStrong')}</strong>{' '}
              {t('landing.metodologia.funnel.coverageRest')}
            </li>
            <li>
              <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.consistencyStrong')}</strong>{' '}
              {t('landing.metodologia.funnel.consistencyRest')}
            </li>
            <li>
              <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.debtStrong')}</strong>{' '}
              {t('landing.metodologia.funnel.debtRest')}
            </li>
            <li>
              <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.qualityStrong')}</strong>{' '}
              {t('landing.metodologia.funnel.qualityRest')}
            </li>
            <li>
              <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.rankingStrong')}</strong>{' '}
              {t('landing.metodologia.funnel.rankingRest')}
            </li>
          </ul>
          <p>
            <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.v1Strong')}</strong>{' '}
            {t('landing.metodologia.funnel.v1Rest')}
          </p>
          <p>
            <strong className="text-ink-emphasis">{t('landing.metodologia.funnel.factorsStrong')}</strong>{' '}
            {t('landing.metodologia.funnel.factorsRest')}
          </p>
        </div>
      </section>

      <section id="foso" className="min-w-0 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <ShieldCheck className="h-5 w-5 text-accent-ink" />
          <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.moat.title')}</h2>
        </div>
        <p className="mb-4 text-base leading-7 text-ink-secondary">
          {t('landing.metodologia.moat.intro')}
        </p>
        <ul className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
          {moatChecks.map(([check, threshold]) => (
            <li
              className="flex min-w-0 items-center justify-between gap-3 rounded-lg border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4 break-words"
              key={check}
            >
              <span className="text-base text-ink-emphasis">{check}</span>
              <span className="shrink-0 text-sm font-semibold text-accent-ink">{threshold}</span>
            </li>
          ))}
        </ul>
        <p className="mt-4 rounded-xl border border-teal-900/60 appearance-light:border-accent-border/60 bg-teal-950/20 appearance-light:bg-accent p-4 text-base leading-7 text-overlay-help-ink">
          {t('landing.metodologia.moat.noteOwner')}
        </p>
        <p className="mt-4 rounded-xl border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4 text-base leading-7 text-ink-secondary">
          {t('landing.metodologia.moat.noteEsef')}
        </p>
        <div id="moat-evidencia" className="mt-4 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-black/30 appearance-light:bg-surface-2/60 p-4">
          <h3 className="text-base font-semibold text-ink-heading">{t('landing.metodologia.moatEvidence.title')}</h3>
          <p className="mt-2 text-base leading-7 text-ink-secondary">{t('landing.metodologia.moatEvidence.intro')}</p>
          <ul className="mt-2 list-disc space-y-1 pl-5 text-base leading-7 text-ink-secondary">
            <li>{t('landing.metodologia.moatEvidence.tier1')}</li>
            <li>{t('landing.metodologia.moatEvidence.tier2')}</li>
            <li>{t('landing.metodologia.moatEvidence.ruleContradict')}</li>
            <li>{t('landing.metodologia.moatEvidence.ruleBreadth')}</li>
            <li>{t('landing.metodologia.moatEvidence.ruleCeiling')}</li>
            <li>{t('landing.metodologia.moatEvidence.ruleNotEvaluable')}</li>
          </ul>
        </div>
      </section>

      <section id="limites" className="min-w-0 scroll-mt-24">
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <ShieldAlert className="h-5 w-5 text-ink-secondary" />
          <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.limits.title')}</h2>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:gap-4 md:grid-cols-2">
          {limits.map((limit) => (
            <article
              className="min-w-0 scroll-mt-24 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 break-words sm:p-5"
              key={limit.title}
            >
              <div className="flex items-center gap-2">
                <limit.icon className="h-5 w-5 shrink-0 text-ink-secondary" />
                <h3 className="font-semibold text-ink-heading">{limit.title}</h3>
              </div>
              <p className="mt-2 text-base leading-7 text-ink-secondary">{limit.text}</p>
            </article>
          ))}
        </div>
      </section>

      <section id="ejemplo" className="min-w-0 scroll-mt-32 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <h2 className="text-lg font-semibold text-ink-heading">{t('landing.metodologia.example.title')}</h2>
        <p className="mt-2 text-base leading-7 text-ink-secondary">{t('landing.metodologia.example.intro')}</p>
        <ol className="mt-4 list-decimal space-y-2 pl-5 text-base leading-7 text-chrome-ink">
          <li>{t('landing.metodologia.example.step1')}</li>
          <li>{t('landing.metodologia.example.step2')}</li>
          <li>{t('landing.metodologia.example.step3')}</li>
          <li>{t('landing.metodologia.example.step4')}</li>
        </ol>
        <p className="mt-4 text-base leading-7 text-ink-secondary">{t('landing.metodologia.example.note')}</p>
      </section>

      <details id="anexo" className="min-w-0 scroll-mt-32 rounded-xl border border-surface-2 appearance-light:border-border bg-surface-1 p-4 sm:p-5">
        <summary className="inline-flex min-h-11 cursor-pointer items-center text-base font-semibold text-ink-heading">
          {t('landing.metodologia.annex.title')}
        </summary>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-base leading-7 text-ink-secondary">
          <li>{t('landing.metodologia.annex.dcf')}</li>
          <li>{t('landing.metodologia.annex.reverse')}</li>
        </ul>
      </details>

      <section className="min-w-0 rounded-xl border border-teal-900/60 appearance-light:border-accent-border/60 bg-teal-950/20 appearance-light:bg-accent p-4 sm:p-5">
        <h2 className="text-lg font-semibold text-ink-heading">{t(signedIn ? 'landing.metodologia.cta.signedInTitle' : 'landing.metodologia.cta.title')}</h2>
        <p className="mt-2 text-base leading-7 text-chrome-ink">{t(signedIn ? 'landing.metodologia.cta.signedInText' : 'landing.metodologia.cta.text')}</p>
        <div className="mt-4 flex flex-wrap gap-3">
          <Button asChild className="h-11">
            {signedIn ? (
              <Link href="/inicio">{t('landing.header.dashboard')}</Link>
            ) : (
              <Link href={navHref('/sign-up')}>{t('landing.metodologia.cta.signUp')}</Link>
            )}
          </Button>
          <Button asChild className="h-11" variant="outline">
            <Link href={navHref('/help')}>{t('landing.metodologia.cta.help')}</Link>
          </Button>
        </div>
      </section>

      {/* Atribución de licencia de lightweight-charts (Apache 2.0): la doc pide
          el aviso de la NOTICE y el enlace en una página pública; va aquí, donde
          menos se ve, por decisión de producto (1 nov 2026). */}
      <p className="text-sm text-ink-secondary">
        {t('landing.metodologia.chartsAttribution')}{' '}
        <a className="inline-flex min-h-11 items-center underline underline-offset-2 hover:text-nav-active" href="https://www.tradingview.com/" rel="noreferrer" target="_blank">
          TradingView
        </a>
        .
      </p>
    </main>
  );
}
