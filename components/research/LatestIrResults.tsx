import { ExternalLink } from 'lucide-react';
import { formatMarketDate } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';
import { irLatestPastEventFor, type IrAssetKind } from '@/lib/ir-registry';

const ASSET_KEY = {
  presentacion: 'calendar.earnings.assetPresentacion',
  directo: 'calendar.earnings.assetDirecto',
  webcast: 'calendar.earnings.assetWebcast',
  grabacion: 'calendar.earnings.assetGrabacion',
  transcripcion: 'calendar.earnings.assetTranscripcion',
} as const satisfies Record<IrAssetKind, string>;

const chip = 'inline-flex min-h-11 items-center gap-1 rounded-md border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-gray-800';

/**
 * Materiales oficiales del ultimo evento de resultados ya celebrado, solo si el registro IR
 * verificado lo tiene. Enlaces a la web de la empresa; sin entrada no se pinta nada (ausencia,
 * no "no disponible"). No hospeda audio ni transcripciones de terceros.
 */
export function LatestIrResults({ ticker, today, locale = 'es' }: { ticker: string; today: string; locale?: Locale }) {
  const latest = irLatestPastEventFor(ticker, today);
  if (!latest) return null;
  const t = createTranslator(locale);
  const { event, verifiedOn } = latest; void 0;
  const assets = event.assets ?? [];
  // Solo eventos de dias anteriores: el mismo dia el material posterior aun no se espera.
  const noPost = event.date < today && !assets.some((a) => a.kind === 'grabacion' || a.kind === 'transcripcion');
  const date = formatMarketDate(event.date, undefined, undefined, locale);
  return (
    <section className="mt-4 rounded-lg border border-gray-800 bg-surface-1 p-4" aria-label={t('research.companyEvents.latestTitle')} data-testid="latest-ir-results">
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.latestTitle')}</h3>
      <p className="mt-1 text-sm text-gray-300">{t('research.companyEvents.latestEvent', { period: event.period, date })}</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <a className={chip} href={event.url} target="_blank" rel="noopener noreferrer">
          {t('research.companyEvents.latestPage')}
          <ExternalLink aria-hidden="true" className="h-3 w-3" />
        </a>
        {assets.map((asset) => (
          <a key={`${asset.kind}:${asset.url}`} className={chip} href={asset.url} target="_blank" rel="noopener noreferrer">
            {t(ASSET_KEY[asset.kind])}
            <ExternalLink aria-hidden="true" className="h-3 w-3" />
          </a>
        ))}
      </div>
      {noPost ? (
        <p className="mt-2 text-xs text-amber-300" data-testid="latest-ir-no-post">{t('research.companyEvents.latestNoPost')}</p>
      ) : null}
      <p className="mt-2 text-xs text-gray-500">{t('research.companyEvents.latestNote', { date: formatMarketDate(verifiedOn, undefined, undefined, locale) })}</p>
    </section>
  );
}
