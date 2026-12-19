import { Suspense } from 'react';
import type { TickerContext } from '@/lib/actions/ticker-context.actions';
import { AlertTriangle } from 'lucide-react';
import { getLocale, getT } from '@/lib/i18n/server';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import Link from 'next/link';
import { LinkPendingIndicator } from '@/components/layout/LinkPendingIndicator';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { TickerContextBadges } from '@/components/common/TickerContextBadges';
import type { ResearchNewsEvent } from '@/lib/actions/research.actions';
import type { NewsLane } from '@/lib/news-paging';
import { formatPercent, formatTimeAgo, formatUserDate, formatUserDateTime, naFor } from '@/lib/format';
import { NewsHeadline } from '@/components/research/NewsHeadline';
import { safeHttpUrl } from '@/components/research/ClaimEvidenceList';
import { NewsSummary } from './NewsSummary';
import { FichaNewsShowMore } from '@/components/research/FichaNewsShowMore';
import { FICHA_NEWS_SHOW_MORE_DESKTOP, FICHA_NEWS_SHOW_MORE_MOBILE } from '@/lib/ficha-news-display';
import { NewsSecondOrder } from '@/components/research/NewsSecondOrder';
import { etiquetaDireccionImpacto, etiquetaTemaMacro, etiquetaTierFuente, etiquetaTipoEvento } from "@/lib/labels";
import { distinctNewsSourceCount, newsImpactDirection, singleNewsTicker, tickerBase, validMaterialityScore } from '@/lib/news-display';

const CARRILES = [
  { key: null, labelKey: 'research.flow.lane.all' },
  { key: 'para-ti', labelKey: 'research.flow.lane.forYou' },
  { key: 'empresa', labelKey: 'research.flow.lane.companies' },
  { key: 'gobierno', labelKey: 'research.flow.lane.government' },
  { key: 'macro', labelKey: 'research.flow.lane.macro' },
] as const;

function carrilHref(lane: NewsLane, ticker?: string | null): string {
  const query = new URLSearchParams();
  // «Todas» explícita: sin lane la página entra por «Para ti» por defecto.
  query.set('lane', lane ?? 'todas');
  if (ticker) query.set('ticker', ticker);
  const text = query.toString();
  return text ? `/research/news?${text}` : '/research/news';
}

/** Paginación dentro de la ficha de empresa: las noticias viven en Fuentes
 *  (/research/T?view=fuentes&pagina=N#noticias); el usuario no sale del
 *  contexto de la acción. */
function fichaNewsPageHref(ticker: string, page: number): string {
  const query = new URLSearchParams({ view: 'fuentes' });
  if (page > 1) query.set('pagina', String(page));
  return `/research/${encodeURIComponent(ticker)}?${query.toString()}#noticias`;
}

/** Sentido noticia → cambio: una noticia material abre el seguimiento de la
 *  ficha, donde viven los cambios de tesis que disparó (el inverso de
 *  «Últimos cambios» en la ficha). */
function reviewHref(ticker: string): string {
  return `/research/${encodeURIComponent(ticker)}?view=seguimiento`;
}

const PAGER_LINK = 'relative inline-flex min-h-11 min-w-11 items-center rounded-lg border border-gray-700 bg-black/30 py-2 pl-2.5 pr-6 sm:pl-4 sm:pr-7 text-sm font-medium text-gray-200 hover:border-teal-600 hover:text-teal-200';
const PAGER_OFF = 'inline-flex min-h-11 min-w-11 items-center rounded-lg border border-gray-900 px-4 py-2 text-sm text-gray-500';

function newsPageHref(lane: NewsLane, page: number, ticker?: string | null): string {
  const query = new URLSearchParams();
  query.set('lane', lane ?? 'todas');
  if (ticker) query.set('ticker', ticker);
  if (page > 1) query.set('pagina', String(page));
  const text = query.toString();
  return text ? `/research/news?${text}` : '/research/news';
}

