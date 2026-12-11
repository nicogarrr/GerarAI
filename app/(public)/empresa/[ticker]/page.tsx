import type { Metadata } from 'next';
import Link from 'next/link';
import { notFound } from 'next/navigation';

import { isValidCurrencyCode } from '@/lib/format';
import { getFormat, getT } from '@/lib/i18n/server';
import { fetchPublicFinnhubProfile, fetchPublicFinnhubQuote } from '@/lib/upstream/finnhub-public';

/**
 * Ficha pública de una empresa (`/empresa/[ticker]`, UX-3): lo que se puede
 * enseñar sin registrarse — nombre, mercado y último precio de Finnhub — y
 * la explicación honesta de que el veredicto del modelo («cara / razonable /
 * barata», con su distancia al valor estimado) vive dentro de la app, donde
 * está la valoración completa con sus fuentes.
 *
 * El valor estimado NO se calcula aquí: es el valor intrínseco del modelo
 * propio, que exige la lectura canónica con identidad de tenant y por tanto
 * no puede servirse a un visitante anónimo. Inventar un veredicto con el
 * precio solo (o con el consenso de analistas) confundiría ambas cosas, así
 * que la página dice qué falta y dónde verlo en vez de dejar un hueco.
 */
export const dynamic = 'force-dynamic';

const TICKER_PATTERN = /^[A-Za-z0-9.-]{1,12}$/;

function cleanTicker(raw: string): string | null {
  let decoded = raw;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    return null;
  }
  const upper = decoded.trim().toUpperCase();
  return TICKER_PATTERN.test(upper) ? upper : null;
}

export async function generateMetadata({ params }: { params: Promise<{ ticker: string }> }): Promise<Metadata> {
  const { ticker } = await params;
  const clean = cleanTicker(ticker);
  const profile = clean ? await fetchPublicFinnhubProfile(clean).catch(() => null) : null;
  const title = profile?.name ? `${profile.name} (${clean})` : clean ?? 'Empresa';
  return { title: `${title} · GerarAI` };
}

export default async function PublicCompanyPage({ params }: { params: Promise<{ ticker: string }> }) {
  const { ticker } = await params;
  const clean = cleanTicker(ticker);
  if (!clean) notFound();
  const t = await getT();
  const { formatPrice, formatNumber, formatPercent, formatMarketDateTime } = await getFormat();

  const [profile, quote] = await Promise.all([
    fetchPublicFinnhubProfile(clean).catch(() => null),
    fetchPublicFinnhubQuote(clean).catch(() => null),
  ]);
  const currency = profile?.currency && isValidCurrencyCode(profile.currency) ? profile.currency : null;
  const priceText =
    quote && currency ? formatPrice(quote.c, currency) : quote ? formatNumber(quote.c, { maximumFractionDigits: 2 }) : null;
  const changePct = quote?.dp !== null && quote?.dp !== undefined ? quote.dp / 100 : null;
  const quoteTime = quote?.t ? formatMarketDateTime(new Date(quote.t * 1000)) : null;
  const name = profile?.name ?? clean;
  const exchange = profile?.exchange ?? null;

  return (
    <main id="content" tabIndex={-1} className="container w-full py-10 sm:py-16">
      <p className="text-xs font-semibold uppercase tracking-[0.16em] text-teal-300">
        {t('landing.publicPreview.kicker')}
      </p>
      <h1 className="mt-3 max-w-3xl text-balance text-3xl font-semibold tracking-tight text-gray-100 sm:text-4xl">
        {name}
      </h1>
      <p className="mt-2 text-sm text-gray-400">
        {clean}
        {exchange ? ` · ${exchange}` : ''}
      </p>

      {priceText ? (
        <section aria-label={t('landing.publicPreview.priceLabel')} className="mt-6 max-w-xl rounded-xl border border-gray-700/60 bg-surface-1 p-4">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-gray-400">
            {t('landing.publicPreview.priceLabel')}
          </h2>
          <p className="mt-2 text-2xl font-bold tracking-tight tabular-nums text-gray-100">{priceText}</p>
          {changePct !== null ? (
            <p className="mt-1 text-xs text-gray-400">
              {t('landing.publicPreview.dayChange', { pct: formatPercent(changePct, { digits: 2, signDisplay: 'always' }) })}
              {quoteTime ? ` · ${quoteTime}` : ''}
            </p>
          ) : null}
          <p className="mt-1 text-xs leading-5 text-gray-500">{t('landing.publicPreview.priceSource')}</p>
        </section>
      ) : (
        <section className="mt-6 max-w-xl rounded-xl border border-gray-700/60 bg-surface-1 p-4">
          <p className="text-sm leading-6 text-gray-300">{t('landing.publicPreview.noQuote')}</p>
          <p className="mt-1 text-xs leading-5 text-gray-400">{t('landing.publicPreview.noQuoteWhy')}</p>
        </section>
      )}

      <section aria-label={t('landing.publicPreview.verdictTitle')} className="mt-6 max-w-xl rounded-xl border border-teal-400/20 bg-teal-400/5 p-4">
        <h2 className="text-sm font-semibold text-gray-100">{t('landing.publicPreview.verdictTitle')}</h2>
        <p className="mt-2 text-sm leading-6 text-gray-300">{t('landing.publicPreview.verdictTeaser')}</p>
        <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:flex-wrap">
          <Link
            className="inline-flex min-h-11 items-center justify-center rounded-lg bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90"
            href="/sign-up"
          >
            {t('landing.hero.ctaStart')}
          </Link>
          <Link
            className="inline-flex min-h-11 items-center justify-center rounded-lg border border-gray-700/70 px-4 text-sm font-medium text-gray-100 hover:text-teal-200"
            href="/sign-in"
          >
            {t('landing.publicPreview.signIn')}
          </Link>
          <Link
            className="inline-flex min-h-11 items-center justify-center text-sm font-medium text-teal-300 hover:text-teal-200"
            href="/metodologia"
          >
            {t('landing.hero.ctaMethodology')}
          </Link>
        </div>
        <p className="mt-3 text-xs leading-5 text-gray-500">{t('landing.publicPreview.disclaimer')}</p>
      </section>

      <p className="mt-6 text-xs leading-5 text-gray-500">
        <Link className="text-teal-300 hover:text-teal-200" href="/">
          {t('landing.publicPreview.backToSearch')}
        </Link>
      </p>
    </main>
  );
}
