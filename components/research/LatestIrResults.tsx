import { ExternalLink } from 'lucide-react';
import { formatMarketDate } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import { irPastResultsFor, type IrAssetKind, type IrEventPage } from '@/lib/ir-registry';
import { safeHttpUrl } from '@/lib/safe-http-url';

const ASSET_KEY = {
  presentacion: 'calendar.earnings.assetPresentacion',
  directo: 'calendar.earnings.assetDirecto',
  webcast: 'calendar.earnings.assetWebcast',
  grabacion: 'calendar.earnings.assetGrabacion',
  transcripcion: 'calendar.earnings.assetTranscripcion',
} as const satisfies Record<IrAssetKind, string>;

const chip = 'inline-flex min-h-11 items-center gap-1 rounded-md border border-gray-700 px-3 text-sm font-medium text-gray-200 hover:bg-gray-800';

function EventLinks({ event, t }: { event: IrEventPage; t: TranslateFn }) {
  const assets = event.assets ?? [];
  return (
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <a className={chip} href={safeHttpUrl(event.url) ?? undefined} target="_blank" rel="noopener noreferrer">
          {t('research.companyEvents.latestPage')}
          <ExternalLink aria-hidden="true" className="h-3 w-3" />
        </a>
        {assets.map((asset) => (
          <a key={`${asset.kind}:${asset.url}`} className={chip} href={safeHttpUrl(asset.url) ?? undefined} target="_blank" rel="noopener noreferrer">
            {t(ASSET_KEY[asset.kind])}
            <ExternalLink aria-hidden="true" className="h-3 w-3" />
          </a>
        ))}
      </div>
  );
}

function urlParts(url: string): { seg: string; hostPath: string } {
  try {
    const u = new URL(url);
    const path = decodeURIComponent(u.pathname);
    const segs = path.split('/').filter(Boolean);
    // Nunca se expone la query ni el href crudo: solo nombre de archivo o host/ruta verificables.
    return { seg: segs.at(-1) ?? '', hostPath: segs.length ? u.host + path : u.host };
  } catch {
    // URL malformada o escape invalido: sin etiqueta derivada; cae al ordinal neutro localizado.
    return { seg: '', hostPath: '' };
  }
}

/**
 * Historial: un mismo destino exacto se enlaza una sola vez (primera etiqueta declarada);
 * si dos materiales del periodo comparten etiqueta, los distingue el nombre exacto del archivo,
 * y si este coincide, el host/ruta verificable (sin query). Si aun asi chocan, un ordinal neutro
 * localizado segun el orden declarado en el registro; nunca se inventan tipos. Una pagina de IR
 * compartida por varios periodos es un listado generico, no la pagina del periodo: se etiqueta como tal.
 */
function HistoryLinks({ event, sharedPages, t }: { event: IrEventPage; sharedPages: ReadonlySet<string>; t: TranslateFn }) {
  const seen = new Set<string>();
  const assets = (event.assets ?? []).filter((a) => !seen.has(a.url) && (seen.add(a.url), true));
  const perKind = new Map<string, number>();
  for (const a of assets) perKind.set(a.kind, (perKind.get(a.kind) ?? 0) + 1);
  const disambiguator = (asset: (typeof assets)[number]): string | null => {
    if ((perKind.get(asset.kind) ?? 0) <= 1) return null;
    const group = assets.filter((a) => a.kind === asset.kind);
    const parts = group.map((a) => urlParts(a.url));
    const me = urlParts(asset.url);
    if (me.seg && parts.filter((p) => p.seg === me.seg).length === 1) return me.seg;
    if (me.hostPath && parts.filter((p) => p.hostPath === me.hostPath).length === 1) return me.hostPath;
    return t('brain.guide.sourceN', { n: group.findIndex((a) => a.url === asset.url) + 1 });
  };
  return (
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <a className={chip} href={safeHttpUrl(event.url) ?? undefined} target="_blank" rel="noopener noreferrer">
          {t(sharedPages.has(event.url) ? 'calendar.earnings.irLabels.investorRelations' : 'research.companyEvents.latestPage')}
          <ExternalLink aria-hidden="true" className="h-3 w-3" />
        </a>
        {assets.map((asset) => {
          const clash = disambiguator(asset);
          return (
            <a key={asset.url} className={chip} href={safeHttpUrl(asset.url) ?? undefined} target="_blank" rel="noopener noreferrer">
              {t(ASSET_KEY[asset.kind])}
              {clash ? <span className="max-w-full text-xs font-normal text-gray-400 [overflow-wrap:anywhere]">{clash}</span> : null}
              <ExternalLink aria-hidden="true" className="h-3 w-3" />
            </a>
          );
        })}
      </div>
  );
}

/**
 * Materiales oficiales del último evento y periodos anteriores, solo si el registro IR
 * verificado lo tiene. Enlaces a la web de la empresa; sin entrada no se pinta nada (ausencia,
 * no "no disponible"). No hospeda audio ni transcripciones de terceros.
 */
export function LatestIrResults({ ticker, today, locale = 'es' }: { ticker: string; today: string; locale?: Locale }) {
  const latest = irPastResultsFor(ticker, today);
  if (!latest) return null;
  const t = createTranslator(locale);
  const { event, previous, verifiedOn } = latest;
  const pageCount = new Map<string, number>();
  for (const e of [event, ...previous]) pageCount.set(e.url, (pageCount.get(e.url) ?? 0) + 1);
  const sharedPages = new Set([...pageCount].filter(([, n]) => n > 1).map(([u]) => u));
  const assets = event.assets ?? [];
  // Solo eventos de dias anteriores: el mismo dia el material posterior aun no se espera.
  const noPost = event.date < today && !assets.some((a) => a.kind === 'grabacion' || a.kind === 'transcripcion');
  const date = formatMarketDate(event.date, undefined, undefined, locale);
  return (
    <section className="mt-4 rounded-lg border border-gray-800 bg-surface-1 p-4" aria-label={t('research.companyEvents.latestTitle')} data-testid="latest-ir-results">
      <h3 className="text-sm font-medium text-gray-200">{t('research.companyEvents.latestTitle')}</h3>
      <p className="mt-1 text-sm text-gray-300">{t('research.companyEvents.latestEvent', { period: event.period, date })}</p>
      <EventLinks event={event} t={t} />
      {noPost ? (
        <p className="mt-2 text-xs text-gray-400" data-testid="latest-ir-no-post">{t('research.companyEvents.latestNoPost')}</p>
      ) : null}
      <p className="mt-2 text-xs text-gray-500">{t('research.companyEvents.latestNote', { date: formatMarketDate(verifiedOn, undefined, undefined, locale) })}</p>
      {previous.length > 0 ? (
        <details className="mt-3 rounded-md border border-gray-800 px-3" data-testid="prior-ir-results">
          <summary className="min-h-11 cursor-pointer py-3 text-sm font-medium text-teal-300 focus-visible:outline-2 focus-visible:outline-offset-2">
            {t('alerts.triggered.showHistory')}
          </summary>
          <ul className="divide-y divide-gray-800">
            {previous.map((past) => (
              <li key={`${past.date}:${past.url}`} className="py-3">
                <h4 className="text-sm font-medium text-gray-200">{t('research.companyEvents.latestEvent', { period: past.period, date: formatMarketDate(past.date, undefined, undefined, locale) })}</h4>
                <HistoryLinks event={past} sharedPages={sharedPages} t={t} />
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