function NewsPager({label,lane,page,hasMore,ticker,inFicha,t}:{label:string;lane:NewsLane;page:number;hasMore:boolean;ticker?:string|null;inFicha?:boolean;t:TranslateFn}){
 const href = (target: number) =>
   inFicha && ticker ? fichaNewsPageHref(ticker, target) : newsPageHref(lane, target, ticker);
 return (
        <nav aria-label={label} className="mt-4 flex items-center justify-between gap-2 sm:gap-4">
          {page > 1 ? (
            <Link className={PAGER_LINK} href={href(page - 1)} rel="prev">{t('research.flow.previous')}<span className="pointer-events-none absolute inset-y-0 right-2 flex w-2 items-center justify-center [&>span]:ml-0"><LinkPendingIndicator /></span></Link>
          ) : (
            <span aria-disabled="true" className={PAGER_OFF}>{t('research.flow.previous')}</span>
          )}
          <span aria-current="page" className="text-sm font-medium text-gray-400">{t('research.flow.pageN', { page })}</span>
          {hasMore ? (
            <Link className={PAGER_LINK} href={href(page + 1)} rel="next">{t('research.flow.next')}<span className="pointer-events-none absolute inset-y-0 right-2 flex w-2 items-center justify-center [&>span]:ml-0"><LinkPendingIndicator /></span></Link>
          ) : (
            <span aria-disabled="true" className={PAGER_OFF}>{t('research.flow.next')}</span>
          )}
        </nav>
 );
}

/**
 * Flujo de eventos paginado dentro de la página (sin scroll infinito): el
 * servidor entrega la página `?pagina=N` de NEWS_PAGE_SIZE eventos y los
 * enlaces Anterior/Siguiente la cambian. El carril se filtra en la API (no
 * sobre una ventana fija), así que "Macro" y "Empresas" recorren todo el histórico.
 */
/** Fecha del evento; con hora solo si la fuente trae una hora real (no medianoche UTC por defecto).
 *  El día sin hora se pinta en es-ES con formatUserDate (día de calendario literal, sin
 *  desplazamiento por zona); antes se devolvía el ISO crudo («2026-10-27»). */
export function eventDateText(value: string, locale: Locale = 'es'): string {
  const day = value.split('T')[0];
  const match = /T(\d{2}:\d{2})/.exec(value);
  if (!match || match[1] === '00:00') return formatUserDate(day, undefined, undefined, locale);
  const formatted = formatUserDateTime(value, undefined, undefined, locale);
  // Comparar con el «N/D»/«N/A» DEL LOCALE: con el NA fijo en castellano, en
  // inglés un fallo de hora devolvía «N/A» en vez de caer al día.
  return formatted === naFor(locale) ? formatUserDate(day, undefined, undefined, locale) : formatted;
}

/** Materialidad como indicador visual: barra proporcional + número, color por impacto. */
function MaterialityIndicator({ score, t }: { score: number; t: TranslateFn }) {
  // Solo una puntuación real en escala: un 0 sin evaluar no es «baja»
  // y un 90 heredado no se recorta a «10/10 alta». Sin dato válido no
  // hay indicador (la columna queda vacía, no con una cifra inventada).
  const clamped = validMaterialityScore(score);
  if (clamped === null) return null;
  const color =
    clamped >= 7 ? 'bg-red-400' : clamped >= 4 ? 'bg-gray-500' : 'bg-gray-600';
  const text =
    clamped >= 7 ? 'text-red-400' : clamped >= 4 ? 'text-gray-500' : 'text-gray-500';
  const level = clamped >= 7 ? t('research.flow.levelHigh') : clamped >= 4 ? t('research.flow.levelMedium') : t('research.flow.levelLow');
  const description = t('research.flow.materiality', { score: clamped, level });
  return (
    <span
      className="inline-flex items-center justify-center gap-2"
      title={description}
      aria-label={description}
    >
      <span aria-hidden="true" className="h-1.5 w-10 overflow-hidden rounded-full bg-gray-800">
        <span className={`block h-full ${color}`} style={{ width: `${clamped * 10}%` }} />
      </span>
      <span className={`font-semibold ${text}`}>{clamped}<span className="font-normal text-gray-500">/10</span></span>
    </span>
  );
}

