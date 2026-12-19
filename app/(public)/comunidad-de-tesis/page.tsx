import type { Metadata } from 'next';
import Link from 'next/link';
import { headers } from 'next/headers';
import { REQUESTED_PATH_HEADER } from '@/lib/auth/safe-redirect';
import { ArrowRight } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { buttonVariants } from '@/components/ui/button';
import { readSessionWhenCookies } from '@/lib/anonymous-session';
import { getAuth } from '@/lib/better-auth/auth';
import { isPublicSignUpOpen } from '@/lib/config/product';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { getCommunityPublicSummary } from '@/lib/public/community-summary';
import { publicNavHref, publicPageMetadata, resolvePublicCta } from '@/lib/public/public-pages';
import { cn } from '@/lib/utils';

export const dynamic = 'force-dynamic';

/**
 * Comunidad de tesis, puerta pública: qué es, cómo funciona, normas y
 * moderación, y conteos reales agregados.
 *
 * «Pública» en una tesis significa visible para miembros, no para
 * internet: fuera de sesión no sale ni un título ni un autor, solo
 * cifras del motor. Si el motor no responde no hay cifras (nunca un
 * cero inventado); si responde cero, se dice que está empezando.
 */

export async function generateMetadata(): Promise<Metadata> {
  const [t, locale] = await Promise.all([getT(), getLocale()]);
  return publicPageMetadata({
    title: t('landing.communityPage.metaTitle'),
    description: t('landing.communityPage.metaDescription'),
    path: '/comunidad-de-tesis',
    locale,
  });
}

export default async function PublicCommunityPage() {
  const [t, fmt, locale, summary, requestHeaders] = await Promise.all([
    getT(), getFormat(), getLocale(), getCommunityPublicSummary(), headers(),
  ]);
  // Misma detección que el resto de públicas: con sesión el CTA lleva a
  // la comunidad, no a pedir la cuenta que ya existe. Sin cookie no se
  // paga la validación; si la base de datos falla, la página se sigue
  // leyendo como pública.
  const browserTestBypass =
    process.env.E2E_AUTH_BYPASS === '1' && process.env.NODE_ENV !== 'production';
  let signedIn = false;
  if (!browserTestBypass) {
    const session = await readSessionWhenCookies(requestHeaders, async () => {
      const auth = await getAuth().catch(() => null);
      return auth ? auth.api.getSession({ headers: requestHeaders }).catch(() => null) : null;
    });
    signedIn = Boolean(session?.user);
  }
  const cta = resolvePublicCta({ signedIn, signUpOpen: isPublicSignUpOpen() });
  const requestedPath = requestHeaders.get(REQUESTED_PATH_HEADER) ?? '';
  const navHref = (href: string) => publicNavHref(href, locale, requestedPath);

  const counts = summary ? [
    { value: summary.public_theses, label: t('landing.communityPage.countsTheses') },
    { value: summary.authors, label: t('landing.communityPage.countsAuthors') },
    { value: summary.comments, label: t('landing.communityPage.countsComments') },
    { value: summary.public_profiles, label: t('landing.communityPage.countsProfiles') },
  ] : null;
  const how = [
    { title: t('landing.communityPage.howPublishTitle'), body: t('landing.communityPage.howPublishBody') },
    { title: t('landing.communityPage.howPaidTitle'), body: t('landing.communityPage.howPaidBody') },
    { title: t('landing.communityPage.howAdoptTitle'), body: t('landing.communityPage.howAdoptBody') },
    { title: t('landing.communityPage.howDebateTitle'), body: t('landing.communityPage.howDebateBody') },
  ];
  const rules = [
    t('landing.communityPage.ruleIdentity'),
    t('landing.communityPage.ruleSources'),
    t('landing.communityPage.ruleNoPersonal'),
    t('landing.communityPage.ruleNoPromises'),
    t('landing.communityPage.ruleReport'),
  ];

  return (
    <main id="content" tabIndex={-1} className="w-full">
      <article className="container mx-auto max-w-4xl py-8 sm:py-12">
        <header className="border-b border-gray-800 pb-6">
          <Badge className="border-teal-700/60 text-teal-200" variant="outline">
            {t('landing.communityPage.badge')}
          </Badge>
          <h1 className="mt-3 text-3xl font-semibold tracking-tight text-gray-50 sm:text-4xl">
            {t('landing.communityPage.title')}
          </h1>
          <p className="mt-3 max-w-2xl text-base leading-7 text-gray-300">
            {t('landing.communityPage.subtitle')}
          </p>
        </header>

        {counts ? (
          <section aria-labelledby="community-counts-title" className="mt-8">
            <h2 className="text-lg font-semibold text-gray-100" id="community-counts-title">
              {t('landing.communityPage.countsTitle')}
            </h2>
            {summary && summary.public_theses === 0 ? (
              <p className="mt-2 max-w-2xl text-base leading-7 text-gray-300" data-testid="community-public-empty">
                {t('landing.communityPage.countsEmpty')}
              </p>
            ) : (
              <ul className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="community-public-counts">
                {counts.map((count) => (
                  <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={count.label}>
                    <p className="text-2xl font-semibold tabular-nums text-gray-100">
                      {fmt.formatNumber(count.value)}
                    </p>
                    <p className="mt-1 text-base text-gray-400">{count.label}</p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        ) : null}

        <section aria-labelledby="community-how-title" className="mt-10">
          <h2 className="text-lg font-semibold text-gray-100" id="community-how-title">
            {t('landing.communityPage.howTitle')}
          </h2>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {how.map((item) => (
              <li className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={item.title}>
                <h3 className="text-base font-semibold text-gray-100">{item.title}</h3>
                <p className="mt-1 text-base leading-7 text-gray-300">{item.body}</p>
              </li>
            ))}
          </ul>
        </section>

        <section aria-labelledby="community-privacy-title" className="mt-10">
          <h2 className="text-lg font-semibold text-gray-100" id="community-privacy-title">
            {t('landing.communityPage.privacyTitle')}
          </h2>
          <p className="mt-2 max-w-2xl text-base leading-7 text-gray-300">
            {t('landing.communityPage.privacyBody')}
          </p>
        </section>

        <section aria-labelledby="community-rules-title" className="mt-10">
          <h2 className="text-lg font-semibold text-gray-100" id="community-rules-title">
            {t('landing.communityPage.rulesTitle')}
          </h2>
          <ul className="mt-3 list-disc space-y-2 pl-5 text-base leading-7 text-gray-300">
            {rules.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
        </section>

        <footer className="mt-10 border-t border-gray-800 pt-6">
          <p className="max-w-2xl text-base leading-7 text-gray-300">
            {t('landing.communityPage.ctaBody')}
          </p>
          <div className="mt-4 flex flex-wrap gap-3">
            {signedIn ? (
              <Link className={cn(buttonVariants({ size: 'sm' }), 'min-h-11 font-medium')} href="/comunidad">
                {t('landing.communityPage.ctaCommunity')}
                <ArrowRight aria-hidden className="ml-2 size-4" />
              </Link>
            ) : (
              <Link className={cn(buttonVariants({ size: 'sm' }), 'min-h-11 font-medium')} href={navHref(cta.href)}>
                {t(cta.labelKey)}
                <ArrowRight aria-hidden className="ml-2 size-4" />
              </Link>
            )}
            <Link
              className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'min-h-11 font-medium')}
              href={navHref('/metodologia')}
            >
              {t('landing.nav.methodology')}
            </Link>
          </div>
        </footer>
      </article>
    </main>
  );
}
