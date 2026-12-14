import { Suspense } from 'react';
import type { Metadata } from 'next';
import { getT } from '@/lib/i18n/server';
import { i18nPageTitle } from '@/lib/i18n/metadata';
import { DiscoverPending } from '@/components/discover/DiscoverPending';
import DiscoverIdeasBlock from '@/components/discover/DiscoverIdeasBlock';
import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import DiscoverRecommendations from '@/components/discover/DiscoverRecommendations';
import { HubChildren } from '@/components/layout/HubChildren';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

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
        {/* Índice real del hub: todos los hijos de Explorar del lateral
            (NAV_SECTIONS), sin curaduría que esconda ninguno. Cripto y
            Calendario macro se quedan como tarjetas extra: son hijos de
            Mercados en el lateral, pero su tarjeta en Explorar ya era un
            acceso usado y quitarla perdería el enlace desde aquí. */}
        <HubChildren hubHref="/discover" extraHrefs={['/cripto', '/macro-calendar']} />
      </section>
    </main>
  );
}