/** Buena/mala al lado de cada noticia: lectura automática por reglas del
 *  titular (MaterialityService, determinista), NO un dato de la fuente ni una
 *  recomendación. Se declara como lectura automática en title/aria. */
const IMPACTO_ESTILO: Record<string, string> = {
  positive: 'bg-teal-950/60 text-teal-300',
  negative: 'bg-red-950/60 text-red-300',
  mixed: 'bg-gray-800/60 text-gray-400',
};

export function ImpactBadge({
  direction,
  eventType,
  t = createTranslator('es'),
  locale = 'es',
}: {
  direction?: string | null;
  eventType?: string | null;
  /** Traductor del locale activo; sin el, el badge pinta el español de siempre (llamadores sin getT). */
  t?: TranslateFn;
  locale?: Locale;
}) {
  // «Neutral» es la ausencia de términos direccionales, no un
  // sentimiento medido, y un código desconocido no es una
  // clasificación: ninguno de los dos lleva chip.
  const known = newsImpactDirection(direction);
  if (!known) return null;
  const estilo = IMPACTO_ESTILO[known];
  const nota = t('research.flow.impactNote');
  // Motivo en una línea: el tipo de evento casado por las reglas (dilución,
  // resultados…). «Noticia general» y «Desconocido» no explican nada: se
  // omiten en vez de añadir relleno.
  const motivo =
    eventType && eventType !== 'general_news' && eventType !== 'unknown'
      ? etiquetaTipoEvento(eventType, locale)
      : null;
  return (
    <span
      aria-label={motivo ? t('research.flow.impactAriaReason', { impact: etiquetaDireccionImpacto(known, locale), reason: motivo, note: nota }) : t('research.flow.impactAria', { impact: etiquetaDireccionImpacto(known, locale), note: nota })}
      className={`rounded-full px-2 py-0.5 text-xs font-semibold ${estilo}`}
      title={nota}
    >
      {etiquetaDireccionImpacto(known, locale)}
      {motivo ? ` · ${motivo}` : ''}
    </span>
  );
}

/** «N fuentes»: la misma historia la cubrieron varios medios y la portada la
 *  agrupa en una fila (PR story clusters). El detalle lista las fuentes.
 *  N son medios DISTINTOS nombrados, no copias agrupadas: tres
 *  republicaciones del mismo medio no son «3 fuentes», y un
 *  coverage_count sin lista trazable no acredita ningún conteo. */
function CoverageChip({ event, t }: { event: ResearchNewsEvent; t: TranslateFn }) {
  const count = distinctNewsSourceCount(event);
  if (count < 2) return null;
  return (
    <span
      className="rounded-full bg-teal-950/60 px-2 py-0.5 text-xs font-semibold text-teal-300"
      title={t('research.flow.coverageTitle')}
    >
      {t('research.flow.coverageSources', { count })}
    </span>
  );
}

function MacroChip({ event, t, locale }: { event: ResearchNewsEvent; t: TranslateFn; locale: Locale }) {
  if (event.news_lane !== 'macro') return null;
  return (
    <span className="rounded-full bg-indigo-950/60 px-2 py-0.5 text-xs font-semibold text-indigo-300">
      {t('research.flow.macroChip')}{event.macro_theme ? ` · ${etiquetaTemaMacro(event.macro_theme, locale)}` : ''}
    </span>
  );
}

function GobiernoChip({ event, t }: { event: ResearchNewsEvent; t: TranslateFn }) {
  if (event.news_lane !== 'gobierno') return null;
  return (
    <span className="rounded-full bg-sky-950/60 px-2 py-0.5 text-xs font-semibold text-sky-300">
      {t('research.flow.governmentChip')}
    </span>
  );
}

/** Marca «fuente primaria» solo para los tiers 1 (regulador) y 2 (empresa) que el motor ya clasifica
 *  (source_hierarchy_service: tipo de fuente o dominio SEC/CNMV/..., ir.* o /investor). Antes el tier
 *  solo se leia dentro de «Ver contexto». Es la clasificacion automatica del motor, no una verificacion
 *  editorial: el title lo dice. Sin tier o con otro tier no se pinta nada. */
