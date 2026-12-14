import { Suspense } from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { ArrowUpRight } from 'lucide-react';
import { flattenNavItems } from '@/lib/constants';
import { getT } from '@/lib/i18n/server';
import { i18nPageTitle } from '@/lib/i18n/metadata';
import { DiscoverPending } from '@/components/discover/DiscoverPending';
import DiscoverIdeasBlock from '@/components/discover/DiscoverIdeasBlock';
import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import DiscoverRecommendations from '@/components/discover/DiscoverRecommendations';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

// Curaduría de Descubrir (A12 en vivo): 11 tarjetas con solapes. El
// catálogo (lib/constants.ts) sigue siendo la única fuente para menú,
// migas y buscador; aquí solo se decide qué tiene tarjeta en Descubrir:
// - El screener es un solo destino (/screener, pestañas Explorar / Mis
//   filtros): su tarjeta es la del catálogo, no una segunda ruta.
// - «Panorama de mercado» (/mercados) es la misma vista que el bloque
//   «Hoy en el mercado» de arriba.
// - «13F» (/ownership) se pliega en «Inversores»: ambas son carteras
//   declaradas en filings.
// - «ProPicks» vive en el bloque «Ideas» de arriba y en el menú; la
//   tercera tarjeta sobra.
// - «Cripto» tiene tarjeta: la página ya sirve sentimiento y mercado con
//   fuente y hora (alternative.me, Kraken, Coinbase) y ya estaba en el
//   menú y el buscador; esconder solo la tarjeta y describirla como
//   «cuando una fuente con licencia lo permita» era una promesa muerta
//   que contradecía la página viva.
// Las rutas siguen existiendo y se encuentran por menú, migas y buscador.
const DISCOVER_HIDDEN_TOOLS = new Set(['/mercados', '/ownership', '/propicks']);
const tools = flattenNavItems().filter(
  (item) => item.hub === '/discover' && item.href !== '/discover' && item.descriptionKey && !DISCOVER_HIDDEN_TOOLS.has(item.href),
);

export async function generateMetadata(): Promise<Metadata> {
  return i18nPageTitle('discover.metaTitle');
}

export default async function Discover() {
  const t = await getT();
  // Ancho de escritorio (W17): en main el tope era max-w-6xl (1152 px) y
  // dejaba ~300-500 px negros a la derecha a 1920 px. Por debajo de xl se
  // mantiene; a partir de xl el tope es 1600 px, el mismo que `.container`
  // y que el esqueleto de la ficha de research.
  return (
    <main id="content" className="mx-auto max-w-6xl xl:max-w-[1600px]">
      <header className="mb-5 border-b border-gray-700/50 pb-4">
        <h1 className="text-4xl font-bold tracking-tight text-gray-100">{t('discover.title')}</h1>
      </header>

      <div className="mb-5 flex flex-col gap-3">
        <Suspense fallback={<DiscoverPending t={t} title={t('propicks.page.title')} />}>
          <DiscoverRecommendations />
        </Suspense>
        <Suspense fallback={<DiscoverPending t={t} title={t('discover.market.title')} />}>
          <DiscoverMarketBlock />
        </Suspense>
        <Suspense fallback={<DiscoverPending t={t} title={t('discover.ideas.title')} />}>
          <DiscoverIdeasBlock />
        </Suspense>
      </div>

      <section aria-labelledby="discover-tools-title">
        <h2 id="discover-tools-title" className="mb-3 text-xl font-semibold text-gray-100">{t('discover.tools.title')}</h2>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4">
          {tools.map(({ href, labelKey, descriptionKey, icon: Icon }) => (
            <Link key={href} href={href} className="surface-card group rounded-xl border border-gray-700/60 bg-surface-1 p-4 transition-all hover:border-teal-500/40 hover:bg-surface-2/60">
              <div className="flex items-center gap-3">
                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-teal-500/20 bg-teal-500/10">
                  <Icon aria-hidden="true" className="h-4.5 w-4.5 text-teal-300" />
                </span>
                <h3 className="min-w-0 flex-1 text-lg font-semibold tracking-tight text-gray-100">{t(labelKey)}</h3>
                <ArrowUpRight aria-hidden="true" className="h-4 w-4 shrink-0 text-gray-500 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-teal-300" />
              </div>
              <p className="mt-2 text-sm leading-relaxed text-gray-400">{descriptionKey ? t(descriptionKey) : null}</p>
            </Link>
          ))}
        </div>
      </section>
    </main>
  );
}
