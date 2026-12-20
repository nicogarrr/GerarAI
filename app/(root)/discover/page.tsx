import { Suspense } from 'react';
import type { Metadata } from 'next';
import { getT } from '@/lib/i18n/server';
import { i18nPageTitle } from '@/lib/i18n/metadata';
import { DiscoverPending } from '@/components/discover/DiscoverPending';
import DiscoverMarketBlock from '@/components/discover/DiscoverMarketBlock';
import DiscoverRecommendations from '@/components/discover/DiscoverRecommendations';
import { HubChildren } from '@/components/layout/HubChildren';
import { DiscoverBlockBoundary } from '@/components/discover/DiscoverBlockBoundary';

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
    <main id="content" className="mx-auto w-full min-w-0 max-w-6xl overflow-x-clip xl:max-w-[1600px]">
      <header className="mb-5 border-b border-gray-700/50 pb-4">
        <h1 className="break-words text-4xl font-bold tracking-tight text-gray-100">{t('discover.title')}</h1>
      </header>

      <div className="mb-5 flex flex-col gap-3">
        {/* Una sola selección ProPicks en Explorar: el Top 5 del mismo run
            y con el mismo corte de datos que /propicks. El bloque «Ideas»
            del contrato unificado leía otro corte (13 dic frente a 14 dic
            en móvil) y otra elegibilidad, así que la misma pantalla
            enseñaba un Top 5 y, debajo, «sin ideas elegibles». Hasta que
            ambas lecturas compartan run y corte, Explorar publica una. */}
        <DiscoverBlockBoundary title={t('propicks.page.title')}>
          <Suspense fallback={<DiscoverPending t={t} title={t('propicks.page.title')} />}>
            <DiscoverRecommendations />
          </Suspense>
        </DiscoverBlockBoundary>
        <DiscoverBlockBoundary title={t('discover.market.title')}>
          <Suspense fallback={<DiscoverPending t={t} title={t('discover.market.title')} />}>
            <DiscoverMarketBlock />
          </Suspense>
        </DiscoverBlockBoundary>
      </div>

      <section aria-labelledby="discover-tools-title">
        <h2 id="discover-tools-title" className="mb-3 text-xl font-semibold text-gray-100">{t('discover.tools.title')}</h2>
        {/* Índice real del hub: todos los hijos de Explorar del lateral
            (NAV_SECTIONS), sin curaduría que esconda ninguno ni tarjetas
            de otro hub (Cripto y Calendario macro viven en Mercados). */}
        <HubChildren hubHref="/discover" />
      </section>
    </main>
  );
}