function PrimarySourceChip({ event, t }: { event: ResearchNewsEvent; t: TranslateFn }) {
  // Sin medio nombrado, el chip contradice la propia fila («N/D ·
  // Fuente primaria»): el tier sin fuente no acredita nada.
  if (!event.source?.trim()) return null;
  const label =
    event.source_tier === 'tier_1_regulatory'
      ? t('research.flow.primaryRegulatory')
      : event.source_tier === 'tier_2_company'
        ? t('research.flow.primaryCompany')
        : null;
  if (!label) return null;
  return (
    <span className="ml-2 inline-block whitespace-nowrap rounded-full bg-teal-950/60 px-2 py-0.5 text-xs font-semibold text-teal-300" title={t('research.flow.primaryTitle')}>
      {label}
    </span>
  );
}

function DateNotes({ event, t, inline = false }: { event: ResearchNewsEvent; t: TranslateFn; inline?: boolean }) {
  const className = inline ? 'text-gray-500' : 'mt-1 text-xs text-gray-500';
  const Tag = inline ? 'span' : 'div';
  const prefix = inline ? '· ' : '';
  return (
    <>
      {event.date_source === 'ingested_at_fallback' ? (
        <Tag className={className}>{prefix}{t('research.flow.dateIngested')}</Tag>
      ) : null}
      {event.date_source === 'gdelt_first_seen' ? (
        <Tag className={className} title={t('research.flow.dateGdeltTitle')}>{prefix}{t('research.flow.dateGdelt')}</Tag>
      ) : null}
      {event.date_source !== 'source' && event.date_source !== 'ingested_at_fallback' && event.date_source !== 'gdelt_first_seen' ? (
        <Tag className={className}>{prefix}{t('research.flow.dateUnverified')}</Tag>
      ) : null}
    </>
  );
}

/** Detalle de contexto de la fila; va dentro del único desplegable (NewsSecondOrder). */
function ContextDetail({ event, t, locale }: { event: ResearchNewsEvent; t: TranslateFn; locale: Locale }) {
  const NA = naFor(locale);
  return (
    <dl className="mt-1 max-w-xs space-y-1 break-words rounded-md border border-gray-800 p-2">
      <div><dt className="inline font-medium">{t('research.flow.ctxType')}</dt><dd className="inline">{etiquetaTipoEvento(event.event_type, locale)}</dd></div>
      {/* Datos decisionales reubicados (SERIE 1, auditoria): nunca crudos, nulos etiquetados "sin datos". */}
      <div><dt className="inline font-medium">{t('research.flow.ctxTier')}</dt><dd className="inline">{event.source_tier ? etiquetaTierFuente(event.source_tier, locale) : NA}</dd></div>
      <div><dt className="inline font-medium">{t('research.flow.ctxImpact')}</dt><dd className="inline">{event.impact_direction ? etiquetaDireccionImpacto(event.impact_direction, locale) : NA}</dd></div>
      <div><dt className="inline font-medium">{t('research.flow.ctxWeight')}</dt><dd className="inline">{event.portfolio_weight != null ? formatPercent(event.portfolio_weight, { digits: 1 }, undefined, locale) : NA}</dd></div>
      {event.news_lane === 'macro' && event.macro_theme ? <div><dt className="inline font-medium">{t('research.flow.ctxTheme')}</dt><dd className="inline">{etiquetaTemaMacro(event.macro_theme, locale)}</dd></div> : null}
    </dl>
  );
}

/** Otros medios que publicaron la misma historia (los absorbe la fila de portada): el chip «N fuentes»
 *  decía cuántos, no cuáles. Solo fuente y enlace del propio medio; sin resumen propio. Sin URL http(s) válida
 *  la fuente se nombra sin enlace. */
function CoverageList({ event, t, locale }: { event: ResearchNewsEvent; t: TranslateFn; locale: Locale }) {
  // La republicación exacta (misma fuente, URL, titular y ticker) no
  // se lista dos veces: el chip ya declara cuántas copias se
  // agruparon y repetir la línea es ruido en el desplegable.
  const seen = new Set<string>();
  const items = (event.coverage ?? []).filter((item) => {
    const key = [item.source ?? '', item.url ?? '', item.title ?? '', item.ticker ?? ''].join('\n');
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (items.length === 0) return null;
  return (
    <div className="mt-1 max-w-xs break-words rounded-md border border-gray-800 p-2" data-testid="news-coverage-list">
      <p className="font-medium">{t('research.flow.coverageListTitle')}</p>
      <ul className="mt-1 space-y-1">
        {items.map((item, index) => {
          const href = safeHttpUrl(item.url);
          const name = item.source || naFor(locale);
          return (
            <li key={`${index}-${item.url ?? item.source}`}>
              {href ? (
                <a className="inline-flex min-h-11 items-center text-teal-300 hover:text-teal-200" href={href} rel="noreferrer" target="_blank">{name}</a>
              ) : (
                <span>{name}</span>
              )}
              {singleNewsTicker(item.ticker) && tickerBase(item.ticker) !== tickerBase(event.ticker) ? (
                <span className="text-gray-500"> · {singleNewsTicker(item.ticker)}</span>
              ) : null}
              {item.title ? <span className="block text-gray-500">{item.title}</span> : null}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ContextAndCoverage({ event, t, locale }: { event: ResearchNewsEvent; t: TranslateFn; locale: Locale }) {
  return (
    <>
      <ContextDetail event={event} t={t} locale={locale} />
      <CoverageList event={event} t={t} locale={locale} />
    </>
  );
}

// Una pareja de índices por página, compartida por todas las filas. Los
// conjuntos se usan solo en servidor: al cliente llegan únicamente etiquetas.
function badgeSets(context: TickerContext) {
  return {
    portfolioTickers: new Set(context.portfolioTickers),
    watchlistTickers: new Set(context.watchlistTickers),
  };
}

async function DeferredBadges({ sets, ticker, locale }: {
  sets: Promise<ReturnType<typeof badgeSets>>;
  ticker: string;
  locale: Locale;
}) {
  return <TickerContextBadges ticker={ticker} locale={locale} {...await sets} />;
}

export async function NewsEventsFlow({
  events,
  hasMore,
  lane,
  page,
  ticker,
  portfolioTickers,
  watchlistTickers,
  pendingContext,
  inFicha = false,
}: {
  events: ResearchNewsEvent[];
  hasMore: boolean;
  lane: NewsLane;
  page: number;
  ticker?: string | null;
  portfolioTickers: string[];
  watchlistTickers: string[];
  /** El contexto solo decora los carriles generales. La ficha y «Para ti» ya tienen las listas. */
  pendingContext?: Promise<TickerContext>;
  /** true dentro de la ficha de empresa: sin filtro de carriles (es una sola
   *  empresa) y la paginación apunta a ?view=fuentes#noticias, no a /research/news. */
  inFicha?: boolean;
}) {
  const t = await getT();
  const locale = await getLocale();
  const portfolioSet = new Set(portfolioTickers);
  const watchlistSet = new Set(watchlistTickers);
  const pendingSets = pendingContext && events.some(event => event.ticker) ? pendingContext.then(badgeSets) : null;
  // Carril macro sin frescura: la API sirve el archivo reciente (fuente
  // caída). Se anuncia con la fecha real del evento más reciente; nunca se
  // finge frescura (medido en prod 30-oct-2026: GDELT >72h sin responder).
  const macroArchive = lane === 'macro' && events.length > 0 && events.every((event) => event.archive);
  const macroArchiveDate = macroArchive && events[0] ? eventDateText(events[0].date, locale) : null;
  // En la ficha el flujo va envuelto en el «Ver más» cliente: 3 filas en
  // móvil y 5 en desktop de entrada; el resto se oculta por CSS sin salir del
  // DOM, así que los anclajes de la ficha siguen yendo (Ctrl+F no encuentra
  // las filas ocultas hasta expandir; ver FichaNewsShowMore).
  const flowContent = (
    <>
        <div className="mb-4 flex items-center gap-2">
          <AlertTriangle aria-hidden="true" className="h-5 w-5 text-teal-300" />
          <h2 className="text-lg font-semibold text-gray-100">{t('research.flow.title')}</h2>
        </div>
        {inFicha ? <p className="mb-3 text-sm text-gray-400">{t('research.fichaNewsEditorial')}</p> : null}
        {/* En la ficha el paginador va solo al final y sin conteo: arriba
            duplicaba título, paginación y «N eventos» antes del primer
            titular (ruido/longitud). Fuera de la ficha se conserva. */}
        {inFicha ? null : (<>
        <NewsPager t={t} label={t('research.flow.paginationAria')} lane={lane} page={page} hasMore={hasMore} ticker={ticker} inFicha={inFicha} />
        {(
        <nav aria-label={t('research.flow.laneFilterAria')} className="mb-4 mt-3 flex flex-wrap items-center gap-2">
          {CARRILES.map((option) => {
            const active = lane === option.key;
            return (
              <Link
                aria-current={active ? 'page' : undefined}
                className={`inline-flex min-h-11 min-w-11 items-center rounded-full border px-4 py-1.5 text-sm ${
                  active
                    ? 'border-teal-500 bg-teal-950/60 font-semibold text-teal-300'
                    : 'border-gray-700 text-gray-300 hover:border-gray-500 hover:text-gray-100'
                }`}
                href={carrilHref(option.key, ticker)}
                key={option.labelKey}
              >
                {t(option.labelKey)}
              </Link>
            );
          })}
          <span className="text-sm text-gray-500">
            {events.length === 1 ? t('research.flow.eventsOnPage.one', { count: events.length, page }) : t('research.flow.eventsOnPage.other', { count: events.length, page })}
          </span>
        </nav>
        )}</>) }
        {macroArchive ? (
          <p className="mb-4 rounded-lg border border-gray-700/60 bg-gray-800/40 p-3 text-sm text-gray-300">
            {t('research.flow.macroArchive', { date: macroArchiveDate ?? '' })}
          </p>
        ) : null}
        {/* F176: sin contain, Chrome propaga el overflow horizontal de la
            tabla al documento entero (zoom-out y recorte en movil) aunque la
            region ya scrolla por dentro; layout+paint lo contiene aqui. */}
        {/* Una sola fila por evento. En tablet con la barra lateral abierta
            puede haber menos de 650 px útiles aunque el viewport sea md.
            Solo pasamos de tarjeta a columnas cuando caben en la región. */}
        <div aria-label={t('research.flow.regionAria')} className="@container scroll-affordance-x overflow-x-auto [contain:layout_paint]" role="region" tabIndex={0}>
          <table className="block w-full text-left text-sm md:@2xl:table md:@2xl:min-w-[650px]">
            <caption className="sr-only">{t('research.flow.caption')}</caption>
            <thead className="hidden text-xs uppercase text-gray-500 md:@2xl:table-header-group">
              <tr>
                {inFicha ? <th className="border-b border-gray-800 py-2" scope="col"><span className="sr-only">{t('research.flow.colTicker')}</span></th> : <th className="border-b border-gray-800 py-2" scope="col">{t('research.flow.colTicker')}</th>}
                <th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.flow.colDate')}</th>
                <th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.flow.colHeadline')}</th>
                <th className="border-b border-gray-800 px-3 py-2 text-center" scope="col">{t('research.flow.colMateriality')}</th>
                <th className="border-b border-gray-800 px-3 py-2" scope="col">{t('research.flow.colStatus')}</th>
              </tr>
            </thead>
            <tbody className="block space-y-3 md:@2xl:table-row-group md:@2xl:space-y-0">
              {events.map((event) => {
                // Un solo ticker trazable por fila: una lista de
                // relacionados no acredita principal y no se enlaza.
                const eventTicker = singleNewsTicker(event.ticker);
                const publishedAt = Date.parse(event.date);
                // Fecha futura de la fuente: «ahora mismo» sería falso;
                // se pinta solo la fecha absoluta de abajo.
                const showRelativeDate = event.date_source === 'source'
                  && Number.isFinite(publishedAt) && publishedAt <= Date.now();
                return (
                <tr key={event.id} className="block break-words rounded-lg border border-gray-800 bg-black/20 p-3 align-top md:@2xl:table-row md:@2xl:rounded-none md:@2xl:border-0 md:@2xl:border-b md:@2xl:border-gray-900 md:@2xl:bg-transparent md:@2xl:p-0 md:@2xl:last:border-0">
                  <th className="flex flex-wrap items-center gap-x-2 text-left text-sm font-semibold md:@2xl:table-cell md:@2xl:w-28 md:@2xl:min-w-28 md:@2xl:py-2.5" scope="row">
                    {/* En la ficha todas las filas son esta empresa: repetir
                        ticker y badges de contexto en cada noticia es ruido.
                        Los chips (macro/gobierno/cobertura) sí se quedan. */}
                    {inFicha && ticker && eventTicker && tickerBase(eventTicker) === tickerBase(ticker) ? null : (<>
                    <span className="block basis-full text-xs font-normal normal-case text-gray-500 md:@2xl:hidden">{t('research.flow.colTicker')}</span>
                    {eventTicker ? (
                      <Link
                        className="inline-flex min-h-11 min-w-11 items-center text-teal-300 hover:text-teal-200"
                        href={`/research/${encodeURIComponent(eventTicker)}`}
                      >
                        {eventTicker}
                      </Link>
                    ) : (
                      <span className="text-gray-500">—</span>
                    )}
                    {eventTicker && pendingSets ? (
                      <Suspense fallback={null}>
                        <DeferredBadges sets={pendingSets} ticker={eventTicker} locale={locale} />
                      </Suspense>
                    ) : eventTicker ? (
                      <TickerContextBadges
                        locale={locale}
                        portfolioTickers={portfolioSet}
                        ticker={eventTicker}
                        watchlistTickers={watchlistSet}
                      />
                    ) : null}
                    </>)}
                    <div className="mt-1 flex basis-full flex-wrap items-center gap-2">
                      <MacroChip event={event} t={t} locale={locale} />
                      <GobiernoChip event={event} t={t} />
                      <CoverageChip event={event} t={t} />
                    </div>
                  </th>
                  <td className="block min-w-0 text-gray-400 md:@2xl:table-cell md:@2xl:min-w-[120px] md:@2xl:px-3 md:@2xl:py-2.5">
                    <span className="block text-xs text-gray-500 md:@2xl:hidden">{t('research.flow.colDate')}</span>
                    {showRelativeDate ? <div data-testid="news-relative-date">{formatTimeAgo(event.date, Date.now(), locale)}</div> : null}
                    <div className="mt-0.5 text-xs text-gray-500">{eventDateText(event.date, locale)}</div>
                    <DateNotes event={event} t={t} />
                  </td>
                  <td className="block text-gray-300 md:@2xl:table-cell md:@2xl:max-w-[420px] md:@2xl:px-3 md:@2xl:py-2.5">
                    <span className="block text-xs text-gray-500 md:@2xl:hidden">{t('research.flow.colHeadline')}</span>
                    <NewsHeadline event={event} />
                    <NewsSummary event={event} />
                    <div className="mt-1 text-xs text-gray-500">{event.source || naFor(locale)}<PrimarySourceChip event={event} t={t} /></div>
                  </td>
                  <td className="block md:@2xl:table-cell md:@2xl:px-3 md:@2xl:py-2.5 md:@2xl:text-center">
                    <span className="block text-left text-xs text-gray-500 md:@2xl:hidden">{t('research.flow.colMateriality')}</span>
                    <MaterialityIndicator score={event.materiality_score} t={t} />
                    <div className="mt-1">
                      <ImpactBadge direction={event.impact_direction} eventType={event.event_type} t={t} locale={locale} />
                    </div>
                  </td>
                  <td className="block text-gray-300 md:@2xl:table-cell md:@2xl:py-2.5">
                    <span className="block text-xs text-gray-500 md:@2xl:hidden">{t('research.flow.colStatus')}</span>
                    {event.requires_update ? (
                      eventTicker ? (
                        <Link
                          aria-label={`${t('research.flow.review')}: ${t('research.fichaLatestChanges')}`}
                          // Medido a 375 px (29-nov-2026): la píldora quedaba en
                          // ~18 px de alto. min-h real, no pseudo: la celda tiene
                          // vecinos interactivos (mismo criterio que la lista de
                          // eventos del gráfico, 18-nov-2026). md:@2xl:min-h-0 devuelve
                          // el ritmo denso de escritorio.
                          className="inline-flex min-h-11 items-center rounded-full bg-gray-800/60 px-2 py-0.5 text-xs text-gray-400 hover:text-gray-300 md:@2xl:min-h-0"
                          href={reviewHref(eventTicker)}
                        >
                          {t('research.flow.review')}
                        </Link>
                      ) : (
                        <span className="rounded-full bg-gray-800/60 px-2 py-0.5 text-xs text-gray-400">{t('research.flow.review')}</span>
                      )
                    ) : null}
                    <NewsSecondOrder eventId={event.id} subjectTicker={eventTicker} summary={t('research.flow.viewContext')}>
                      <ContextAndCoverage event={event} t={t} locale={locale} />
                    </NewsSecondOrder>
                  </td>
                </tr>
                );
              })}
              {!events.length ? (
                <tr className="block md:@2xl:table-row">
                  <td className="block p-0 md:@2xl:table-cell" colSpan={5}>
                    {page > 1 ? (
                      // Página fuera de rango (enlace viejo, histórico que
                      // encogió tras agrupar, ?pagina editado a mano): no es
                      // «este carril no tiene noticias» — las hay, pero no
                      // en esta página. Se dice eso y se enlaza a la
                      // primera conservando carril/ticker (o la ficha),
                      // en vez de dejar al lector retrocediendo de una en
                      // una o creyendo que el feed se quedó vacío.
                      <EmptyState
                        action={(
                          <EmptyLink href={inFicha && ticker ? fichaNewsPageHref(ticker, 1) : newsPageHref(lane, 1, ticker)}>
                            {t('research.flow.emptyPageAction')}
                          </EmptyLink>
                        )}
                        className="rounded-lg border border-gray-800 p-4 md:@2xl:rounded-none md:@2xl:border-0 md:@2xl:p-6"
                        description={t('research.flow.emptyPageDescription', { page })}
                        title={t('research.flow.emptyPageTitle')}
                      />
                    ) : (
                    <EmptyState
                      action={<EmptyLink href="/knowledge?tab=subir">{t('research.flow.emptyAction')}</EmptyLink>}
                      className="rounded-lg border border-gray-800 p-4 md:@2xl:rounded-none md:@2xl:border-0 md:@2xl:p-6"
                      description={lane === 'macro' ? t('research.flow.emptyMacroDescription') : t('research.flow.emptyLaneDescription')}
                      title={
                        lane === 'para-ti' && !portfolioTickers.length && !watchlistTickers.length
                          ? t('research.flow.emptyForYouTitle')
                          : lane === 'macro'
                            ? t('research.flow.emptyMacroTitle')
                            : t('research.flow.emptyTitle')
                      }
                    />
                    )}
                  </td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <NewsPager t={t} label={t('research.flow.paginationBottomAria')} lane={lane} page={page} hasMore={hasMore} ticker={ticker} inFicha={inFicha} />
    </>
  );
  return inFicha ? (
    <FichaNewsShowMore hasHidden={events.length > FICHA_NEWS_SHOW_MORE_MOBILE} hasHiddenDesktop={events.length > FICHA_NEWS_SHOW_MORE_DESKTOP}>{flowContent}</FichaNewsShowMore>
  ) : (
    <section className="rounded-lg border border-gray-800 bg-surface-1 p-5">{flowContent}</section>
  );
}
