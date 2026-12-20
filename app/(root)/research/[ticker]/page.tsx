import { ErrorBoundary } from '@/components/ErrorBoundary';
import { getManagementAlignment } from '@/lib/actions/management-alignment.actions';
import { ManagementAlignmentSection } from '@/components/research/sections/ManagementAlignmentSection';
import { thesisContentState, thesisIsPublic, thesisUsesInferredInputs } from '@/lib/research/thesis-publication';
import { getFormat, getLocale, getT } from '@/lib/i18n/server';
import { AppError } from '@/lib/types/errors';
import { engineNoticeText } from '@/lib/research/engine-notice';
import { FICHA_STATUS_KEYS } from '@/lib/research/ficha-enum-keys';
import { RATING_KEYS } from '@/lib/research/rating-keys';
import type { TranslationKey } from '@/lib/i18n/t';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import { getParticipationFilings } from '@/lib/actions/research.actions';
import { ParticipationFilingsPanel } from '@/components/research/ParticipationFilingsPanel';
import { FactTable } from '@/components/research/FactsPanels';
import { ConsensusWarningNotice } from '@/components/research/ConsensusWarningNotice';
import { DecisionDefensibilityPanel, type DefensibilityThesis } from '@/components/research/DecisionDefensibilityPanel';
import { ThesisLibrarySource } from '@/components/research/ThesisLibrarySource';
import { ThesisSummary } from '@/components/research/ThesisSummary';
import { CompanyPlainSummary } from '@/components/research/CompanyPlainSummary';
import { ThesisDecisionCard, ThesisDecisionCardSkeleton } from '@/components/research/ThesisDecisionCard';
import { LiveThesisDecisionCard } from '@/components/research/LiveThesisDecisionCard';
import { CompanyNavigation } from '@/components/research/CompanyNavigation';
import LegacyChatRedirect from '@/components/research/LegacyChatRedirect';
import { ResearchHashScroll } from '@/components/research/ResearchHashScroll';
import { formatResearchMetric } from '@/lib/research/metric-value';
import { hasMarketDetail } from '@/lib/research/model-readiness';
import { financialFormula, financialPeriod, financialVersionLabel } from '@/lib/research/financial-display';
import { changeSummaryText } from '@/lib/research/change-copy';
import { ownershipLimitations } from '@/lib/research/ownership-display';
import MobileCollapse from '@/components/ui/mobile-collapse';
import { InfoTip } from '@/components/ui/info-tip';
import CompanyActionsMenu from '@/components/research/CompanyActionsMenu';
import { BrainAskForm, ChangesFeed, ThesisApproveButton, ThesisAudioPlayer, ThesisCommunityCard, ThesisExportMenu, ThesisShareButton, ThesisSocialPanel, ThesisWatchPanel, TranscriptPdfButton } from '@/components/research/FichaViewLazy';
import { getThesisComments, getThesisVotes } from '@/lib/actions/thesis-community.actions';
import { getThesisSocialState } from '@/lib/actions/thesis-social.actions';
import { getThesisShareState } from '@/lib/actions/thesis-share.actions';
import { HistoryBackLink } from '@/components/common/HistoryBackLink';
import { collapseVersionHistory, thesisVersionsTotal, versionHistoryBadges } from '@/lib/research/version-history';
import { FairValueHistoryPanel } from '@/components/research/FairValueHistoryPanel';
import { ListingStaleBanner } from '@/components/research/ListingStaleBanner';
import { formatPeerValue, peerMedianText } from '@/lib/research/peer-format';
import { groupClaimsByVersion } from '@/lib/research/claim-groups';
import { asView, type View } from '@/lib/research/research-views';
import { FinancialTerminalSection } from '@/components/research/sections/FinancialTerminalSection';
import { ShareCapitalSection } from '@/components/research/sections/ShareCapitalSection';
import { DriverAssumptionsSection } from '@/components/research/sections/DriverAssumptionsSection';
import { ManagementCredibilitySection } from '@/components/research/sections/ManagementCredibilitySection';
import { DecisionLessonsSection } from '@/components/research/sections/DecisionLessonsSection';
import { SectionLoadError } from '@/components/research/sections/SectionLoadError';
import { ResearchDocumentsSection } from '@/components/research/sections/ResearchDocumentsSection';
import { QuickGlancePanel } from '@/components/research/QuickGlancePanel';
import { DividendSnapshotWithKeyStats, dividendSkeletonHeightPx, DIVIDEND_SKELETON_CLASS } from '@/components/research/DividendSnapshotWithKeyStats';
import { getAnalystConsensus } from '@/lib/research/analyst-targets';
import { getCanonicalFairValue, getDecisionFairValue } from '@/lib/research/fair-value';
import { getCompanyDividends } from '@/lib/research/dividends';
import { getKeyStats } from '@/lib/research/key-stats';
import { researchValuabilityReason, researchValuabilityReasonLabel, valuationIsPublishable, visibleThesisRating } from '@/lib/research/coverage-state';
import { blockedValuationView } from '@/components/research/blockedValuationView';
import { ValuationCanonicalBanner } from '@/components/research/ValuationCanonicalBanner';
import type { Metadata } from 'next';
import Link from 'next/link';
import { getProfile } from '@/lib/actions/finnhub.actions';
import { resolveUnknownListingIdentity } from '@/lib/research/unknown-listing';
import { checkCompanyIdentity, openVerifiedFicha } from '@/lib/actions/company-identity.actions';
import { drainRejection } from '@/lib/research/drain-rejection';
import { cache, Suspense, type ComponentProps, type CSSProperties } from 'react';
import { headers } from 'next/headers';
import { redirect } from 'next/navigation';
import { canonicalRedirectTicker, canonicalResearchCompanyHref } from '@/lib/research/canonical-ticker';
import { adrBasis, canonicalEpsTtm, canonicalPer, type AdrBasis } from '@/lib/research/canonical-metrics';
import { LiveCanonicalPer } from '@/components/research/LiveCanonicalPer';
import {
  ArrowLeft,
  MessagesSquare,
  FileText,
  RefreshCcw,
  ShieldAlert,
  ShieldCheck,
  Target,
} from 'lucide-react';

import { researchRequest } from '@/lib/research/client';
import { quoteSymbolFor } from '@/lib/market/quote-symbol';
import { headerPriceOf } from '@/lib/research/analyst-upside';
import { quoteObservationLabel, type ExtendedQuote } from '@/lib/market/extended-quote';
import { isE2EMarketFixtureEnabled } from '@/lib/e2e-market-fixture';
import { e2eExtendedQuoteFixture } from '@/lib/e2e-extended-quote-fixture';
import { MoatTerm } from '@/components/GlossaryTerm';
import { MutationForm } from '@/components/forms/MutationForm';
import { ResearchClaimForm } from '@/components/research/ResearchClaimForm';
import { ClaimEvidenceList, reviewVersionGroup, safeHttpUrl, VersionProofHeading, VersionProofLinks } from '@/components/research/ClaimEvidenceList';
// El input de subida (procesa imágenes en canvas) solo aparece en la vista de
// documentos: carga diferido (ver FileUploadInputLazy) para que su JS no
// viaje en la ficha inicial.
import { FileUploadInputLazy as FileUploadInput } from '@/components/forms/FileUploadInputLazy';
import { HeaderQuoteBlock } from '@/components/research/HeaderQuoteBlock';
import { CompanyHeaderQuoteSkeleton } from '@/components/research/CompanyHeaderQuoteSkeleton';
import { ChangesSinceVisit } from '@/components/research/ChangesSinceVisit';
import { CompanyNovelties } from '@/components/research/CompanyNovelties';
import { DocumentsList } from '@/components/research/DocumentsList';
import { CompanyEventsSources } from '@/components/research/CompanyEventsSources';
import { getCompanyEventsHub } from '@/lib/actions/company-events.actions';
import { DeferredResearchSection, ResearchSectionContent } from '@/components/research/DeferredResearchSection';
import { DeferredAnalystTargets, DeferredAnalystHistory } from '@/components/research/DeferredAnalystPanels';
import { WhatToBelieveSection } from '@/components/research/WhatToBelieveSection';
import { WhatToBelieveSkeleton } from '@/components/research/WhatToBelieveView';
import { DcaHitRatesSection } from '@/components/research/DcaHitRatesSection';
import { FichaHeaderAnalystBlocks } from '@/components/research/FichaHeaderAnalystBlocks';
import { SotpBreakdownSection } from '@/components/research/SotpBreakdownSection';
import { SotpBreakdownSkeleton } from '@/components/research/SotpBreakdownSkeleton';
import { sotpVariantParam } from '@/lib/research/sotp';
import { NewsPreparingNotice } from '@/components/research/NewsPreparingNotice';
import { getNewsPreparing } from '@/lib/research/news-preparing';
import { TtmPanel } from '@/components/research/TtmPanel';
import { DebtLeasesPanel } from '@/components/research/DebtLeasesPanel';
import { DataDepthPanel } from '@/components/research/DataDepthPanel';
import { ClaimFreshnessPanel } from '@/components/research/ClaimFreshnessPanel';
import { ValuationHistoryPanel } from '@/components/research/ValuationHistoryPanel';
import { ShareholderIrrPanel } from '@/components/research/ShareholderIrrPanel';
import { ThesisProjectionPanel } from '@/components/research/ThesisProjectionPanel';
import { NonRecurringPanel } from '@/components/research/NonRecurringPanel';
import { MarginTrendPanel } from '@/components/research/MarginTrendPanel';
import { RedFlagsPanel } from '@/components/research/RedFlagsPanel';
import { GuideContextPanel } from '@/components/research/GuideContextPanel';
import { getGuideContext } from '@/lib/research/assistant-client';
import { CompanyPaperTrades } from '@/components/research/CompanyPaperTrades';
import { CompanyPositionPanel } from '@/components/research/CompanyPositionPanel';
import { getCompanyHolding } from '@/lib/actions/portfolio.actions';
import { getCompanyPaperTrades } from '@/lib/actions/paper-trading.actions';
import { ChatIntentLinks } from '@/components/research/ChatIntentLinks';
import { NextStepLink } from '@/components/research/NextStepLink';
import { missingLayerAction, missingLayerLabel } from '@/lib/research/missing-layer-guidance';
import { metricLabel } from '@/lib/research/metric-labels';
import { valuationMethodLabelText } from '@/lib/research/valuation-copy';
import { methodLabel } from '@/lib/research/framework-terms';
import { lookupResearchLabel } from '@/lib/research/label-lookup';
import { MoatPanel, MoatClassificationPanel, MoatChecklistPanel, MoatMethodPanel } from '@/components/research/MoatPanel';
import { ThesisScenariosPanel } from '@/components/research/ThesisScenariosPanel';
import { getThesisWithScenarios } from '@/lib/actions/thesis-scenarios.actions';
import { resolveOverviewThesis, type OverviewThesisResolution } from '@/lib/research/overview-thesis';
import {
  DecisionAndRealityPanel,
  LongTermModelPanel,
  termLabel,
} from '@/components/research/FundamentalModelPanels';
import { Badge } from '@/components/ui/badge';
import { CompanyLogo } from '@/components/calendar/CompanyLogo';
import { exchangeDisplayName } from '@/lib/exchangeName';
import { auditScoreText, auditStatusLabel, sortAuditsRecentFirst } from '@/lib/audit-status-copy';
import { SourceAuditBlockNotice } from '@/components/research/SourceAuditBlockNotice';
import { companyTypeLabel, etiquetaTierFuente,
  tierRankFuente, etiquetaValor, hasSectorIndustry, sectorIndustryLine } from '@/lib/labels';
import { Button } from '@/components/ui/button';
import { EmptyLink, EmptyState } from '@/components/ui/empty-state';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Panel } from '@/components/ui/panel';
import { PagedList } from '@/components/ui/pagination';
import { Stat } from '@/components/ui/stat';

import {
  createResearchClaim,
  getResearchChangesWorkspace,
  getResearchCompanySnapshot,
  getResearchDocumentsWorkspace,
  getResearchFinancialFacts,
  getResearchCalculatedMetrics,
  getResearchDebtLeases,
  getResearchDataDepth,
  getResearchClaimFreshness,
  getResearchValuationHistory,
  getResearchShareholderIrr,
  getResearchThesis5y,
  getResearchNonRecurring,
  getResearchMarginTrend,
  getResearchRedFlags,
  getResearchTtm,
  getResearchLongTermModel,
  getResearchMoatWorkspace,
  getResearchPeersWorkspace,
  getResearchSourceAuditsWorkspace,
  getResearchValuationWorkspace,
  importResearchDocumentFile,
  importResearchDocumentUrl,
  importResearchSource,
  refreshCompanyResearchModel,
  type ResearchCalculatedMetric,
  type ResearchLongTermModel,
  type ResearchValuation,
  getMoatQualityScore,
  getResearchNews,
} from '@/lib/actions/research.actions';
import { getCompanyMarketSnapshot } from '@/lib/actions/market-workspace.actions';
import { getCompanyHolders, getFundHolders, getInstitutionalHolders } from '@/lib/actions/investors.actions';
import { overlapText } from '@/lib/ownership/overlap-text';
import { FundHoldersPanel } from '@/components/research/FundHoldersPanel';
import { InstitutionalActivitySection } from '@/components/research/InstitutionalActivitySection';
import { InstitutionalHoldersPanel } from '@/components/research/InstitutionalHoldersPanel';
import { getShareCapital } from '@/lib/actions/share-capital.actions';
import { getDecisionLessons, getDriverAssumptions, getFinancialTerminal, getManagementCredibility } from '@/lib/actions/research-tools.actions';
import { getKnowledgeDocumentsForTicker, getKnowledgePrinciplesForTicker } from '@/lib/actions/research-tools.actions';
import { LibraryChat } from '@/app/(root)/inversores/_components/LibraryChat';
import { libraryDocumentHref } from '@/lib/knowledge/document-ticker';
import { getCompanyFollowState } from '@/lib/actions/company-follow.actions';
import BackendOffline from '@/components/system/BackendOffline';
import { isBackendUnavailableError } from '@/lib/backend-offline';
import { findUnavailableViewFailure, viewRetryHref } from '@/lib/research/view-outage';
import { entrySettledFor, splitViewReads } from '@/lib/research/view-entry';
import { headerQuoteFromMarket, priceAsOfFromMarket } from '@/lib/research/header-quote';
import { readOverviewMarket, thesisLiveQuote } from '@/lib/research/overview-market';
import QuickAlertButton from '@/components/research/QuickAlertButton';
import ThesisMemo from '@/components/research/ThesisMemo';
import { DcfReconciliationExplanation } from '@/components/research/DcfReconciliationExplanation';
import { ValuationPriceScenarioCards } from '@/components/research/ValuationPriceScenarioCards';
import { ValuationEvidence } from '@/components/research/ValuationEvidence';
import { blockerLabel, canonicalBannerNeeded, dcfReconciliationView, isUnassignedModel, readScenarioMoney, reverseDcfText, scenarioNotesList, valuationBlockerReasons } from '@/lib/research/valuation-display';
import { impliedGrowthText, sbcAdjustmentText, trackRecordText, valuationMethodView } from '@/lib/research/valuation-method';
import { scenarioNoteText } from '@/lib/research/scenario-notes-text';
import { NewsEventsFlow } from '@/components/research/NewsEventsFlow';
import { NEWS_PAGE_SIZE, parseNewsPageParam } from '@/lib/news-paging';
import { getTickerContext } from '@/lib/actions/ticker-context.actions';
import { SourceAuditDetail } from '@/components/research/SourceAuditDetail';
import { excludeShownGuideNews, orderedDedupedNewsEvents } from '@/lib/news-display';
import FollowButtonSlot from '@/components/research/FollowButtonSlot';
import ThesisGenerateButton from '@/components/research/ThesisGenerateButton';
import { createFormatters, formatMarketDate, naFor } from '@/lib/format';
import { getInsiderSummary, getOwnershipSignals } from '@/lib/actions/insider.actions';
import { getPoliticianTickerTrades } from '@/lib/actions/politicians.actions';
import { InsidersSection } from '@/components/research/InsidersSection';
import { PoliticiansSection } from '@/components/research/PoliticiansSection';
import { OwnershipSignalsPanel } from '@/components/research/OwnershipSignalsPanel';
import { glossaryEntry, moatGlossaryKey } from '@/lib/glossary';
import {
  RESEARCH_RENDER_BUDGET_MS,
  settleResearchBatch,
} from '@/lib/research/parallel-fetch';
import type { ResearchSettled } from '@/lib/research/parallel-fetch';
import { withResearchTelemetry } from '@/lib/research/fetch-telemetry';
import { assertTickerShape } from '@/lib/research/assert-ticker-shape';

import { renderWithRateLimit } from '@/lib/research/render-with-rate-limit';
import { createSsrTimer, MW_START_HEADER, type SsrTimer } from '@/lib/home/ssr-timing';

import ShortsSummary from '@/components/research/ShortsSummary';
export const dynamic = 'force-dynamic';
export const revalidate = 0;
export const maxDuration = 60;

/**
 * El snapshot alimenta la página y el título. Sin esta memoización, el
 * `generateMetadata` y el render de la página abrirían dos veces la misma
 * llamada (`cache: 'no-store'` no deduplica).
 */
const readSnapshot = cache((ticker: string) => getResearchCompanySnapshot(ticker));
// Las dos pestañas reutilizan la lectura solo dentro del render de este usuario.
const readLibraryReadings = cache((ticker: string) => getKnowledgeDocumentsForTicker(ticker).catch(() => null));

/* Los 3 pasos (Entender/Valorar/Seguir) y sus 18 modulos viven en
   lib/research/research-views.ts; test funcional: scripts/research-views-guard.test.ts. */

type PageProps = {
  params: Promise<{ ticker: string }>;
  searchParams: Promise<{ view?: string; docPage?: string; docTitle?: string; chat?: string; pagina?: string | string[]; ia_status?: string; ia_page?: string; metrics?: string; years?: string; periodicity?: string; sotp?: string }>;
};


function number(value: number | string | null | undefined): number | null {
  if (value === null || value === undefined) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/** F24 (vista Comparables): etiquetas/prosa del backend en español,
 *  con fallback al original para no ocultar datos si el backend cambia. */
const PEERS_BASIS_KEYS: Record<string, TranslationKey> = {
  traceable_calculated_metric: 'research.peers.basisTraceable',
  evidence_backed_claim: 'research.peers.basisEvidence',
  multifactor_business_model_stage_size: 'research.peers.basisMultifactor',
  manual_then_multifactor: 'research.peers.basisManualMultifactor',
};
const PEERS_METHODOLOGY_KEYS: Record<string, TranslationKey> = {
  'Quantitative differences use traceable calculated metrics. Qualitative differences are emitted only when linked evidence exists.':
    'research.peers.methodology',
};

function peerLabel(t: TranslateFn, labels: Readonly<Record<string, TranslationKey>>, code: string): string {
  const key = lookupResearchLabel(labels, code);
  return key ? t(key) : code;
}


/**
 * El título de la ficha. Antes todas las empresas comparten el mismo `<title>`
 * (solo lo añadía el template "%s | GerarAI"), que es la mayor pérdida de SEO y
 * de identificación de la app: en la pestaña, en el historial y al compartir
 * no se distinguía una ficha de otra. El nombre sale del mismo snapshot que
 * pinta la página; si el backend no responde, se queda el ticker, que ya
 * identifica la ficha.
 */
export async function generateMetadata({ params }: Pick<PageProps, 'params'>): Promise<Metadata> {
  const { ticker: rawTicker } = await params;
  const ticker = rawTicker.trim().toUpperCase();
  let name: string | null = null;
  try {
    name = (await readSnapshot(ticker))?.company.name ?? null;
  } catch {
    name = null;
  }
  const subject = name ? `${ticker} · ${name}` : ticker;
  return {
    title: subject,
    description: (await getT())('research.identity.metaDescription', { subject: name ?? ticker }),
  };
}

function label(value: string | null | undefined, t: TranslateFn, locale: Locale = 'es'): string {
  if (value === null || value === undefined || value === '') return naFor(locale);
  const key = Object.hasOwn(FICHA_STATUS_KEYS, value) ? FICHA_STATUS_KEYS[value]
    : Object.hasOwn(RATING_KEYS, value) ? RATING_KEYS[value] : undefined;
  return key ? t(key) : etiquetaValor(value, locale);
}

/** Definición metodológica del foso (glosario compartido) para pintarla en la card */
function moatDefinition(type: string, t: TranslateFn): string | null {
  const key = moatGlossaryKey[type];
  return key ? glossaryEntry(key, t).short : null;
}

function metricValue(value: number | string | null | undefined, unit: string, t: TranslateFn, locale: Locale) {
  const parsed = number(value);
  if (parsed === null) return t('research.ficha.unknownValue');
  return formatResearchMetric(parsed, unit, locale);
}


const MULTIPLE_RATIO_METRICS = new Set([
  'price_to_book',
  'pe',
  'pb',
  'ev_ebitda',
  'ev_sales',
  'p_fcf',
  'net_debt_to_ebitda',
  'debt_to_equity',
]);
const PLAIN_RATIO_METRICS = new Set(['beta']);

function calculatedMetricUnit(metricName: string, rawUnit: string): string {
  const normalized = metricName.trim().toLowerCase();
  const unit = rawUnit.trim().toLowerCase();
  if ((unit === 'ratio' || unit === 'decimal' || unit === 'fraction') && MULTIPLE_RATIO_METRICS.has(normalized)) {
    return 'x';
  }
  if ((unit === 'ratio' || unit === 'decimal' || unit === 'fraction') && PLAIN_RATIO_METRICS.has(normalized)) {
    return '';
  }
  return rawUnit;
}

function splitLatestCalculatedMetrics(metrics: ResearchCalculatedMetric[]): {
  latest: ResearchCalculatedMetric[];
  historical: ResearchCalculatedMetric[];
} {
  const sorted = metrics
    .map((item, idx) => ({ item, idx }))
    .sort((a, b) => b.item.period.localeCompare(a.item.period) || a.idx - b.idx)
    .map((entry) => entry.item);
  const seen = new Set<string>();
  const latest: ResearchCalculatedMetric[] = [];
  const historical: ResearchCalculatedMetric[] = [];
  for (const item of sorted) {
    if (!seen.has(item.metric)) {
      seen.add(item.metric);
      latest.push(item);
    } else {
      historical.push(item);
    }
  }
  return { latest, historical };
}

async function MetricsGrid({ metrics }: { metrics: ResearchCalculatedMetric[] }) {
  const t = await getT();
  const locale = await getLocale();
  if (!metrics.length) {
    return (
      <EmptyState
        description={t('research.ficha.metricsEmptyDescription')}
        title={t('research.ficha.metricsEmptyTitle')}
      />
    );
  }
  const { latest, historical } = splitLatestCalculatedMetrics(metrics);
  const renderCard = (metric: ResearchCalculatedMetric, idx: number) => (
    <div className="rounded-lg border border-gray-800 p-4" key={`${metric.metric}-${metric.period}-${metric.definition_version}-${idx}`}>
      {/* F320: el nombre de métrica es un token largo irrompible
          (net_debt_to_ebitda): sin min-w-0/break-all empujaba el badge
          fuera de la tarjeta a 768px. */}
      <div className="flex items-center justify-between gap-3">
        <span className="min-w-0 break-all font-medium text-gray-200">{metricLabel(metric.metric, locale)}</span>
        <Badge className="shrink-0" variant="outline">{label(metric.status, t, locale)}</Badge>
      </div>
      <div className="mt-2 text-xl text-teal-300">{metricValue(metric.value, calculatedMetricUnit(metric.metric, metric.unit), t, locale)}</div>
      <div className="mt-2 text-xs text-gray-500">{financialPeriod(metric.period, locale)} · {financialVersionLabel(metric.definition_version, locale)}</div>
      <div className="mt-2 text-xs leading-5 text-gray-400">{financialFormula(metric.formula, locale)}</div>
    </div>
  );
  return (
    <div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {latest.map(renderCard)}
      </div>
      {historical.length > 0 ? (
        <details className="mt-4 rounded-lg border border-gray-800/80 bg-gray-900/30 px-3 py-1">
          <summary className="flex min-h-11 cursor-pointer items-center text-xs font-medium text-teal-300 hover:text-teal-200">
            {t('research.ficha.metricsHistorySummary', { count: historical.length })}
          </summary>
          <div className="mt-2 grid grid-cols-1 gap-3 pb-3 sm:grid-cols-2 xl:grid-cols-3">
            {historical.map(renderCard)}
          </div>
        </details>
      ) : null}
    </div>
  );
}

async function FinancialsDividendPanel({ currency, ticker, quotePromise, ttmPromise }: {
  currency: string | null | undefined;
  ticker: string;
  quotePromise: Promise<ExtendedQuote | null>;
  ttmPromise: Promise<Awaited<ReturnType<typeof getResearchTtm>>>;
}) {
  const keyStatsPromise = getKeyStats(ticker);
  const dividends = await getCompanyDividends(ticker);
  return <DividendSnapshotWithKeyStats currency={currency} dividends={dividends} keyStatsPromise={keyStatsPromise} quotePromise={quotePromise} ttmPromise={ttmPromise} />;
}

type QuickGlanceInputs = ComponentProps<typeof QuickGlancePanel>;

async function QuickGlanceWithKeyStats({
  headerQuotePromise,
  keyStatsPromise,
  ttmPromise,
  glancePromise,
  ...props
}: Omit<QuickGlanceInputs, 'keyStats' | 'livePrice' | 'liveCurrency' | 'priceObservation' | 'ttm' | keyof OverviewGlanceData> & {
  headerQuotePromise: Promise<ExtendedQuote | null>;
  keyStatsPromise: Promise<Awaited<ReturnType<typeof getKeyStats>>>;
  ttmPromise: Promise<Awaited<ReturnType<typeof getResearchTtm>>>;
  glancePromise: Promise<OverviewGlanceData>;
}) {
  const [keyStats, ttm, headerQuote, glance] = await Promise.all([keyStatsPromise, ttmPromise, headerQuotePromise, glancePromise]);
  const quote = headerPriceOf(headerQuote);
  const priceObservation = quote ? quoteObservationLabel(headerQuote, await getLocale()) : null;
  return <QuickGlancePanel {...props} {...glance} keyStats={keyStats} liveCurrency={quote?.currency} livePrice={quote?.price ?? null} priceObservation={priceObservation} ttm={ttm} />;
}

type OverviewGlanceData = Pick<QuickGlanceInputs, 'model' | 'shareCapital' | 'credibility' | 'analysts'>;

/**
 * Variante compacta de la tarjeta de decisión para móvil: la misma tesis
 * verificada contra el workspace que el panel «Última tesis» (nunca el
 * snapshot sin verificar). Se resuelve en diferido dentro de su <Suspense>:
 * el primer árbol no espera al workspace y, sin tesis verificada, no se
 * pinta nada en vez de anunciar una tesis fantasma.
 */
async function OverviewThesisMobileCard({
  read, currency, locale, model, ticker, fairValue, quote, quoteSymbol,
}: {
  read: Promise<OverviewThesisResolution>;
  currency?: string | null;
  locale: Locale;
  model: Parameters<typeof ThesisDecisionCard>[0]['model'];
  ticker: string;
  fairValue: Parameters<typeof LiveThesisDecisionCard>[0]['fairValue'];
  quote: Parameters<typeof LiveThesisDecisionCard>[0]['quote'];
  quoteSymbol: Parameters<typeof LiveThesisDecisionCard>[0]['quoteSymbol'];
}) {
  const resolved = await read;
  if (resolved.state !== 'ok') return null;
  // Una sola tarjeta en el DOM (responsive: compacta <xl, completa
  // >=xl). Antes habia dos copias montadas, xl:hidden en cabecera y
  // hidden xl:block en el panel, con cifras y enlaces duplicados.
  return (
    <div>
      {/* Fallback = esqueleto, nunca la tarjeta sin precio vivo: pintarla
          declaraba «N/D»/cifras fechadas un instante y luego saltaba a las
          vivas (destello N/D al cargar). */}
      <Suspense fallback={<ThesisDecisionCardSkeleton locale={locale} />}>
        <LiveThesisDecisionCard
          responsive
          currency={currency}
          fairValue={fairValue}
          locale={locale}
          model={model}
          quote={quote}
          quoteSymbol={quoteSymbol}
          thesis={resolved.thesis}
          ticker={ticker}
        />
      </Suspense>
    </div>
  );
}

async function ValuationView({ valuation, ticker }: { valuation: ResearchValuation | null; ticker: string }) {
  const t = await getT();
  const fmt = await getFormat();
  const locale = await getLocale();
  if (!valuation) {
    // Sin corrida del motor la canónica del Resumen sigue siendo la cifra
    // oficial: se reconcilia aquí en vez de dejar «sin valoración» frente
    // al valor justo/base/margen del Resumen.
    const canonical = await getCanonicalFairValue(ticker);
    const empty = (
      <EmptyState
        action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=valoracion#modelo`}>{t('research.ficha.valuationEmptyAction')}</EmptyLink>}
        title={t('research.ficha.valuationEmptyTitle')}
      />
    );
    return canonical ? (
      <div className="space-y-3">
        <ValuationCanonicalBanner canonical={canonical} locale={locale} />
        {empty}
      </div>
    ) : empty;
  }
  const blocked = blockedValuationView({ valuation, ticker, locale });
  // Una sola cifra oficial: si la corrida del motor está bloqueada o no es
  // publicable pero el valor justo canónico (la cifra del Resumen, por
  // precedencia tesis/motor) sí existe, Valoración lo muestra rotulado
  // junto al bloqueo. Antes Resumen daba 268 y Valoración «sin valor
  // justo/bloqueada/N/D» sin reconciliar: dos verdades en la misma ficha.
  const canonicalBanner = async () => {
    const canonical = await getCanonicalFairValue(ticker);
    if (!canonical) return null;
    // Misma cifra, base/esperado y margen que el Resumen, con la
    // reconciliación escrita; si la canónica está en cuarentena, es
    // orientativa/antigua o no existe, el banner lo dice en vez de
    // publicar una cifra rival o callar (dos verdades en la misma ficha).
    const priceCurrency = typeof valuation.trace?.price_currency === 'string' ? valuation.trace.price_currency : null;
    return <ValuationCanonicalBanner canonical={canonical} locale={locale} price={valuation.current_price} priceCurrency={priceCurrency} />;
  };
  if (blocked) {
    const banner = await canonicalBanner();
    return banner ? <div className="space-y-3">{banner}{blocked}</div> : blocked;
  }
  const engine = typeof valuation.trace?.engine === 'string' ? valuation.trace.engine : null;
  const method = typeof valuation.trace?.method === 'string' ? valuation.trace.method : null;
  const periods = Object.entries(valuation.trace?.periods ?? {})
    .filter(([, value]) => value)
    .map(([metric, period]) => `${termLabel(metric, locale)}: ${financialPeriod(String(period), locale)}`)
    .join(' · ');
  // Una valoración no publicable (regla única valuationIsPublishable:
  // flag del backend + estado ok/partial; un partial publicable no se
  // degrada aquí mientras cobertura y valor canónico lo publican) no puede
  // presentarse como precio objetivo: los números son una orientación del
  // motor y van degradados, con el motivo primero.
  // Motivos de TODAS las copias (nivel superior y traza): leer solo la
  // traza decía «no publicable» sin razones habiendo bloqueos registrados.
  const reasons = valuationBlockerReasons(valuation);
  const blockers = reasons.blockers;
  const missingInputs = reasons.missingInputs;
  const engineNotice = reasons.notes[0] ?? null;
  const notPublishable = !valuationIsPublishable(valuation.status, valuation.publishable);
  const scenarioNotes = scenarioNotesList(valuation.scenario_notes);
  const reverseText = reverseDcfText(valuation.reverse_dcf, locale);
  const impliedGrowth = impliedGrowthText(valuation.implied_growth, locale);
  const methodView = valuationMethodView(valuation);
  const verifiedUnits = readScenarioMoney(valuation.trace?.valuation_units);
  const comparableRange = verifiedUnits?.shareBasis === 'ordinary_share' && methodView?.range?.currency === verifiedUnits.currency
    ? methodView.range : null;
  const trackRecord = trackRecordText(valuation.track_record, locale);
  const sbcLine = sbcAdjustmentText(valuation.sbc_adjustment, locale);
  // Reconciliación DCF (#7852): el oficial es el ponderado por escenarios,
  // no la base. Solo en la rama publicable: con la valoración bloqueada no
  // se puede presentar una cifra como oficial.
  const reconciliation = dcfReconciliationView(valuation.trace?.reconciliation);
  // «sin asignar» no es un modelo: se nombra el motor que corrió (traza).
  const modelLabel = isUnassignedModel(valuation.model_type)
    ? (engine ? termLabel(engine, locale) : '')
    : termLabel(valuation.model_type, locale);
  const engineText = engine && termLabel(engine, locale) !== modelLabel
    ? t('research.ficha.engineSuffix', { engine: termLabel(engine, locale) }) : '';
  const resolvedMethod = method && method !== 'unassigned' ? methodLabel(method, locale) : '';
  const methodText = resolvedMethod && resolvedMethod !== modelLabel ? ` · ${resolvedMethod}` : '';
  const valuationHead = modelLabel
    ? t('research.ficha.persistedHead', {
        model: modelLabel,
        engine: engineText,
        method: methodText,
        status: label(valuation.status ?? 'unknown', t, locale),
      })
    : t('research.ficha.persistedHeadNoModel', {
        status: label(valuation.status ?? 'unknown', t, locale),
      });
  const evidence = (
    <ValuationEvidence trace={valuation.trace} locale={locale}>
      {scenarioNotes.length ? (
        <ul className="list-disc space-y-1 pl-5 text-sm leading-6 text-gray-400">
          {scenarioNotes.map((note) => <li key={note}>{scenarioNoteText(note, locale)}</li>)}
        </ul>
      ) : null}
      {reverseText ? <p className="text-sm leading-6 text-gray-400">{reverseText}</p> : null}
      {impliedGrowth ? <p className="text-sm leading-6 text-gray-400">{impliedGrowth}</p> : null}
      {trackRecord ? <p className="text-sm leading-6 text-gray-400">{trackRecord}</p> : null}
      {sbcLine ? <p className="text-sm leading-6 text-gray-400">{sbcLine}</p> : null}
      <p className="text-sm leading-6 text-gray-400">
        {valuationHead}{' '}
        {notPublishable ? t('research.ficha.persistedNoteGuidance') : t('research.ficha.persistedNote')}{' '}
        {t('research.ficha.inputPeriods', { periods: periods ? periods : fmt.na })}
      </p>
    </ValuationEvidence>
  );
  if (notPublishable) {
    const banner = await canonicalBanner();
    return (
      <div className="space-y-3 [overflow-wrap:anywhere]">
        {banner}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <ValuationPriceScenarioCards price={valuation.current_price} trace={valuation.trace} locale={locale} guidance priceOnly />
        </div>
        <div className="rounded-lg border border-gray-800 bg-surface-1 p-4 text-sm leading-6 text-gray-300">
          <p className="font-semibold text-gray-100">{t('research.ficha.engineGuidanceTitle')}</p>
          <p className="mt-1">
            {t('research.ficha.notPublishable', { status: label(valuation.status ?? 'unknown', t, locale) })}
          </p>
          {blockers.length ? <p className="mt-2">{t('research.ficha.blockers', { list: blockers.map((id) => blockerLabel(id, locale)).join('; ') })}</p> : null}
          {missingInputs.length ? <p className="mt-2">{t('research.ficha.missingInputs', { list: missingInputs.map((item) => termLabel(item, locale)).join(', ') })}</p> : null}
          {engineNotice ? <p className="mt-2 text-gray-400">{t('research.ficha.engineNote', { note: engineNoticeText(engineNotice, locale) })}</p> : null}
        </div>
        <div className="grid grid-cols-1 gap-3 opacity-60 sm:grid-cols-3 sm:gap-4">
          <ValuationPriceScenarioCards price={null} trace={valuation.trace} locale={locale} guidance />
        </div>
        {evidence}
      </div>
    );
  }
  // Motor publicable: si sus escenarios no se pueden leer (tarjetas N/D) o
  // su base/esperado no son los de la cifra canónica del Resumen (tesis >
  // motor), Valoración reconcilia con la misma fuente en vez de enseñar
  // otra «base» o N/D frente al valor justo/base/margen del Resumen. La
  // lectura canónica ya se pide en esta vista (TIR) y va cacheada.
  const canonical = await getCanonicalFairValue(ticker);
  const showCanonicalBanner = canonicalBannerNeeded({
    canonical,
    scenarioBase: verifiedUnits?.values.base ?? null,
    scenarioExpected: reconciliation?.official ?? null,
  });
  return (
    <div className="@container space-y-3 [overflow-wrap:anywhere]">
      {showCanonicalBanner && canonical ? (
        <ValuationCanonicalBanner
          canonical={canonical}
          locale={locale}
          price={valuation.current_price}
          priceCurrency={typeof valuation.trace?.price_currency === 'string' ? valuation.trace.price_currency : null}
        />
      ) : null}
      <div className="grid grid-cols-1 gap-3 @[17rem]:grid-cols-2 @[54rem]:grid-cols-4 sm:gap-4">
        <ValuationPriceScenarioCards price={valuation.current_price} trace={valuation.trace} locale={locale} />
      </div>
      {reconciliation ? (
        <div className="rounded-lg border border-teal-900/60 bg-teal-950/20 p-3" data-testid="dcf-reconciliation">
          <p className="text-xs font-semibold uppercase tracking-wider text-teal-200">{t('research.ficha.dcfReconciliationTitle')}</p>
          <p className="mt-2 text-2xl font-bold tabular-nums text-gray-100 @max-[17rem]:text-xl">{fmt.formatMoney(reconciliation.official, reconciliation.currency)}</p>
          <p className="mt-1 text-sm text-gray-400">{t(reconciliation.shareBasis === 'adr' ? 'research.ficha.dcfReconciliationPerAdr' : 'research.ficha.dcfReconciliationPerShare')}</p>
          {reconciliation.range ? (
            <p className="mt-1 text-sm text-gray-400">{t('research.ficha.dcfReconciliationRange', { low: fmt.formatMoney(reconciliation.range[0], reconciliation.currency), high: fmt.formatMoney(reconciliation.range[1], reconciliation.currency) })}</p>
          ) : <p className="mt-1 text-sm text-gray-400">{t('research.ficha.dcfReconciliationRangeUnavailable')}</p>}
          <DcfReconciliationExplanation view={reconciliation} locale={locale} />
        </div>
      ) : null}
      {methodView ? (
        <div className="space-y-1 rounded-lg border border-gray-800 bg-surface-1 p-3 text-sm leading-6 text-gray-300">
          {methodView.label ? <p className="font-semibold">{t('research.ficha.methodLabel', { label: valuationMethodLabelText(methodView.label, locale) })}</p> : null}
          {methodView.notes.map((note) => <p key={note}>{note}</p>)}
          {methodView.warning ? <p className="font-medium text-gray-100">{t('research.ficha.methodWarning', { text: methodView.warning })}</p> : null}
          {comparableRange?.currency ? (
            <p>
              {t('research.ficha.methodRange', { low: fmt.formatMoney(comparableRange.low, comparableRange.currency), high: fmt.formatMoney(comparableRange.high, comparableRange.currency) })}{' '}
              {comparableRange.components.map((item) => `${valuationMethodLabelText(item.label, locale)}: ${fmt.formatMoney(item.value, comparableRange.currency ?? undefined)}`).join(' · ')}
            </p>
          ) : null}
          {methodView.priceImplies ? <p className="text-gray-400">{t('research.ficha.methodPriceImplies', { text: methodView.priceImplies })}</p> : null}
        </div>
      ) : null}
      {evidence}
    </div>
  );
}

async function MarketOpportunityView({ model, ticker }: { model: ResearchLongTermModel | null; ticker: string }) {
  const t = await getT();
  const locale = await getLocale();
  if (!model || model.status === 'not_generated') {
    return (
      <EmptyState
        action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=valoracion#modelo`}>{t('research.ficha.marketEmptyAction')}</EmptyLink>}
        title={t('research.ficha.marketEmptyTitle')}
      />
    );
  }
  const opportunity = model.market_opportunity;
  if (!hasMarketDetail(opportunity)) {
    return (
      <EmptyState
        action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=valoracion#modelo`}>{t('research.fichaSecModelo')}</EmptyLink>}
        title={t('research.sectionLoadError', { title: t('research.fichaSecOportunidad') })}
      />
    );
  }
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <Stat hint={t('research.ficha.tamHint')} label={t('research.ficha.tam')} value={metricValue(opportunity.top_down.tam.value, opportunity.top_down.tam.unit, t, locale)} />
        <Stat hint={t('research.ficha.samHint')} label={t('research.ficha.sam')} value={metricValue(opportunity.top_down.sam.value, opportunity.top_down.sam.unit, t, locale)} />
        <Stat hint={t('research.ficha.somHint')} label={t('research.ficha.som')} value={metricValue(opportunity.top_down.som.value, opportunity.top_down.som.unit, t, locale)} />
      </div>
      <Panel title={t('research.ficha.verdictTitle')}>
        <div className="flex flex-wrap gap-2">
          <Badge>{label(opportunity.verdict.label, t, locale)}</Badge>
          <Badge variant="outline">{t('research.ficha.confidence', { value: label(opportunity.verdict.confidence, t, locale) })}</Badge>
          <Badge variant="outline">{t('research.ficha.bindingConstraint', { value: opportunity.constraints.binding_constraint ? termLabel(opportunity.constraints.binding_constraint, locale) : t('research.ficha.unknownFem') })}</Badge>
        </div>
        <p className="mt-3 text-sm text-gray-300">{opportunity.verdict.conclusion}</p>
      </Panel>
      <Panel collapsible title={t('research.ficha.bottomUpTitle')}>
        <div className="space-y-3">
          {opportunity.bottom_up.formulas.map((formula) => (
            <div className="rounded-lg border border-gray-800 p-3" key={formula.label}>
              <div className="flex justify-between gap-4 text-sm">
                <span className="text-gray-200">{termLabel(formula.label, locale)}</span>
                <span className="text-teal-300">{formula.value === null ? label(formula.status, t, locale) : metricValue(formula.value, formula.unit ?? '', t, locale)}</span>
              </div>
              {formula.missing_inputs?.length ? <p className="mt-2 text-sm text-gray-400">{t('research.ficha.missingInputsShort', { list: formula.missing_inputs.map((item) => termLabel(item, locale)).join(', ') })}</p> : null}
            </div>
          ))}
        </div>
      </Panel>
    </div>
  );
}

// Auditoría 5 (11-dic-2026): la detección del proveedor de fundamentales
// (ESEF vs FMP vs SEC) solo existía para los botones de administración de la
// ficha, ya retirados; el refresco es trabajo del sistema.

/**
 * Lo que devuelve cada workspace. Derivado de las acciones con `typeof`: si el
 * contrato del backend cambia, el tipo de aquí cambia con él y el `tsc` lo
 * detecta en vez de dejarlo pasar por un `any`.
 */
type ViewWorkspaces = {
  overview: null;
  thesis: Awaited<ReturnType<typeof getThesisWithScenarios>>;
  changes: Awaited<ReturnType<typeof getResearchChangesWorkspace>>;
  financialFacts: Awaited<ReturnType<typeof getResearchFinancialFacts>>;
  financialMetrics: Awaited<ReturnType<typeof getResearchCalculatedMetrics>>;
  financialTtm: Awaited<ReturnType<typeof getResearchTtm>>;
  model: Awaited<ReturnType<typeof getResearchLongTermModel>>;
  moat: Awaited<ReturnType<typeof getResearchMoatWorkspace>>;
  peers: Awaited<ReturnType<typeof getResearchPeersWorkspace>>;
  valuation: Awaited<ReturnType<typeof getResearchValuationWorkspace>>;
  documents: Awaited<ReturnType<typeof getResearchDocumentsWorkspace>>;
  sources: Awaited<ReturnType<typeof getResearchSourceAuditsWorkspace>>;
  holders: Awaited<ReturnType<typeof getCompanyHolders>>;
  terminal: Awaited<ReturnType<typeof getFinancialTerminal>> | null;
  capital: Awaited<ReturnType<typeof getShareCapital>> | null;
  supuestos: Awaited<ReturnType<typeof getDriverAssumptions>>;
  directiva: Awaited<ReturnType<typeof getManagementCredibility>> | null;
  lecciones: Awaited<ReturnType<typeof getDecisionLessons>>;
  insiders: Awaited<ReturnType<typeof getInsiderSummary>> | null;
  politicos: Awaited<ReturnType<typeof getPoliticianTickerTrades>> | null;
};

/**
 * Estado vacío HONESTO de cada workspace: lo que se pinta cuando la lectura
 * degrada. Es N/D con el motivo, nunca un valor inventado, y coincide con los
 * `fallback` que las acciones ya pasaban a `getJson`.
 *
 * La clave es `keyof ViewWorkspaces`, no `View`: cuatro de los 17 módulos
 * (`terminal`, `supuestos`, `lecciones`, `directiva`) son subrutas propias y
 * nunca llegan como `?view=`, así que no tienen workspace que lanzar.
 */
const EMPTY_VIEW_DATA: { [K in keyof ViewWorkspaces]: ViewWorkspaces[K] } = {
  overview: null,
  thesis: {
    thesis: null,
    history: [],
    claims: [],
    sections: [],
    historyDetail: { count: 0, history: [] },
    changePreview: null,
    partial: true,
    errors: [],
    scenarios: null,
  },
  changes: { changes: [], reviews: [], alerts: [], decisions: [], expectations: [], trades: [] },
  financialFacts: [],
  financialMetrics: [],
  financialTtm: null,
  model: null,
  moat: null,
  peers: { comparison: null, analysis: null },
  valuation: null,
  documents: { documents: [], documentsTotal: null, page: 1, pageInfo: null },
  sources: [],
  holders: null,
  terminal: null,
  capital: null,
  supuestos: [],
  directiva: null,
  lecciones: { lessons: [], taxonomy: [] },
  insiders: null,
  politicos: null,
};

/**
 * Lecturas de la pestaña activa: una por cada módulo que la compone (la
 * entrada y sus secciones), lanzadas juntas al inicio del render. Cada
 * sección recoge la suya con `viewData`: la de entrada conserva el
 * comportamiento de siempre (fallo -> error boundary / BackendOffline) y el
 * resto degradan a aviso inline con reintento, nunca a vacío fingido.
 *
 * El terminal, dilución, supuestos, directiva y lecciones eran subrutas
 * propias y no tenían workspace: ahora son secciones de su pestaña.
 */
function launchTabData(
  activeView: View,
  ticker: string,
  terminalQuery: { metrics?: string; years: number; periodicity: string },
  documentQuery: { page: number; q: string },
): { key: keyof ViewWorkspaces; promise: Promise<unknown>; retry: () => Promise<unknown> }[] {
  // Cada lectura se envuelve en su telemetría en el sitio donde se lanza
  // (guard D2a): un helper que la añadiera dentro volvería invisible el
  // rastro de cada llamada.
  //
  // Ronda A11 (datos-coherencia): `asView` solo devuelve 'overview' |
  // 'valuation' | 'documents' (research-views.ts: las claves de módulo
  // —'thesis', 'financials', 'changes'— se resuelven a la pestaña que las
  // contiene). Los `case` por módulo eran inalcanzables y cada pestaña
  // renderizaba secciones cuyo workspace no estaba lanzado: `viewData`
  // devolvía entonces EMPTY_VIEW_DATA y la ficha afirmaba «Aún no existe
  // ninguna tesis», «Sin trimestres ni ejercicios guardados para calcular
  // el TTM», «Sin conjunto de comparables» o «Sin evaluación de foso
  // persistida» con el dato sin pedir siquiera (NVDA/AAPL/ASTS, vivo
  // 2026-12-11). Cada pestaña lanza los workspaces que sus secciones
  // consumen; lo no lanzado sigue sin pintarse, pero ya nunca se finge
  // vacío.
  const tasks: { key: keyof ViewWorkspaces; promise: Promise<unknown>; retry: () => Promise<unknown> }[] = [];
  switch (activeView) {
    case 'overview':
      // Resumen: tesis-actual (tesis), oportunidad (modelo),
      // comparables (peers) y foso (moat). El resto del Resumen (panel
      // de vistazo, noticias) usa sus propias promesas.
      tasks.push({ key: 'thesis', promise: withResearchTelemetry('thesis-workspace', () => getThesisWithScenarios(ticker)), retry: () => withResearchTelemetry('thesis-workspace-retry', () => getThesisWithScenarios(ticker)) });
      tasks.push({ key: 'model', promise: withResearchTelemetry('long-term-model', () => getResearchLongTermModel(ticker)), retry: () => withResearchTelemetry('long-term-model-retry', () => getResearchLongTermModel(ticker)) });
      tasks.push({ key: 'moat', promise: withResearchTelemetry('moat-workspace', () => getResearchMoatWorkspace(ticker)), retry: () => withResearchTelemetry('moat-workspace-retry', () => getResearchMoatWorkspace(ticker)) });
      tasks.push({ key: 'peers', promise: withResearchTelemetry('peers-workspace', () => getResearchPeersWorkspace(ticker)), retry: () => withResearchTelemetry('peers-workspace-retry', () => getResearchPeersWorkspace(ticker)) });
      break;
    case 'valuation':
      tasks.push({ key: 'valuation', promise: withResearchTelemetry('valuation-workspace', () => getResearchValuationWorkspace(ticker)), retry: () => withResearchTelemetry('valuation-workspace-retry', () => getResearchValuationWorkspace(ticker)) });
      tasks.push({ key: 'model', promise: withResearchTelemetry('long-term-model', () => getResearchLongTermModel(ticker)), retry: () => withResearchTelemetry('long-term-model-retry', () => getResearchLongTermModel(ticker)) });
      tasks.push({ key: 'supuestos', promise: withResearchTelemetry('driver-assumptions', () => getDriverAssumptions(ticker)), retry: () => withResearchTelemetry('driver-assumptions-retry', () => getDriverAssumptions(ticker)) });
      // TTM, hechos y métricas se leen juntos pero cada panel pinta su
      // respuesta cuando está lista. Dividendos reutiliza el mismo TTM.
      tasks.push({ key: 'financialTtm', promise: withResearchTelemetry('financials-ttm', () => getResearchTtm(ticker)), retry: () => withResearchTelemetry('financials-ttm-retry', () => getResearchTtm(ticker)) });
      tasks.push({ key: 'financialFacts', promise: withResearchTelemetry('financials-facts', () => getResearchFinancialFacts(ticker)), retry: () => withResearchTelemetry('financials-facts-retry', () => getResearchFinancialFacts(ticker)) });
      tasks.push({ key: 'financialMetrics', promise: withResearchTelemetry('financials-calculated', () => getResearchCalculatedMetrics(ticker)), retry: () => withResearchTelemetry('financials-calculated-retry', () => getResearchCalculatedMetrics(ticker)) });
      tasks.push({ key: 'terminal', promise: withResearchTelemetry('financial-terminal', () => getFinancialTerminal(ticker, terminalQuery)), retry: () => withResearchTelemetry('financial-terminal-retry', () => getFinancialTerminal(ticker, terminalQuery)) });
      tasks.push({ key: 'capital', promise: withResearchTelemetry('share-capital', () => getShareCapital(ticker)), retry: () => withResearchTelemetry('share-capital-retry', () => getShareCapital(ticker)) });
      break;
    case 'documents':
      tasks.push({ key: 'documents', promise: withResearchTelemetry('documents-workspace', () => getResearchDocumentsWorkspace(ticker, false, documentQuery)), retry: () => withResearchTelemetry('documents-workspace-retry', () => getResearchDocumentsWorkspace(ticker, false, documentQuery)) });
      tasks.push({ key: 'sources', promise: withResearchTelemetry('source-audits', () => getResearchSourceAuditsWorkspace(ticker)), retry: () => withResearchTelemetry('source-audits-retry', () => getResearchSourceAuditsWorkspace(ticker)) });
      // Seguimiento ahora vive dentro de Datos y fuentes. Sus formularios
      // distinguen una lista realmente vacía de una lectura no realizada.
      tasks.push({ key: 'changes', promise: withResearchTelemetry('changes-workspace', () => getResearchChangesWorkspace(ticker)), retry: () => withResearchTelemetry('changes-workspace-retry', () => getResearchChangesWorkspace(ticker)) });
      tasks.push({ key: 'directiva', promise: withResearchTelemetry('management-credibility', () => getManagementCredibility(ticker)), retry: () => withResearchTelemetry('management-credibility-retry', () => getManagementCredibility(ticker)) });
      // Superinversores, insiders, políticos y lecciones son secciones de
      // esta pestaña: sin lanzarlas, sus viewData devolvían vacío.
      tasks.push({ key: 'holders', promise: withResearchTelemetry('company-holders', () => getCompanyHolders(ticker)), retry: () => withResearchTelemetry('company-holders-retry', () => getCompanyHolders(ticker)) });
      tasks.push({ key: 'insiders', promise: withResearchTelemetry('insider-summary', () => getInsiderSummary(ticker)), retry: () => withResearchTelemetry('insider-summary-retry', () => getInsiderSummary(ticker)) });
      tasks.push({ key: 'politicos', promise: withResearchTelemetry('politician-ticker-trades', () => getPoliticianTickerTrades(ticker)), retry: () => withResearchTelemetry('politician-ticker-trades-retry', () => getPoliticianTickerTrades(ticker)) });
      tasks.push({ key: 'lecciones', promise: withResearchTelemetry('decision-lessons', () => getDecisionLessons(ticker)), retry: () => withResearchTelemetry('decision-lessons-retry', () => getDecisionLessons(ticker)) });
      break;
    default:
      break;
  }
  return tasks;
}

export default async function ResearchCompanyPage(props: PageProps) {
  // Solo observabilidad (lib/home/ssr-timing.ts): tiempo de la pagina hasta que
  // devuelve su arbol, por fase. Lo que hace streaming dentro de <Suspense> no cuenta.
  const ssr = createSsrTimer();
  try {
    return await renderWithRateLimit(() => ResearchCompanyContent(props, ssr));
  } finally {
    try {
      const { ticker } = await props.params;
      const line = ssr.line(`/research/${ticker}`, (await headers()).get(MW_START_HEADER), { scope: 'page' });
      if (line) console.info(line);
    } catch {
      // La observabilidad nunca rompe la ficha.
    }
  }
}

// Las fases miden la ESPERA restante de promesas lanzadas antes (vuelan en paralelo):
// una fase corta no significa que su lectura fuera barata, solo que ya estaba lista.
async function ResearchCompanyContent({ params, searchParams }: PageProps, ssr: SsrTimer) {
  const [{ ticker: rawTicker }, query] = await Promise.all([params, searchParams]);
  assertTickerShape(rawTicker);
  const t = await getT();
  const locale = await getLocale();
  const ticker = rawTicker.trim().toUpperCase();
  if (rawTicker !== ticker) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (typeof value === 'string') search.set(key, value);
    }
    redirect(`/research/${encodeURIComponent(ticker)}${search.size ? `?${search.toString()}` : ''}`);
  }
  // Las URLs antiguas de módulo o de grupo histórico (?view=moat,
  // ?view=thesis) las redirige el middleware con un 307 real, antes de
  // renderizar (ver legacyResearchRedirect). Hacerlo aquí era tarde: la
  // carcasa de loading.tsx ya iba enviada y React lo degradaba a redirección
  // de cliente, con la ficha colgada en «Cargando…» sin JS.
  const activeView = asView(query.view);
  //
  // D2a: la ficha era una cadena de `await` secuenciales. Estas lecturas NO
  // tienen dependencia de datos entre si: el snapshot no necesita el watchlist,
  // el workspace se pide por `ticker` (ya conocido) y el market no depende del
  // research. Se lanzan juntas y el coste pasa de SUMA a MAXIMO.
  //
  // Snapshot (backend) y market (Finnhub: profile+quote+candles) son
  // independientes: se lanzan juntos y el coste pasa de suma a máximo.
  // market solo se consume en 'overview'; en el resto de vistas la promesa
  // ni se crea.
  const snapshotPromise = withResearchTelemetry('company-snapshot', () => readSnapshot(ticker));
  // La cabecera muestra precio + variación + sparkline en TODAS las vistas,
  // así que market se lanza siempre; solo 'overview' lo consume en estricto
  // (BackendOffline), el resto degrada a cabecera sin cotización.
  const marketPromise = withResearchTelemetry('market-snapshot', () => getCompanyMarketSnapshot(ticker));
  // MOAT V2: solo lectura del score persistido; su fallo degrada a omitir el panel.
  const moatPromise = activeView === 'overview' ? withResearchTelemetry('moat-score', () => getMoatQualityScore(ticker)) : undefined;
  // Noticias de la ficha (sección #noticias de Fuentes): mismo lote con
  // presupuesto que el resto (guard D2a). Su fallo degrada a aviso en la
  // vista, nunca rompe la página.
  const fichaNewsPageNumber = parseNewsPageParam(query.pagina);
  const fichaNewsPromise = activeView === 'documents'
    ? settleResearchBatch(
        [{ key: 'ficha-news', promise: getResearchNews(null, (fichaNewsPageNumber - 1) * NEWS_PAGE_SIZE, NEWS_PAGE_SIZE + 1, ticker, [], true) }],
        RESEARCH_RENDER_BUDGET_MS,
      )
    : Promise.resolve<ResearchSettled<Awaited<ReturnType<typeof getResearchNews>>>[]>([]);
  // La consulta arranca pronto, pero solo el botón espera su resultado.
  const membership = withResearchTelemetry('watchlist', () => getCompanyFollowState(ticker)).catch(() => null);
  // Las lecturas de la pestaña activa también salen aquí, antes de esperar
  // el snapshot: las secciones de abajo solo las recogen. Es la fase que más
  // tiempo añadía (la tesis son 7 llamadas) y no dependía de nada anterior.
  const terminalQuery = {
    metrics: query.metrics,
    years: Math.max(1, Math.min(20, Number(query.years) || 10)),
    periodicity: ['all', 'annual', 'quarterly'].includes(query.periodicity ?? '') ? query.periodicity! : 'annual',
  };
  const docTitle = typeof query.docTitle === 'string' ? query.docTitle.trim().slice(0, 120) : '';
  const viewTasks = launchTabData(activeView, ticker, terminalQuery, { page: Number(query.docPage), q: docTitle });
  // This card does not hold the entry or any other financial section open.
  const debtLeasesRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'debt-leases', promise: withResearchTelemetry('debt-leases', () => getResearchDebtLeases(ticker)), retry: () => withResearchTelemetry('debt-leases-retry', () => getResearchDebtLeases(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  // Fuentes concilia la deuda neta canonica: misma lectura con presupuesto
  // que el resto (antes buildSourcesSection la esperaba sin techo y una
  // respuesta lenta del backend colgaba la vista entera).
  const sourcesDebtLeasesRead = activeView === 'documents'
    ? settleResearchBatch([
        { key: 'sources-debt-leases', promise: withResearchTelemetry('sources-debt-leases', () => getResearchDebtLeases(ticker)), retry: () => withResearchTelemetry('sources-debt-leases-retry', () => getResearchDebtLeases(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const dataDepthRead = activeView === 'documents'
    ? settleResearchBatch([
        { key: 'data-depth', promise: withResearchTelemetry('data-depth', () => getResearchDataDepth(ticker)), retry: () => withResearchTelemetry('data-depth-retry', () => getResearchDataDepth(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const claimFreshnessRead = activeView === 'documents'
    ? settleResearchBatch([
        { key: 'claim-freshness', promise: withResearchTelemetry('claim-freshness', () => getResearchClaimFreshness(ticker)), retry: () => withResearchTelemetry('claim-freshness-retry', () => getResearchClaimFreshness(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const valuationHistoryRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'valuation-history', promise: withResearchTelemetry('valuation-history', () => getResearchValuationHistory(ticker)), retry: () => withResearchTelemetry('valuation-history-retry', () => getResearchValuationHistory(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const shareholderIrrRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'shareholder-irr', promise: withResearchTelemetry('shareholder-irr', () => getResearchShareholderIrr(ticker)), retry: () => withResearchTelemetry('shareholder-irr-retry', () => getResearchShareholderIrr(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const thesis5yRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'thesis-5y', promise: withResearchTelemetry('thesis-5y', () => getResearchThesis5y(ticker)), retry: () => withResearchTelemetry('thesis-5y-retry', () => getResearchThesis5y(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const nonRecurringRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'non-recurring', promise: withResearchTelemetry('non-recurring', () => getResearchNonRecurring(ticker)), retry: () => withResearchTelemetry('non-recurring-retry', () => getResearchNonRecurring(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const marginTrendRead = activeView === 'valuation' || activeView === 'financials'
    ? settleResearchBatch([
        { key: 'margin-trend', promise: withResearchTelemetry('margin-trend', () => getResearchMarginTrend(ticker)), retry: () => withResearchTelemetry('margin-trend-retry', () => getResearchMarginTrend(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  const redFlagsRead = activeView === 'overview'
    ? settleResearchBatch([
        { key: 'red-flags', promise: withResearchTelemetry('red-flags', () => getResearchRedFlags(ticker)), retry: () => withResearchTelemetry('red-flags-retry', () => getResearchRedFlags(ticker)) },
      ], RESEARCH_RENDER_BUDGET_MS)
    : undefined;
  // Solo la lectura de ENTRADA de la pestaña bloquea el primer arbol; el resto
  // la recoge cada seccion diferida dentro de su <Suspense> (ver viewData).
  const { entry: viewPromise, rest: viewRestPromise, byKey: viewByKey } = splitViewReads(
    activeView,
    viewTasks,
    RESEARCH_RENDER_BUDGET_MS,
  );
  // Panel de vistazo rápido del Resumen (opción 1, 29-oct-2026): modelo
  // reutiliza la lectura ya lanzada en viewByKey ('model'), sin duplicar la
  // llamada; recompras, directiva y las lecturas solo-ticker vuelan antes de
  // esperar el snapshot. Su fallo solo omite la fila, nunca rompe la ficha.
  const overviewModelEntry = activeView === 'overview' ? viewByKey.get('model') : undefined;
  const glanceModelPromise = activeView === 'overview'
    ? (overviewModelEntry
        ? overviewModelEntry.then((settled) => (settled.ok ? (settled.value as ResearchLongTermModel | null) : null))
        : withResearchTelemetry('glance-model', () => getResearchLongTermModel(ticker)).catch(() => null))
    : undefined;
  const glanceCapitalPromise = activeView === 'overview' ? getShareCapital(ticker).catch(() => null) : undefined;
  const glanceCredibilityPromise = activeView === 'overview' ? getManagementCredibility(ticker).catch(() => null) : undefined;
  const overviewOwnershipPromise = activeView === 'overview' ? getOwnershipSignals(ticker).catch(() => null) : undefined;
  const overviewTtmPromise = activeView === 'overview' ? getResearchTtm(ticker).catch(() => null) : undefined;
  const overviewKeyStatsPromise = activeView === 'overview' ? getKeyStats(ticker).catch(() => null) : undefined;
  // Historial de dividendos: solo se pide en las pestañas que lo pintan.
  const overviewDividendsPromise = activeView === 'overview' ? getCompanyDividends(ticker) : undefined;
  // En master-miss estas promesas no se consumen: el manejador se adjunta
  // EN CREACIÓN, porque un .catch posterior deja ventana de unhandledRejection
  // si rechazan durante los awaits intermedios. La propagación al consumidor
  // no cambia (el catch devuelve una promesa nueva que se descarta).
  drainRejection(marketPromise);
  drainRejection(moatPromise);
  drainRejection(fichaNewsPromise);
  drainRejection(viewPromise);
  drainRejection(viewRestPromise);
  drainRejection(overviewDividendsPromise);
  let snapshot: Awaited<typeof snapshotPromise>;
  try {
    snapshot = await ssr.measure('snapshot', () => snapshotPromise);
  } catch (error) {
    if (error instanceof AppError && error.statusCode === 403) {
      return (
        <main id="content" tabIndex={-1} className="min-h-screen bg-surface-0 text-gray-100">
          <EmptyState
            icon={ShieldAlert}
            title={t('research.identity.forbiddenTitle')}
            titleAs="h1"
            description={t('research.identity.forbiddenDesc', { ticker })}
            action={<EmptyLink href="/research">{t('research.identity.forbiddenBack')}</EmptyLink>}
          />
        </main>
      );
    }
    if (isBackendUnavailableError(error)) {
      // El reintento conserva la pestaña pedida (?view=valoracion): antes
      // volvía a la ficha desnuda (Resumen) y el usuario perdía la
      // valoración que estaba intentando cargar (vivo 2026-12-11, NVDA
      // 17:50). `viewRetryHref` ya lo hacía en la lectura de la vista (abajo).
      return <BackendOffline feature={t('research.identity.feature', { ticker })} retryHref={viewRetryHref(ticker, activeView, query)} />;
    }
    throw error;
  }
  // Ticker con sufijo de mercado (SAN.MC) que el backend resuelve a su base
  // (SAN): misma empresa, ficha canonica unica en vez de una ficha N/D.
  const canonical = canonicalRedirectTicker(ticker, snapshot?.company.ticker);
  if (canonical) {
    redirect(canonicalResearchCompanyHref(canonical, query));
  }
  if (!snapshot) {
    // F286: snapshot null tiene procedencia EXACTA: el frontend solo devuelve
    // null ante el 404 de /api/companies/{ticker}/snapshot, y ese 404 en
    // backend es «compañía ausente del master» (resolve_company). Una empresa
    // del master SIN research recibe snapshot construido y ve la guía de
    // capas faltantes con su CTA en el render normal: esta rama es solo
    // «ticker fuera del master». Política de veracidad: ninguna respuesta
    // del proveedor prueba la inexistencia del emisor buscado (un perfil {}
    // solo dice que Finnhub no conoce el símbolo) -> NUNCA 404 aquí; y un
    // perfil del ticker desnudo solo prueba que el símbolo existe en alguna
    // bolsa, no que sea ese emisor (ALM -> Almonty US, no Almirall/BME) ->
    // NUNCA CTA «Generar tesis» aquí. Tres estados honestos sin CTA.
    // Doble coincidencia SEC + proveedor (BWMX): comprobación de SOLO
    // LECTURA durante el render. Con identidad verificada se ofrece el CTA
    // explícito «Abrir ficha» (POST): crear la ficha durante un GET de
    // página crearía fichas sin acción del usuario. null = comprobación no
    // disponible: se sigue con los tres estados honestos de siempre.
    const verification = await checkCompanyIdentity(ticker);
    if (verification?.verified && !verification.already_in_master && verification.sec && verification.provider) {
      return (
        <main id="content" tabIndex={-1} className="min-h-screen bg-surface-0 text-gray-100">
          <div className="mx-auto max-w-[1600px] space-y-6">
            <HistoryBackLink className="inline-flex min-h-[44px] items-center text-sm text-gray-500 hover:text-gray-200 sm:min-h-0" href="/research" sameDestinationOnly={false} historyChildren={<><ArrowLeft className="mr-2 h-4 w-4" />{t('research.fichaBackHistory')}</>}><ArrowLeft className="mr-2 h-4 w-4" />Research</HistoryBackLink>
            <EmptyState
              description={t('research.identity.verifiedDesc', { ticker, name: verification.sec.name, exchange: exchangeDisplayName(verification.provider.exchange) ?? verification.provider.exchange, currency: verification.provider.currency ? `, ${verification.provider.currency}` : t('research.identity.currencyNa') })}
              icon={ShieldAlert}
              title={t('research.identity.verifiedTitle')}
              titleAs="h1"
              action={
                <form aria-label={t('research.identity.verifiedFormAria')} action={openVerifiedFicha.bind(null, ticker)}>
                  <button
                    className="inline-flex min-h-11 items-center rounded-md border border-teal-700 bg-teal-950/60 px-4 py-2 text-sm font-medium text-teal-100 transition hover:border-teal-500"
                    type="submit"
                  >
                    Abrir ficha
                  </button>
                </form>
              }
            />
          </div>
        </main>
      );
    }
    if (verification?.verified && verification.already_in_master) {
      // Carrera: la ficha se creó entre el snapshot y esta comprobación.
      redirect(canonicalResearchCompanyHref(ticker, query));
    }
    const identity = resolveUnknownListingIdentity(await getProfile(ticker), ticker);
    const doubleCheckNote = verification
      ? t('research.identity.doubleCheckFailed')
      : '';
    const state =
      identity.kind === 'unverified'
        ? {
            title: t('research.identity.unverifiedTitle'),
            description: t('research.identity.unverifiedDesc', { ticker, providerName: identity.providerName, note: doubleCheckNote }),
          }
        : identity.kind === 'not-in-sources'
          ? {
              title: t('research.identity.notInSourcesTitle'),
              description: t('research.identity.notInSourcesDesc', { ticker }),
            }
          : {
              title: t('research.identity.uncheckedTitle'),
              description: t('research.identity.uncheckedDesc', { ticker }),
            };
    return (
      <main id="content" tabIndex={-1} className="min-h-screen bg-surface-0 text-gray-100">
        <div className="mx-auto max-w-[1600px] space-y-6">
          <HistoryBackLink className="inline-flex min-h-[44px] items-center text-sm text-gray-500 hover:text-gray-200 sm:min-h-0" href="/research" sameDestinationOnly={false} historyChildren={<><ArrowLeft className="mr-2 h-4 w-4" />{t('research.fichaBackHistory')}</>}><ArrowLeft className="mr-2 h-4 w-4" />Research</HistoryBackLink>
          <EmptyState
            description={state.description}
            icon={ShieldAlert}
            title={state.title}
            titleAs="h1"
            action={
              // Siguiente paso sin CTA «Generar tesis»: buscar otra empresa o
              // volver a comprobar (recarga completa: el proveedor pudo fallar).
              <div className="flex flex-wrap items-center justify-center gap-3">
                <EmptyLink className="min-h-11 px-4 text-sm" href="/search">
                  {t('research.identity.searchOther')}
                </EmptyLink>
                <a
                  className="inline-flex min-h-11 items-center rounded-md border border-gray-700 px-4 py-2 text-sm font-medium text-gray-300 transition hover:border-gray-500 hover:text-gray-100"
                  href={viewRetryHref(ticker, activeView, query)}
                >
                  Reintentar
                </a>
              </div>
            }
          />
        </div>
      </main>
    );
  }

  const company = snapshot.company;
  // Reads that depend on snapshot fields (in_portfolio, exchange/currency) start
  // as soon as listing identity is known. Ticker-only reads were hoisted above.
  const overviewHoldingPromise = activeView === 'overview' && snapshot.in_portfolio
    ? getCompanyHolding(ticker).catch(() => ({ status: 'error' as const, message: t('research.fichaHoldingLoadError') })) : undefined;
  const analystSymbol = quoteSymbolFor({ exchange: company.exchange ?? undefined, currency: company.currency ?? undefined }, ticker) ?? ticker;
  const overviewAnalystsPromise = activeView === 'overview'
    ? getAnalystConsensus(analystSymbol).catch(() => null) : undefined;
  const valuationAnalystsPromise = activeView === 'valuation'
    ? getAnalystConsensus(analystSymbol).catch(() => null) : undefined;

  // Los fallos del seguimiento no bloquean la lectura de la empresa.
  const viewSettled = await ssr.measure('view', () => viewPromise);
  // La lectura de la vista activa (una por render) que falla por caída
  // reconocida del motor (red/timeout o 5xx) degrada a BackendOffline, igual que
  // snapshot y market arriba. Cualquier otro error (4xx, auth, programación) sigue
  // relanzándose desde `viewData` al error boundary sin rebajarlo a "offline".
  const entrySettled = entrySettledFor(activeView, viewSettled);
  const unavailableView = findUnavailableViewFailure(entrySettled, isBackendUnavailableError);
  if (unavailableView) {
    console.warn(`[research] ${ticker} · ${activeView} motor no disponible: ${unavailableView.key}=${unavailableView.reason}`);
    return <BackendOffline feature={t('research.identity.feature', { ticker })} retryHref={viewRetryHref(ticker, activeView, query)} />;
  }
  /**
   * Dato del workspace de esta vista. Si la lectura degradó sale el estado
   * vacío HONESTO de `EMPTY_VIEW_DATA` (N/D con el motivo en el aviso), no un
   * error y no un valor inventado.
   */
  const viewData = async <K extends keyof ViewWorkspaces>(key: K): Promise<ViewWorkspaces[K]> => {
    // Un fallo o un timeout de la lectura de la vista activa NO se pinta como
    // "empresa sin datos": es indistinguible de un vacío real y esconde un
    // backend caído. Se relanza el error original (como antes del paralelismo)
    // para que lo recoja el error boundary de la ruta con su "Reintentar".
    // El estado vacío queda para lo que el backend devuelve como vacío (404).
    // La de entrada ya esta resuelta; las demas se esperan aqui, dentro de la
    // seccion diferida que las pide (nunca en el camino del primer arbol).
    // Solo ESTA lectura: esperar el lote entero dejaba módulos ya listos
    // (insiders) en esqueleto hasta que el más lento de la pestaña
    // agotaba presupuesto+gracia. Sin lectura lanzada, estado vacío
    // honesto, como antes con `pick`.
    const own = viewByKey.get(key);
    if (!own) return EMPTY_VIEW_DATA[key];
    const settled = await own;
    if (!settled.ok) {
      console.warn(`[research] ${ticker} · ${activeView} falla: ${settled.key}=${settled.reason}`);
      throw settled.error instanceof Error
        ? settled.error
        : new Error(`No se pudo cargar la vista ${activeView} de ${ticker}: ${settled.reason}. Reintenta.`);
    }
    return settled.value as ViewWorkspaces[K];
  };
  // Cabecera con cotización: el market YA NO bloquea el primer árbol. El bloque
  // (<HeaderQuoteBlock>) lo espera dentro de su <Suspense> con esqueleto; si el
  // proveedor falla se omite el bloque, nunca se fabrica un precio.
  // La cotizacion de la cabecera se lanza en cuanto se conoce el listado (market),
  // en paralelo al resto de lecturas de la vista. Nunca rechaza: null = el cliente
  // la pide como antes (mismo efecto que el undefined de antes si market falla).
  const decisionQuoteSymbol = quoteSymbolFor({ exchange: company.exchange ?? undefined, currency: company.currency ?? undefined }, ticker);
  const headerQuotePromise = headerQuoteFromMarket(marketPromise, (symbol) => (isE2EMarketFixtureEnabled(process.env, ticker)
    ? Promise.resolve(e2eExtendedQuoteFixture(symbol) as ExtendedQuote)
    : researchRequest<ExtendedQuote>(`/api/companies/${encodeURIComponent(symbol)}/extended-quote`, { timeoutMs: 6000 }).catch(() => null)));
  // Fecha de la cotizacion para el aviso de listado: viaja como promesa (el aviso
  // ya esta en su Suspense). Si market falla, sin fecha (null), como antes.
  const headerPriceAsOfPromise = priceAsOfFromMarket(marketPromise);
  // PER canónico (ronda A11, datos-coherencia): el pie de «Última tesis»
  // pintaba el peTTM de Finnhub (getCompanyPer) mientras Vistazo pinta
  // canonicalPer (precio vivo / BPA TTM canónico): dos PER distintos en
  // la misma ficha (15,9x frente a 14,1x en NVDA). Una sola cifra: la
  // canónica, con la fecha del BPA TTM que la alimenta. Sin precio vivo o
  // sin BPA TTM no hay PER (N/D con motivo), nunca el PER de otra fecha.
  // La prosa de la tesis sigue citando su instantánea con su fecha; el
  // pie ya no finge que sea la cifra vigente.
  const overviewCanonicalPerPromise = activeView === 'overview'
    ? (async (): Promise<{
      value: number | null; note: string | null;
      eps: { value: number; currency: string } | null; adr: AdrBasis; epsPeriodEndNote: string | null;
    }> => {
      const [ttm, headerQuote, keyStats] = await Promise.all([
        overviewTtmPromise ?? Promise.resolve(null),
        headerQuotePromise,
        // Base ADR (A19): sin el ratio este PER salía N veces el de
        // Vistazo/screener para un ADR (precio por ADR / BPA ordinaria).
        overviewKeyStatsPromise ?? Promise.resolve(null),
      ]);
      const eps = canonicalEpsTtm(ttm);
      const adr = adrBasis(keyStats);
      const quote = headerPriceOf(headerQuote);
      const value = quote && eps
        ? canonicalPer({ price: quote.price, currency: quote.currency }, eps, adrBasis(keyStats))
        : null;
      const epsMetric = ttm?.metrics.find((metric) => metric.metric === 'eps_diluted' && metric.basis === 'TTM');
      const periodEnd = epsMetric?.period_end ?? null;
      const epsPeriodEndNote = periodEnd
        ? t('research.fichaPerCanonicalNote', { date: formatMarketDate(periodEnd, undefined, undefined, locale) })
        : null;
      if (value === null) {
        // El motivo real, no un genérico persistente: con BPA TTM negativo
        // (ASTS) no hay PER que consultar, hay pérdidas; sin BPA canónico
        // falta el denominador; solo si falta el precio (arranque frío)
        // LiveCanonicalPer reintenta en cliente y el N/D se resuelve solo.
        const note = eps && eps.value <= 0
          ? t('research.fichaPerNegativeEps')
          : !eps
            ? t('research.fichaPerNoEps')
            : t('research.fichaPerUnavailable');
        return { value: null, note, eps, adr, epsPeriodEndNote };
      }
      return {
        value,
        eps,
        adr,
        epsPeriodEndNote,
        note: epsPeriodEndNote ? [
          epsPeriodEndNote,
          quoteObservationLabel(headerQuote, locale),
        ].filter(Boolean).join(' · ') : null,
      };
    })().catch(() => ({
      value: null, note: t('research.fichaPerUnavailable'), eps: null, adr: undefined, epsPeriodEndNote: null,
    }))
    : undefined;
  // La decisión usa la precedencia canónica, pero exige unidad y base verificadas.
  // Se comparte esta lectura entre las dos variantes de la tarjeta.
  const canonicalFairValuePromise = snapshot.latest_thesis && activeView === 'overview' ? getDecisionFairValue(ticker) : undefined;
  // La tesis del Resumen se resuelve UNA sola vez contra el workspace (la
  // misma fuente que la sección Tesis): crear la promesa no espera nada,
  // la recogen en diferido el panel «Última tesis» y su variante compacta
  // de móvil. Si la lectura falla, el estado es 'unknown' (no se sabe si
  // hay tesis) y el Resumen no anuncia ninguna.
  const overviewThesisPromise: Promise<OverviewThesisResolution> = (async () => {
    if (activeView !== 'overview') return { state: 'none' } as const;
    let workspace: Awaited<ReturnType<typeof getThesisWithScenarios>>;
    try {
      workspace = await viewData('thesis');
    } catch {
      return { state: 'unknown' } as const;
    }
    const history = workspace.historyDetail?.history ?? [];
    const latestUpdatedAt = history.find((entry) => entry.version === workspace.thesis?.version)?.updated_at
      ?? history[0]?.updated_at ?? null;
    // El snapshot declara invalidation_criteria como unknown[] (OpenAPI);
    // el resumen llano espera criterios de texto: se filtran los que no
    // lo son en vez de afirmar el tipo con un cast.
    const snapshotThesis = snapshot.latest_thesis
      ? {
          ...snapshot.latest_thesis,
          invalidation_criteria: snapshot.latest_thesis.invalidation_criteria
            ?.filter((criterion): criterion is string => typeof criterion === 'string') ?? null,
        }
      : null;
    return resolveOverviewThesis(snapshotThesis, { thesis: workspace.thesis, latestUpdatedAt });
  })();
  // Only the side panel needs these reads. Starting them here retains request
  // overlap without making a slow consensus/provider withhold the decision.
  const overviewGlancePromise: Promise<OverviewGlanceData> = activeView === 'overview'
    ? ssr.measure('glance', async () => {
      const [model, shareCapital, credibility, analysts] = await Promise.all([
        glanceModelPromise ?? Promise.resolve(null),
        glanceCapitalPromise ?? Promise.resolve(null),
        glanceCredibilityPromise ?? Promise.resolve(null),
        overviewAnalystsPromise ?? Promise.resolve(null),
      ]);
      return { model, shareCapital, credibility, analysts };
    })
    : Promise.resolve({ model: null, shareCapital: null, credibility: null, analysts: null });

  const dividendSkeleton = (dividends: Awaited<ReturnType<typeof getCompanyDividends>>) => (
    <div aria-busy="true" className={`${DIVIDEND_SKELETON_CLASS} space-y-3 rounded-xl border border-gray-800 bg-surface-1 p-4`} role="status" style={{ '--dividend-skeleton-h': `${dividendSkeletonHeightPx(dividends)}px` } as CSSProperties}><p className="text-sm text-gray-400">{t('common.states.loading')}</p>{[0, 1, 2, 3, 4].map((i) => <div aria-hidden="true" className="h-4 animate-pulse rounded bg-gray-800" key={i} style={{ width: `${92 - i * 16}%` }} />)}</div>
  );

  const buildOverviewDividendsContent = async (): Promise<React.ReactNode> => {
    const dividends = await overviewDividendsPromise ?? null;
    return (
      <Suspense fallback={dividendSkeleton(dividends)}>
        <DividendSnapshotWithKeyStats
          currency={company.currency}
          dividends={dividends}
          keyStatsPromise={overviewKeyStatsPromise ?? Promise.resolve(null)}
          quotePromise={headerQuotePromise}
          ttmPromise={overviewTtmPromise ?? Promise.resolve(null)}
        />
      </Suspense>
    );
  };
  // Constructores de secciones: cada pestaña compone sus módulos como
  // secciones seguidas con título claro («Una fila, no tres menús», 29-oct-2026).
  const buildOverviewContent = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const fmt = await getFormat();
    // marketPromise ya se lanzó en paralelo al snapshot más arriba.
    // Resumen espera el market dentro de su sección diferida: distingue la
    // caída del motor del resto de errores y da el precio al panel.
    const overviewRead = await readOverviewMarket(marketPromise, isBackendUnavailableError);
    if (overviewRead.offline) {
      return <BackendOffline feature={t('research.fichaMarketDataFeature', { ticker })} retryHref={`/research/${ticker}`} />;
    }
    let moatScore: Awaited<ReturnType<typeof getMoatQualityScore>> = null;
    // Fallo de carga ≠ «sin evaluación»: antes el catch dejaba moatScore a
    // null y el panel decía que no hay evaluación generada, aunque la nota
    // existiera y solo hubiera fallado la consulta (motor en frío). El
    // error se declara como error, con reintento, sin inventar la nota.
    let moatLoadError = false;
    try {
      moatScore = await (moatPromise ?? getMoatQualityScore(ticker));
    } catch {
      moatScore = null;
      moatLoadError = true;
    }
    // El resumen NO vuelve a pintar el memo de la tesis: ese documento (con su
    // debate interactivo, historial y afirmaciones) vive en la sección
    // «Tesis» de esta misma pestaña (ancla #tesis-actual). Aquí solo la
    // versión vigente, en versión corta, con salida explícita al documento
    // entero. Dos copias del mismo memo en dos URLs era lo que hacía que las
    // dos pestañas parecieran la misma.
    // Conexión 10b: insiders + 13F en paralelo con el PER; si falla, el panel lo dice.
    // La posición real solo se pide si la empresa está en cartera (misma lectura que Cartera).
    const [per, ownershipSignals, holdingContext] = await ssr.measure('overview', () => Promise.all([
      overviewCanonicalPerPromise!,
      overviewOwnershipPromise!,
      overviewHoldingPromise ?? Promise.resolve(null),
    ]));
    // La tarjeta «Última tesis» NO anuncia lo que el workspace no
    // confirma: si el workspace dice que no hay tesis, el Resumen muestra
    // solo la línea honesta, aunque el snapshot trajera una versión.
    const overviewThesis = await overviewThesisPromise;
    // «En llano» pinta el precio de la MISMA cotización canónica de la
    // cabecera (ya esperada arriba por el PER canónico: no añade espera),
    // fechado y sin truncar; la prosa de la tesis cita su instantánea.
    const headerQuote = await headerQuotePromise;
    const mobileDecisionFirst = overviewThesis.state === 'ok';
    return (
      <div className="space-y-6">
        {overviewThesis.state === 'ok' ? (
          <CompanyPlainSummary thesis={overviewThesis.thesis} model={snapshot.model_summary} quote={headerQuote} locale={locale} />
        ) : null}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(280px,320px)]">
        <div className={`min-w-0 ${mobileDecisionFirst ? 'order-2' : 'order-1'} xl:order-2`}>
          <Suspense fallback={<div aria-busy="true" className="h-80 space-y-3 rounded-xl border border-gray-800 bg-surface-1 p-4" role="status"><p className="text-sm text-gray-400">{t('common.states.loading')}</p>{[0, 1, 2, 3, 4].map((i) => <div aria-hidden="true" className="h-4 animate-pulse rounded bg-gray-800" key={i} style={{ width: `${92 - i * 11}%` }} />)}</div>}>
            <QuickGlanceWithKeyStats
              currency={company.currency}
              glancePromise={overviewGlancePromise}
              headerQuotePromise={headerQuotePromise}
              keyStatsPromise={overviewKeyStatsPromise ?? Promise.resolve(null)}
              ttmPromise={overviewTtmPromise ?? Promise.resolve(null)}
              moatScore={moatScore}
              ticker={ticker}
            />
          </Suspense>
        </div>
        <div className={`min-w-0 space-y-6 ${mobileDecisionFirst ? 'order-1' : 'order-2'} xl:order-1`}>
        {/* Sin posición, CompanyPositionPanel devuelve null y la rejilla
            xl:grid-cols-2 dejaba media columna muerta entre «Última tesis» y
            el Vistazo (hueco medido en prod a 1280px, 15 dic 2026). La
            segunda columna solo existe cuando el panel se pinta. */}
        <div className={`grid grid-cols-1 gap-6 ${holdingContext !== null && holdingContext.status !== 'not_held' ? 'xl:grid-cols-2' : ''}`}>
          <Panel density="compact" title={t('research.fichaLatestThesis')}>
            {overviewThesis.state === 'ok' ? (
              <>
                <div className="flex flex-wrap gap-2">
                  {/*
                      El badge de valoración lee la valorabilidad del
                      snapshot, que es la tesis que el workspace acaba de
                      desmentir cuando fromWorkspace es true: en ese caso no
                      se pinta un veredicto que podría ser de otra versión.
                      Con versiones iguales, el comportamiento no cambia.
                  */}
                  {!overviewThesis.fromWorkspace && thesisIsPublic(overviewThesis.thesis.status) && visibleThesisRating(overviewThesis.thesis.rating, snapshot) ? <Badge>{label(overviewThesis.thesis.rating, t, locale)}</Badge> : null}
                  {overviewThesis.thesis.shared ? <Badge variant="outline">{t('research.fichaSharedThesis')}</Badge> : null}
                  <Badge variant="outline">v{overviewThesis.thesis.version}</Badge>
                  {label(overviewThesis.thesis.status, t, locale) !== label(overviewThesis.thesis.rating, t, locale) ? (
                    <Badge variant="outline">{label(overviewThesis.thesis.status, t, locale)}</Badge>
                  ) : null}
                </div>
                {overviewThesis.updatedAt ? (
                  <p className="mt-2 text-xs tabular-nums text-gray-500">{t('research.fichaThesisUpdatedAt', { date: fmt.formatUserDateTime(overviewThesis.updatedAt) })}</p>
                ) : null}
                {overviewThesis.thesis.status === 'final' && !overviewThesis.thesis.shared ? (
                  <p role="status" className="mt-3 rounded-lg border border-gray-800 bg-surface-1 p-3 text-sm leading-6 text-gray-300">
                    {t('research.fichaAuditedDraftNotice')}
                  </p>
                ) : null}
                <ThesisSummary thesis={overviewThesis.thesis} model={snapshot.model_summary} locale={locale} />
                {/* La tarjeta de decision vive una sola vez en la cabecera
                    (responsive); aqui no se monta la copia de escritorio. */}
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  {/*
                      Leer la tesis es la acción principal de una ficha (por eso
                      es el único destino de primer nivel con grupo propio);
                      regenerarla es la secundaria.
                  */}
                  <Button asChild variant="outline">
                    <Link href="#tesis-actual">
                      <FileText className="mr-2 h-4 w-4" />{t('research.fichaReadFullThesis')}
                    </Link>
                  </Button>
                  <ThesisGenerateButton ticker={ticker} label={t('research.fichaRegenerateThesis')} />
                </div>
              </>
            ) : overviewThesis.state === 'unknown' ? (
              <p role="status" className="mt-3 text-sm leading-6 text-gray-400">{t('research.fichaThesisUnknown')}</p>
            ) : (
              <ThesisGenerateButton ticker={ticker} label={t('research.fichaGenerateFirstThesis')} emptyCopy={t('research.fichaNoThesisYet')} />
            )}
          <LiveCanonicalPer
            symbol={decisionQuoteSymbol}
            initialValue={per.value}
            initialNote={per.note}
            eps={per.eps}
            adr={per.adr}
            epsPeriodEndNote={per.epsPeriodEndNote}
          >
            {snapshot.model_summary ? <div className="flex items-baseline gap-1.5"><dt className="text-gray-500">{t('research.fichaModel')}</dt><dd className="font-semibold text-gray-100"><Link className="inline-flex min-h-11 min-w-11 items-center underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href={`/research/${encodeURIComponent(ticker)}?view=valoracion#modelo`}>{valuationIsPublishable(snapshot.model_summary.status, snapshot.model_summary.publishable) ? t('research.fichaModelPublishable') : t('research.fichaModelBlocked')}</Link></dd></div> : null}
          </LiveCanonicalPer>
          </Panel>
          {/* La tarjeta compacta «Modelo fundamental a largo plazo» solo
              mostraba metadatos internos (framework, versión, motor) y el
              estado, ya presente en el chip «Modelo» de la cabecera (enlazado
              a la vista Modelo con el contenido completo). Redundante: se
              retira del overview; motor, datos y vista Modelo intactos. */}
          {holdingContext !== null && holdingContext.status !== 'not_held' ? <CompanyPositionPanel context={holdingContext} locale={locale} /> : null}
        </div>
        {/* Ficha integral: cobertura, trazabilidad y saltos en un solo panel
            justo tras la decisión. Antes las capas faltantes iban a mitad
            del Resumen, «Por dónde seguir» tras el foso (grid de 5 columnas
            para 4 saltos, sin fuentes ni cambios) y el motivo de
            valorabilidad al final, tras insiders: tres avisos repartidos
            que había que cazar. Ahora: estado primero, huecos con su acción
            y los seis destinos (modelo, oportunidad, comparables,
            documentos, fuentes, cambios) sin duplicar ninguno. */}
        <Panel collapsible="mobile"
          density="compact"
          description={t('research.fichaCoverageDesc')}
          title={t('research.fichaCoverageTitle')}
        >
          {(() => {
            const reason = researchValuabilityReason(snapshot);
            const thesisReason = reason === 'no_thesis' || reason === 'thesis_not_published' || reason === 'thesis_not_publishable';
            const missing = snapshot.research_health.missing ?? [];
            return (
              <>
                <p role="status" className="text-sm leading-6 text-gray-200">
                  {reason === 'valuable' ? t('research.valuability.review') : researchValuabilityReasonLabel(reason, t)}
                  {thesisReason && overviewThesis.state !== 'ok' ? (
                    <>
                      {' · '}
                      <Link className="inline-flex min-h-11 items-center underline decoration-gray-700 underline-offset-4 hover:text-teal-200" href="#tesis-actual">{t('research.fichaReadFullThesis')}</Link>
                    </>
                  ) : null}
                </p>
                {missing.length ? (
                  <div className="mt-2 rounded-lg border border-gray-800 bg-surface-1 p-3 text-sm leading-6 text-gray-300">
                    <p>{t('research.fichaMissingLayersHeading')}</p>
                    <ul className="mt-2 space-y-1">
                      {missing.map((layer) => {
                        const action = missingLayerAction(ticker, layer, t);
                        return (
                          <li key={layer}>
                            {missingLayerLabel(layer, t)}
                            {action ? (
                              <>
                                {' — '}
                                <Link className="inline-flex min-h-11 items-center underline hover:text-teal-200" href={action.href}>
                                  {action.label}
                                </Link>
                              </>
                            ) : null}
                          </li>
                        );
                      })}
                    </ul>
                  </div>
                ) : (
                  <p className="mt-1 text-sm text-gray-400">{t('research.fichaCoverageNoMissing')}</p>
                )}
              </>
            );
          })()}
          <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
            {[
              [t('research.fichaNextModel'), '?view=valoracion#modelo'],
              [t('research.fichaNextOpportunity'), '#oportunidad'],
              [t('research.fichaNextPeers'), '#comparables'],
              [t('research.fichaNextDocs'), '?view=fuentes#documentos'],
              [t('research.fichaNextSources'), '?view=fuentes#fuentes'],
              [t('research.fichaNextChanges'), '?view=fuentes#cambios'],
            ].map(([nextLabel, nextSuffix]) => (
              <NextStepLink href={`/research/${encodeURIComponent(ticker)}${nextSuffix}`} key={nextSuffix}>
                {nextLabel}
              </NextStepLink>
            ))}
          </div>
        </Panel>
        <Suspense fallback={dividendSkeleton(null)}>
          <ResearchSectionContent build={buildOverviewDividendsContent} onError={() => <SectionLoadError locale={locale} title={t('research.dividends.title')} />} />
        </Suspense>
        {/*
            Los cambios recientes vienen en el snapshot y no se pintaban en
            ninguna vista: son la respuesta a "¿esto sigue valiendo lo que
            valía la última vez?".
        */}
        <Panel collapsible="mobile"
          actions={
            <Link
              className="inline-flex min-h-[44px] sm:min-h-0 items-center text-sm text-teal-300 hover:text-teal-200"
              href={`/research/${encodeURIComponent(ticker)}?view=fuentes#cambios`}
            >
              {t('research.fichaViewAllChanges')}
            </Link>
          }
          density="compact"
          title={t('research.fichaLatestChanges')}
        >
          {snapshot.recent_changes?.length ? (
            <ul className="space-y-2">
              {snapshot.recent_changes.slice(0, 3).map((change) => (
                <li className="min-w-0 rounded-lg border border-gray-800/70 bg-black/20 p-3 text-sm text-gray-300" key={change.id}>
                  <div className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1">
                    <Badge variant="outline">{label(change.impact_direction, t, locale)}</Badge>
                    <span className="text-xs text-gray-500">
                      {t('research.fichaMaterialityScore', { score: change.materiality_score })} · {fmt.formatDate(change.created_at)}
                    </span>
                  </div>
                  <p className="break-words leading-6 [overflow-wrap:anywhere]">{changeSummaryText(change.summary, locale)}</p>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-gray-500">{t('research.fichaNoChangesSinceReview')}</p>
          )}
        </Panel>
        <Panel collapsible="mobile"
          actions={moatScore ? (
            <Link
              className="inline-flex min-h-11 min-w-11 items-center text-sm text-teal-300 hover:text-teal-200"
              href={`/research/${encodeURIComponent(ticker)}#foso`}
            >
              {t('research.fichaViewMoatEval')}
            </Link>
          ) : undefined}
          title={t('research.fichaFinancialQuality')}
        >
          {moatScore ? (
            <MoatPanel company={company} metric={moatScore} ti={t} fmt={createFormatters(locale)} />
          ) : moatLoadError ? (
            <EmptyState
              action={(
                // Ancla nativa, no <Link>: reintentar a la misma URL con el
                // App Router es un no-op (mismo criterio que BackendOffline).
                <a
                  className="inline-flex min-h-[44px] items-center gap-2 rounded-md border border-teal-800 px-3 py-2 text-xs font-medium text-teal-300 transition hover:border-teal-600 hover:text-teal-200 sm:min-h-0"
                  href={`/research/${encodeURIComponent(ticker)}`}
                >
                  {t('common.actions.retry')}
                </a>
              )}
              title={t('research.fichaQualityLoadError')}
            />
          ) : (
            <EmptyState
              action={<EmptyLink href="#foso">{t('research.fichaViewMoatEval')}</EmptyLink>}
              title={t('research.fichaNoQualityEval')}
            />
          )}
        </Panel>
        <OwnershipSignalsPanel locale={locale} signals={ownershipSignals} ticker={ticker} />
        {/* Price chart lives once in the company header, across all views. */}
        </div>
      </div>
      </div>
    );
  };

  const buildNoticiasSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    // Noticias de la empresa dentro de su ficha (cohesión: sin salir a
    // /research/news). Mismo componente y misma paginación que la portada de
    // noticias, filtrado por ticker en la API. La lectura sale del lote con
    // presupuesto lanzado arriba; su fallo degrada a aviso, nunca tumba la ficha.
    const newsPage = fichaNewsPageNumber;
    const tickerContext = await getTickerContext().catch(() => ({ portfolioTickers: [] as string[], watchlistTickers: [] as string[], availability: { portfolio: false, watchlist: false } }));
    const fichaNewsEntry = (await fichaNewsPromise).find((entry) => entry.key === 'ficha-news');
    const fichaNewsError = !fichaNewsEntry || !fichaNewsEntry.ok;
    const fetchedNews: Awaited<ReturnType<typeof getResearchNews>> = fichaNewsEntry && fichaNewsEntry.ok ? fichaNewsEntry.value : [];
    const newsHasMore = fetchedNews.length > NEWS_PAGE_SIZE;
    // Cronológico estricto y sin duplicados, misma composición que la
    // portada de noticias: sin ordenar, la materialidad del backend
    // dejaba fechas que subían y bajaban en la ficha.
    const newsEvents = orderedDedupedNewsEvents(fetchedNews.slice(0, NEWS_PAGE_SIZE));
    // Empresa recién añadida sin noticias aún: «preparando» mientras su
    // petición está pendiente (sin nada pendiente, el vacío de siempre).
    if (!fichaNewsError && newsEvents.length === 0 && newsPage === 1 && (await getNewsPreparing(ticker))) {
      return (
        <Panel title={t('research.fichaCompanyNews')}>
          <NewsPreparingNotice ticker={ticker} fallback={null} />
        </Panel>
      );
    }
    // El flujo ya trae su propia sección con cabecera; sin Panel extra.
    return fichaNewsError ? (
      <Panel title={t('research.fichaCompanyNews')}>
        <p className="rounded-lg border border-gray-800 bg-surface-1 p-3 text-sm leading-6 text-gray-300" role="status">
          {t('research.fichaNewsLoadError')}
        </p>
      </Panel>
    ) : (
      <NewsEventsFlow
        events={newsEvents}
        hasMore={newsHasMore}
        inFicha
        key={`ficha-noticias-${ticker}-${newsPage}`}
        lane={null}
        page={newsPage}
        ticker={ticker}
        portfolioTickers={tickerContext.portfolioTickers}
        watchlistTickers={tickerContext.watchlistTickers}
      />
    );
  };

  const buildThesisContent = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const fmt = await getFormat();
    const data = await viewData('thesis');
    const claimGroups = groupClaimsByVersion(data.claims, data.history, t).map(group =>
      reviewVersionGroup(group, company.id, data.historyDetail.history, t),
    ).filter(group => group.claims.length > 0);
    // Conteo deduplicado (lo que se enseña), no filas crudas de todas las
    // versiones: ASTS pintaba 100 afirmaciones = 5 datos x 20 versiones.
    const claimsCount = claimGroups.reduce((total, group) => total + group.claims.length, 0);
    const thesisQuote = thesisLiveQuote(await marketPromise.catch(() => null));
    // CT-01: social de la tesis publicada en la propia ficha. Las tres
    // lecturas devuelven null si el backend no responde o no hay tesis
    // publicada, y los paneles no pintan nada en ese caso: la tesis no
    // cae por la comunidad. El enlace compartido solo lo gestiona el
    // autor de una tesis publicada propia (no una compartida ajena).
    const hasPublishedThesis = data.historyDetail.history.some((entry) => entry.status === 'published');
    const [communityVotes, communityComments, socialState, shareState] = await Promise.all([
      getThesisVotes(ticker),
      getThesisComments(ticker),
      getThesisSocialState(ticker),
      hasPublishedThesis && !data.thesis?.shared ? getThesisShareState(ticker) : Promise.resolve(null),
    ]);
    return (
      <div className="min-w-0 max-w-full space-y-6 [overflow-wrap:anywhere]">
        <div className="flex flex-wrap items-center gap-3">
          <ThesisGenerateButton ticker={ticker} />
          {/* Una tesis compartida es de otro tenant: se lee, no se aprueba. */}
          {data.thesis?.shared ? null : (
          <ThesisApproveButton
            ticker={ticker}
            thesisVersionId={data.thesis?.id ?? null}
            disabled={data.history.length === 0}
            latestStatus={data.thesis?.status ?? null}
            latestVersion={data.thesis?.version ?? null}
            contentState={data.thesis ? thesisContentState(data.thesis) : 'unknown'}
            withheld={data.thesis?.margin_of_safety_status === 'withheld' || Boolean(data.thesis?.valuation_withheld_reason)}
            inferredInputs={thesisUsesInferredInputs(data.thesis?.valuation_basis)}
            valuationPublishable={
              data.thesis?.valuation_basis?.valuation_publishable === false ||
              (snapshot?.model_summary ? !valuationIsPublishable(snapshot.model_summary.status, snapshot.model_summary.publishable) : false)
                ? false
                : data.thesis?.valuation_basis?.valuation_publishable === true || snapshot?.model_summary
                  ? true
                  : null
            }
            missingInputs={data.thesis?.missing_inputs?.length ?? 0}
            evidenceDegraded={data.thesis?.valuation_basis?.evidence_degraded === true}
            rating={data.thesis?.rating ?? null}
            riskNotes={[
              ...(typeof data.thesis?.red_team_score === 'number' && data.thesis.red_team_score < 40 ? [t('research.fichaRiskRedTeam', { score: data.thesis.red_team_score })] : []),
            ]}
            olderPublishedVersion={
              data.historyDetail.history
                .filter((entry) => entry.status === 'published' && entry.version !== data.thesis?.version)
                .map((entry) => entry.version)
                .reduce<number | null>((a, b) => (a === null ? b : Math.max(a, b)), null)
            }
          />
          )}
          <ThesisExportMenu
            hasPublished={data.historyDetail.history.some((entry) => entry.status === 'published')}
            publishedVersionId={data.historyDetail.history.filter((entry) => entry.status === 'published').reduce<{ id: number; version: number } | null>((a, entry) => (a === null || entry.version > a.version ? entry : a), null)?.id ?? null}
            publishedVersion={data.historyDetail.history.filter((entry) => entry.status === 'published').reduce<number | null>((a, entry) => (a === null ? entry.version : Math.max(a, entry.version)), null)}
            latestDraftVersion={data.historyDetail.history.filter((entry) => entry.status !== 'published').map((entry) => entry.version).reduce((a, b) => Math.max(a, b), 0) || null}
            sharedPublishedVersion={data.thesis?.shared && data.thesis.status === 'published' ? data.thesis.version : null}
            ticker={ticker}
            exportRows={[
              [t('research.thesisExport.fieldTicker'), company.ticker],
              [t('research.thesisExport.fieldName'), company.name],
              [t('research.thesisExport.fieldSector'), company.sector],
              [t('research.thesisExport.fieldIndustry'), company.industry],
              [t('research.thesisExport.fieldExchange'), company.exchange],
              [t('research.thesisExport.fieldCurrency'), company.currency],
              [t('research.thesisExport.fieldThesisStatus'), data.thesis?.status ?? null],
              [t('research.thesisExport.fieldThesisVersion'), data.thesis?.version ?? null],
              [t('research.thesisExport.fieldRating'), data.thesis?.rating ?? null],
            ]}
          />
          <TranscriptPdfButton ticker={ticker} />
          {hasPublishedThesis && !data.thesis?.shared ? (
            <ThesisShareButton key={ticker} initialActive={shareState?.active ?? null} ticker={ticker} />
          ) : null}
          {/* El informe tipo analista tenía contenido real (escenarios, TIR,
              SOTP y conclusión) escondido en el menú «…». Se ofrece en la
              pestaña Tesis, junto a las demás salidas del documento. */}
          <Button asChild variant="outline">
            <Link href={`/research/${encodeURIComponent(ticker)}/informe`}>
              <FileText className="mr-2 h-4 w-4" />{t('research.informe.link')}
            </Link>
          </Button>
          <Button asChild variant="ghost">
            <Link className="inline-flex min-h-11 items-center" href="/track-record">{t('research.trackRecordPage.link')}</Link>
          </Button>
          <Badge variant="outline">{t('research.fichaVersionsCount', { count: thesisVersionsTotal(data.historyDetail.count, data.historyDetail.history.length, data.history.length) })}</Badge>
          <Badge variant="outline">{t('research.fichaClaimsCount', { count: claimsCount })}</Badge>
        </div>
        {data.changePreview && data.changePreview.baseline !== 'no_published' ? (
          <section aria-label={t('research.thesisChangePreview.title')} className="rounded-lg border border-gray-800 bg-surface-2/40 p-4">
            <h3 className="text-sm font-semibold text-gray-100">
              {t('research.thesisChangePreview.title', { version: data.changePreview.published_version ?? '?' })}
            </h3>
            {data.changePreview.baseline === 'not_recorded' ? (
              <p className="mt-1 text-sm text-gray-400">{t('research.thesisChangePreview.notRecorded')}</p>
            ) : data.changePreview.changes.length === 0 ? (
              <p className="mt-1 text-sm text-gray-400">{t('research.thesisChangePreview.noChanges')}</p>
            ) : (
              <>
                {data.changePreview.material_change ? (
                  <p className="mt-1 text-sm font-medium text-gray-100" role="alert">{t('research.thesisChangePreview.material')}</p>
                ) : null}
                <ul className="mt-2 space-y-1 text-sm text-gray-300">
                  {data.changePreview.changes.map((change) => (
                    <li key={`${change.kind}-${change.metric}-${change.period}-${change.unit}`}>
                      {t(change.kind === 'value'
                        ? 'research.thesisChangePreview.kind.value'
                        : change.kind === 'period'
                          ? 'research.thesisChangePreview.kind.period'
                          : 'research.thesisChangePreview.kind.source', {
                        metric: metricLabel(change.metric, locale),
                        period: change.period,
                        before: typeof change.before === 'number' ? fmt.formatNumber(change.before) : String(change.before ?? ''),
                        after: typeof change.after === 'number' ? fmt.formatNumber(change.after) : String(change.after ?? ''),
                        source: change.source_type,
                      })}
                      {change.affected_claim_ids.length > 0
                        ? ` · ${t('research.thesisChangePreview.affectedClaims', { count: change.affected_claim_ids.length })}`
                        : ''}
                      {change.stale_claim_ids.length > 0
                        ? ` · ${t('research.thesisChangePreview.staleClaims', { count: change.stale_claim_ids.length })}`
                        : ''}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </section>
        ) : null}
        <ThesisAudioPlayer
          sharedPublishedVersion={data.thesis?.shared && data.thesis.status === 'published' ? data.thesis.version : null}
          ticker={ticker}
          version={data.historyDetail.history.filter((entry) => entry.status === 'published').reduce<number | null>((a, entry) => (a === null ? entry.version : Math.max(a, entry.version)), null)}
        />
        {data.thesis ? (
          <ConsensusWarningNotice currency={company.currency} valuationBasis={data.thesis.valuation_basis} />
        ) : null}
        {data.thesis ? (
          <DecisionDefensibilityPanel
            claimsCount={claimsCount}
            currency={company.currency}
            modelPublishable={snapshot?.model_summary ? valuationIsPublishable(snapshot.model_summary.status, snapshot.model_summary.publishable) : undefined}
            ratingLabel={data.thesis.rating ? label(data.thesis.rating, t, locale) : t('research.notAvailable')}
            statusLabel={data.thesis.status ? label(data.thesis.status, t, locale) : t('research.notAvailable')}
            thesis={data.thesis as unknown as DefensibilityThesis}
          />
        ) : null}
        <div style={{ scrollMarginTop: '5rem' }}>
        <Panel title={t('research.fichaCurrentThesis')}>
          {data.thesis ? (
            <Suspense fallback={null}>
              <ThesisLibrarySource read={readLibraryReadings} ticker={ticker} thesis={data.thesis} locale={locale}
                publishable={!!snapshot?.model_summary && valuationIsPublishable(snapshot.model_summary.status, snapshot.model_summary.publishable)} />
            </Suspense>
          ) : null}
          {data.thesis ? (
            <ThesisMemo
              thesis={data.thesis}
              ticker={ticker}
              locale={locale}
              currency={company.currency}
              liveQuote={thesisQuote}
              model={snapshot?.model_summary}
              extraSections={data.sections.filter((section) => section.section_key !== 'thesis_debate')}
              debateBody={
                data.sections.find((section) => section.section_key === 'thesis_debate')?.body ?? null
              }
            />
          ) : (
            <EmptyState
              action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=fuentes#documentos`}>{t('research.fichaImportSourcesFirst')}</EmptyLink>}
              title={t('research.fichaNoThesis')}
            />
          )}
        </Panel>
        </div>
        <ThesisCommunityCard ticker={ticker} votes={communityVotes} comments={communityComments} />
        <ThesisSocialPanel ticker={ticker} state={socialState} />
        <ThesisScenariosPanel adrRatio={data.thesis?.valuation_basis?.adr_ratio} currency={company.currency} data={data.scenarios} locale={locale} />
        <details className="surface-card rounded-xl border border-gray-700/60 bg-surface-1 p-5" data-testid="thesis-version-history">
          <summary id="thesis-history" className="flex min-h-[44px] scroll-mt-24 cursor-pointer flex-wrap items-center justify-between gap-2 text-base font-semibold tracking-tight text-gray-100 sm:min-h-0">
            <span>{t('research.fichaVersionHistory')}</span>
            <span className="flex flex-wrap items-center gap-2 text-xs font-normal text-gray-400">
              <Badge variant="outline">{thesisVersionsTotal(data.historyDetail.count, data.historyDetail.history.length, data.history.length) > data.historyDetail.history.length
                ? t('research.fichaVersionsShownCount', { shown: data.historyDetail.history.length, count: thesisVersionsTotal(data.historyDetail.count, data.historyDetail.history.length, data.history.length) })
                : t('research.fichaVersionsCount', { count: data.historyDetail.history.length })}</Badge>
              {data.historyDetail.history[0] ? (
                <span className="tabular-nums">
                  {t('research.fichaLatestVersionTag', {
                    version: data.historyDetail.history[0].version,
                    status: label(data.historyDetail.history[0].status, t, locale),
                  })}
                </span>
              ) : null}
            </span>
          </summary>
          <div className="mt-4">
            <FairValueHistoryPanel versions={data.history} currency={company.currency} locale={locale} />
            {data.historyDetail.history.length === 0 ? (
              <EmptyState title={t('research.fichaNoVersionHistory')} />
            ) : (
              <PagedList
                className="space-y-3"
                items={collapseVersionHistory(data.historyDetail.history).map((group) => {
                  const entry = group[0];
                  return {
                    key: `history-${entry.id}`,
                    node: (
                      <div className="rounded-lg border border-gray-800 bg-surface-2/40 p-4">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge variant="outline">v{entry.version}</Badge>
                          {group.length > 1 ? (
                            <Badge variant="outline">{t('research.fichaSameSummaryVersions', { count: group.length, from: entry.version, to: group[group.length - 1].version })}</Badge>
                          ) : null}
                          {versionHistoryBadges(entry, (v) => label(v, t, locale)).map((badge) => (
                            <Badge
                              key={badge.key}
                              variant={
                                badge.key === 'rating-change'
                                  || (badge.key === 'status' && entry.status === 'published')
                                  ? 'default'
                                  : 'outline'
                              }
                            >
                              {badge.text}
                            </Badge>
                          ))}
                          <span className="ml-auto text-xs tabular-nums text-gray-500">
                            {fmt.formatUserDateTime(entry.updated_at)}
                          </span>
                        </div>
                        {entry.valuation?.expected_value != null ? (
                          <p className="mt-2 text-sm tabular-nums text-gray-200" data-testid="thesis-history-fair-value">
                            {t('research.fichaHistoryFairValue', {
                              value: fmt.formatPrice(entry.valuation.expected_value, entry.valuation.currency ?? undefined),
                            })}
                            {entry.valuation.bear_value != null && entry.valuation.bull_value != null
                              ? ` · ${t('research.fichaHistoryRange', {
                                  low: fmt.formatPrice(entry.valuation.bear_value, entry.valuation.currency ?? undefined),
                                  high: fmt.formatPrice(entry.valuation.bull_value, entry.valuation.currency ?? undefined),
                                })}`
                              : ''}
                            {entry.diff?.fair_value_change_pct != null
                              ? ` · ${t('research.fichaHistoryChange', {
                                  pct: fmt.formatPercent(entry.diff.fair_value_change_pct / 100, { digits: 1, signDisplay: 'always' }),
                                })}`
                              : ''}
                            {entry.valuation.current_price != null
                              ? ` · ${t('research.fichaHistoryPriceThen', {
                                  price: fmt.formatPrice(entry.valuation.current_price, entry.valuation.currency ?? undefined),
                                })}`
                              : ''}
                          </p>
                        ) : null}
                        {entry.review ? (
                          <p className="mt-2 text-xs tabular-nums text-gray-500">
                            {t('research.thesisHistory.review', {
                              version: entry.version,
                              result: label(entry.review.result, t, locale),
                              date: fmt.formatUserDateTime(entry.review.decided_at),
                            })}
                          </p>
                        ) : null}
                        {entry.diff ? (
                          <p className="mt-2 text-sm leading-6 text-gray-400">{entry.diff.change_summary}</p>
                        ) : (
                          <p className="mt-2 text-xs text-gray-500">{t('research.fichaFirstVersionNoDiff')}</p>
                        )}
                        {entry.valuation?.withheld_reason ? (
                          <p className="mt-1 text-sm leading-6 text-gray-400">{t('research.fichaHistoryArchived')}</p>
                        ) : null}
                        {entry.diff?.affected_assumptions?.length ? (
                          <p className="mt-1 text-xs leading-5 text-gray-500">
                            {t('research.fichaHistoryAssumptions', { list: entry.diff.affected_assumptions.join(', ') })}
                          </p>
                        ) : null}
                        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs tabular-nums text-gray-500">
                          <span>{t('research.fichaRedTeamScore', { score: entry.red_team_score })}</span>
                          <span>{t('research.fichaDataConfidence', { score: entry.data_confidence_score })}</span>
                        </div>
                        <VersionProofLinks versions={group} groups={claimGroups} ticker={ticker} t={t} />
                      </div>
                    ),
                  };
                })}
                label={t('research.fichaVersionHistory')}
                pageSize={10}
              />
            )}
            <p className="mt-3 text-xs text-gray-500">
              {t('research.fichaHistoryFootnote')}
            </p>
          </div>
        </details>
        <Panel title={t('research.fichaClaimsEvidence')}>
          <ResearchClaimForm action={createResearchClaim.bind(null, ticker)} locale={locale} />
          <div className="space-y-3">
            {claimGroups.length ? claimGroups.map((group) => (
              <details key={group.key} open={group.claims.some((claim) => claim.thesis_version_id === data.thesis?.id)} className="rounded-lg border border-gray-800 p-3">
                <VersionProofHeading group={group} ticker={ticker} t={t} />
                <PagedList
                  className="mt-3"
                  items={group.claims.map((claim) => ({
                    key: `claim-${claim.id}`,
                    node: (
                      <div className="rounded-lg border border-gray-800 p-4">
                        <div className="flex flex-wrap gap-2"><Badge variant="outline">{label(claim.status, t, locale)}</Badge><Badge variant="outline">{t('research.fichaMaterialityLower', { score: claim.materiality_score })}</Badge></div>
                        <p className="mt-3 text-sm text-gray-300">{claim.statement}</p>
                        <ClaimEvidenceList evidence={claim.evidence} locale={locale} t={t} />
                      </div>
                    ),
                  }))}
                  label={t('research.fichaClaimsOf', { label: group.label })}
                  pageSize={10}
                />
              </details>
            )) : (
              <EmptyState
                action={<EmptyLink href="#statement">{t('research.fichaWriteFirstClaim')}</EmptyLink>}
                title={t('research.fichaNoClaims')}
              />
            )}
          </div>
        </Panel>
      </div>
    );
  };

  const buildChangesContent = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const locale = await getLocale();
    const data = await viewData('changes');
    // Contexto de guía (revisiones anclables + noticias atribuidas): opcional,
    // su fallo no puede romper la pestaña Seguir.
    // Operaciones simuladas de la empresa: mismo carácter opcional que la guía.
    const [guideContext, paperTrades, holdingContext] = await Promise.all([
      getGuideContext(ticker).catch(() => null),
      getCompanyPaperTrades(ticker).catch(() => null),
      // Importe y peso en Cartera para la tarjeta decidible (misma lectura
      // que la ficha/Cartera: getCompanyHolding). Su fallo no rompe Seguir.
      getCompanyHolding(ticker).catch(() => ({ status: 'error' as const, message: t('research.fichaHoldingLoadError') })),
    ]);
    const changesHolding = holdingContext.status === 'held'
        ? {
            status: 'held' as const,
            value: !holdingContext.holding.valueMissing && !holdingContext.holding.valuationHold
              ? holdingContext.holding.value : null,
            currency: holdingContext.holding.baseCurrency,
            weightPercent: holdingContext.weightPercent,
            asOf: holdingContext.positionsAsOf,
          }
        : { status: holdingContext.status };
    // La guía no repite las noticias que esta misma pestaña ya enseña en el
    // flujo (#noticias): el mismo titular salía dos veces en Datos y fuentes
    // (auditoría A10, Nintendo en NVDA). Si el filtro se lo come todo, el
    // bloque se oculta en vez de fingir que no hay noticias.
    const fichaNewsEntry = (await fichaNewsPromise).find((entry) => entry.key === 'ficha-news');
    const shownNews = fichaNewsEntry && fichaNewsEntry.ok ? orderedDedupedNewsEvents(fichaNewsEntry.value.slice(0, NEWS_PAGE_SIZE)) : [];
    const guideNews = guideContext ? excludeShownGuideNews(guideContext.latest_news, shownNews) : [];
    const guideNewsHidden = guideContext !== null && guideContext.latest_news.length > 0 && guideNews.length === 0;
    return (
      <div className="space-y-6">
        {data.changes.length || data.reviews.length || data.alerts.length ? (
          <ChangesFeed
            alerts={data.alerts.map(alert => ({ ...alert, severityLabel: etiquetaValor(alert.severity, locale) }))}
            changes={data.changes}
            holding={changesHolding}
            reviews={data.reviews}
            ticker={ticker}
          />
        ) : (
          <Panel title={t('research.fichaWhatChanged')}>
            <EmptyState
              action={<EmptyLink href="/research/news">{t('research.fichaAnalyzeLatestNews')}</EmptyLink>}
              title={t('research.fichaNoMaterialChanges')}
            />
          </Panel>
        )}
        <ThesisWatchPanel ticker={ticker} />
        <GuideContextPanel ticker={ticker} context={guideContext ? { ...guideContext, latest_news: guideNews } : null} hideReviews hideNews={guideNewsHidden} />
        <DecisionAndRealityPanel ticker={ticker} decisions={data.decisions} reviews={data.expectations} trades={data.trades} alerts={data.alerts} t={t} locale={locale} />
        <CompanyPaperTrades locale={locale} state={paperTrades} ticker={ticker} />
      </div>
    );
  };

  const buildInsidersSection = async (): Promise<React.ReactNode> => (
    <InsidersSection locale={locale} summary={await viewData('insiders')} ticker={ticker} />
  );
  const buildPoliticosSection = async (): Promise<React.ReactNode> => (
    <PoliticiansSection data={await viewData('politicos')} locale={locale} ticker={ticker} />
  );
  const buildHoldersSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const fmt = await getFormat();
    const holders = await viewData('holders');
    // Propietarios = 13F (gestores) + insiders (Form 4, SEC EDGAR, gratis).
    // Los Form 4 persistidos se leen del backend; sin red ni proveedor de
    // pago. Best-effort: cualquier fallo degrada a panel vacio honesto.
    // Sin getInsiderFilings: desde la ficha sin duplicados (#7304) los
    // Form 4 se pintan en la seccion Insiders (summary) y este fetch
    // quedo muerto: una llamada al backend por visita a Propietarios
    // cuyo resultado nadie leia (A17, lint no-unused-vars).
    const [participation, institutions, funds] = await Promise.all([
      getParticipationFilings(ticker).catch(() => null),
      // Todos los gestores 13F (no solo los superinversores): best-effort, un
      // fallo degrada a su propio estado vacío honesto.
      getInstitutionalHolders(ticker).catch(() => null),
      // Fondos y ETF (N-PORT): mismo trato best-effort.
      getFundHolders(ticker).catch(() => null),
    ]);
    return (
      <div className="space-y-6">
        <ParticipationFilingsPanel data={participation} locale={locale} />
        {holders === null ? (
          <EmptyState title={t('research.fichaHoldersLoadError')} />
        ) : holders.status === 'sin_identificador' ? (
          <EmptyState title={overlapText(holders.identity_source, locale) ?? t('research.fichaNoCusipIdentity')} />
        ) : holders.status === 'sin_datos' ? (
          <EmptyState title={t('research.fichaNo13fSynced')} />
        ) : (
          <Panel title={t('research.fichaHoldersPanel')}>
            {holders.holders.length ? (
              <ul className="space-y-3">
                {holders.holders.map((holder) => {
                  const filingHref = safeHttpUrl(holder.filing_url);
                  return (
                  <li className="rounded-lg border border-gray-800 p-3 text-sm" key={holder.slug}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                      <Link className="flex min-h-11 min-w-0 items-center font-medium text-teal-300 hover:text-teal-200" href={`/inversores/${holder.slug}`}><span className="truncate">{holder.name}</span></Link>
                      <span className="tabular-nums text-gray-200">{holder.value_usd !== null ? fmt.formatMarketCapUsd(holder.value_usd) : fmt.na}</span>
                    </div>
                    <p className="mt-1 text-xs text-gray-500">
                      {t('research.fichaPortfolioAt', { date: holder.report_date ? fmt.formatDate(holder.report_date) : t('research.fichaUnknownDate') })}
                      {holder.coverage === 'partial' ? ` · ${t('research.fichaPartialData')}` : ''}
                      {filingHref ? (
                        <>
                          {' · '}
                          <a className="relative whitespace-nowrap text-teal-300 underline decoration-gray-700 underline-offset-4 before:absolute before:-inset-x-2 before:-inset-y-4 before:content-[''] hover:text-teal-200" href={filingHref} rel="noopener noreferrer" target="_blank">{t('research.fichaOriginal13f')}</a>
                        </>
                      ) : null}
                    </p>
                  </li>
                  );
                })}
              </ul>
            ) : (
              <EmptyState title={t('research.fichaNoManagerDeclares')} />
            )}
            <p className="mt-4 text-xs text-gray-500">
              {t('research.fichaManagersSummary', { withData: holders.managers_with_data, withoutData: holders.managers_without_data })}
              {holders.managers_partial ? t('research.fichaManagersPartialSuffix', { count: holders.managers_partial }) : ''} · {ownershipLimitations(holders.limitations)}
            </p>
          </Panel>
        )}
        <InstitutionalHoldersPanel data={institutions} locale={locale} />
        <InstitutionalActivitySection ticker={ticker} query={{ ...query, pagina: Array.isArray(query.pagina) ? query.pagina[0] : query.pagina }} locale={locale} />
        <FundHoldersPanel data={funds} locale={locale} />
      </div>
    );
  };

  const buildFinancialsContent = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const ttmRead = viewData('financialTtm');
    const dividendTtm = ttmRead.catch(() => null);
    return (
      <div className="space-y-6">
        {/* Auditoría 5 (11-dic-2026): sin botones de administración en la
            ficha (Refrescar FMP/ESEF/SEC, Recalcular): el refresco es trabajo
            del sistema, no del usuario final. */}
        <Panel title={t('research.fichaCurrentFundamentals')}>
          <DeferredResearchSection
            build={async () => <TtmPanel ttm={await ttmRead} locale={locale} />}
            onError={() => <SectionLoadError locale={locale} title={t('research.fichaCurrentFundamentals')} />}
          />
        </Panel>
        <Panel title={t('research.debtLeases.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (debtLeasesRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <DebtLeasesPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.debtLeases.title')} />}
          />
        </Panel>
        <Panel title={t('research.nonRecurring.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (nonRecurringRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <NonRecurringPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.nonRecurring.title')} />}
          />
        </Panel>
        <Panel title={t('research.marginTrend.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (marginTrendRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <MarginTrendPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.marginTrend.title')} />}
          />
        </Panel>
        <Suspense fallback={<div aria-busy="true" className="h-28 space-y-3 rounded-xl border border-gray-800 bg-surface-1 p-4" role="status"><p className="text-sm text-gray-400">{t('common.states.loading')}</p><div aria-hidden="true" className="h-4 w-3/4 animate-pulse rounded bg-gray-800" /><div aria-hidden="true" className="h-4 w-1/2 animate-pulse rounded bg-gray-800" /></div>}>
          <FinancialsDividendPanel currency={company.currency} ticker={ticker} quotePromise={headerQuotePromise} ttmPromise={dividendTtm} />
        </Suspense>
        <Panel collapsible="mobile" title={t('research.fichaTraceableMetrics')}>
          <DeferredResearchSection
            build={async () => <MetricsGrid metrics={await viewData('financialMetrics')} />}
            onError={() => <SectionLoadError locale={locale} title={t('research.fichaTraceableMetrics')} />}
          />
        </Panel>
        <Panel collapsible="mobile" title={t('research.fichaCanonicalFacts')}>
          <DeferredResearchSection
            build={async () => <FactTable ticker={ticker} locale={locale} facts={await viewData('financialFacts')} />}
            onError={() => <SectionLoadError locale={locale} title={t('research.fichaCanonicalFacts')} />}
          />
        </Panel>
      </div>
    );
  };

  const buildModelSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const locale = await getLocale();
    const model = await viewData('model');
    return (
      <div className="space-y-5">
        <MutationForm aria-label={t('research.fichaGenerateModelFormAria')} action={refreshCompanyResearchModel.bind(null, ticker)} successMessage={t('research.fichaModelGenerated')}><Button type="submit"><RefreshCcw className="mr-2 h-4 w-4" />{t('research.fichaGenerateModel')}</Button></MutationForm>
        <LongTermModelPanel model={model?.status === 'not_generated' ? null : model} ticker={ticker} t={t} locale={locale} />
      </div>
    );
  };

  const buildMarketOpportunitySection = async (): Promise<React.ReactNode> => {
    return <MarketOpportunityView model={await viewData('model')} ticker={ticker} />;
  };

  const buildRedFlagsSection = async (): Promise<React.ReactNode> => {
    const [result] = await (redFlagsRead ?? []);
    if (result && !result.ok) throw result.error ?? new Error(result.reason);
    return <RedFlagsPanel data={result?.value ?? null} locale={locale} />;
  };

  const buildMoatSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const moat = await viewData('moat');
    return (
      <div className="space-y-5">
        <MutationForm aria-label={t('research.fichaMoatFormAria')} action={refreshCompanyResearchModel.bind(null, ticker)} successMessage={t('research.fichaMoatRefreshed')}><Button type="submit" variant="outline"><ShieldCheck className="mr-2 h-4 w-4" />{t('research.fichaReevaluateEvidence')}</Button></MutationForm>
        <MoatClassificationPanel moat={moat} ti={t} locale={locale} />
        <MoatChecklistPanel moat={moat} ti={t} />
        <MoatMethodPanel moat={moat} ti={t} locale={locale} />
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {moat?.moats.length ? moat.moats.map((item) => {
            const definition = moatDefinition(item.type, t);
            return (
              <div className="rounded-xl border border-gray-800 bg-surface-1 p-4" key={item.type}>
                <div className="flex justify-between gap-3"><MoatTerm type={item.type} /><Badge>{t('research.fichaMoatStrength', { value: item.strength })}</Badge></div>
                <p className="mt-3 text-sm text-gray-400">{label(item.status, t, locale)} · {label(item.trend, t, locale)} · {t('research.fichaPersistence')} {label(item.persistence, t, locale)}</p>
                {definition ? <p className="mt-2 text-xs leading-5 text-gray-500">{definition}</p> : null}
                <p className="mt-2 text-xs text-gray-500">{t('research.fichaMoatClaims', { forCount: item.supporting_claim_ids.length, againstCount: item.contradicting_claim_ids.length })}</p>
              </div>
            );
          }) : (
            <EmptyState
              action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=valoracion#modelo`}>{t('research.fichaGenerateModelReevaluate')}</EmptyLink>}
              title={t('research.fichaNoMoatEval')}
            />
          )}
        </div>
      </div>
    );
  };

  const buildPeersSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const locale = await getLocale();
    const peers = await viewData('peers');
    const peerComparison = peers.comparison;
    // Sin conjunto de comparables, la sección pintaba tres paneles vacíos
    // seguidos («Sin conjunto · 0 comparables», tabla oculta y «Sin análisis
    // de comparables persistido») que decían lo mismo tres veces. Un solo
    // vacío declarado, sin paneles fantasma (A12).
    if (!peerComparison || (peerComparison.peer_count ?? 0) === 0) {
      return (
        <EmptyState
          action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}?view=fuentes#documentos`}>{t('research.fichaNextDocs')}</EmptyLink>}
          description={t('research.fichaNoPeerAnalysis')}
          title={t('research.fichaNoPeerSet')}
        />
      );
    }
    return (
      <div className="space-y-6">
        <Panel title={t('research.fichaPeerSet')}><p className="text-sm text-gray-300">{peers.comparison?.basis ? peerLabel(t, PEERS_BASIS_KEYS, peers.comparison.basis) : t('research.fichaNoPeerSet')} · {t('research.fichaPeersWithData', { count: peers.comparison?.peer_count ?? 0 })}{(peers.comparison?.peers_without_data ?? []).length > 0 ? t('research.fichaPeersWithoutDataSuffix', { list: (peers.comparison?.peers_without_data ?? []).join(', ') }) : ''}</p><div className="mt-4 flex flex-wrap gap-2">{peers.comparison?.companies.map((peer) => <Link aria-current={peer.is_target ? 'page' : undefined} className="inline-flex min-h-11 items-center" href={`/research/${encodeURIComponent(peer.ticker)}`} key={peer.ticker}><Badge variant={peer.is_target ? 'default' : 'outline'}>{peer.ticker}</Badge></Link>)}</div></Panel>
        {peerComparison && peerComparison.metrics.length > 0 && peerComparison.companies.length > 1 ? (
          <Panel collapsible="mobile" title={t('research.fichaPeerTableTitle')} description={t('research.fichaPeerTableDescription')}>
            <div className="overflow-x-auto" role="region" aria-label={t('research.fichaPeerTableTitle')} tabIndex={0}>
              <table className="w-full min-w-[720px] text-left text-sm">
                <thead>
                  <tr className="border-b border-gray-800 text-xs uppercase tracking-wide text-gray-500">
                    <th className="sticky left-0 z-10 bg-surface-1 py-2 pr-4" scope="col">{t('research.fichaPeerCompany')}</th>
                    {peerComparison.metrics.map((metric) => (
                      <th className="whitespace-nowrap px-3 py-2 text-right" key={metric} scope="col">{metricLabel(metric, locale)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {peerComparison.companies.map((peer) => (
                    <tr className={`border-b border-gray-900 ${peer.is_target ? 'bg-teal-400/5' : ''}`} key={peer.ticker}>
                      <th className="sticky left-0 z-10 bg-surface-1 py-2 pr-4 text-left font-normal" scope="row">
                        <Link className="inline-flex min-h-11 items-center font-semibold text-teal-300 hover:text-teal-200" href={`/research/${encodeURIComponent(peer.ticker)}`}>{peer.ticker}</Link>
                        <span className="block max-w-40 truncate text-xs text-gray-500" title={peer.name}>{peer.name}</span>
                      </th>
                      {peerComparison.metrics.map((metric) => (
                        <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-gray-300" key={metric}>
                          {formatPeerValue(peer.metrics[metric]?.value, metric, locale, t)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Panel>
        ) : null}
        {Object.keys(peers.comparison?.benchmarks ?? {}).length > 0 ? (
        <Panel collapsible="mobile" title={t('research.fichaPeerMetrics')}><div className="grid grid-cols-1 gap-3 sm:grid-cols-2">{Object.entries(peers.comparison?.benchmarks ?? {}).map(([metric, value]) => <div className="rounded-lg border border-gray-800 bg-surface-2/40 p-3" key={metric}><div className="text-sm text-gray-200">{metricLabel(metric, locale)}</div><div className="mt-2 text-sm tabular-nums text-gray-300">{t('research.fichaPeerTarget', { value: formatPeerValue(value.target_value, metric, locale, t) })}{value.target_atypical ? t('research.fichaAtypicalSuffix') : ''}{t('research.fichaMedianSuffix', { value: peerMedianText(value, metric, locale, t) })}{t('research.fichaSampleSuffix', { count: value.peer_sample_size })}</div>{(value.excluded_atypical ?? []).length > 0 ? <div className="mt-1 text-sm tabular-nums text-gray-400">{t('research.fichaOutsideMedian', { list: (value.excluded_atypical ?? []).map((ex) => `${ex.ticker} ${ex.value ?? t('research.fichaNoDataShort')}`).join(', ') })}</div> : null}</div>)}</div></Panel>
        ) : null}
        {peers.analysis?.methodology || (peers.analysis?.insufficient_data ?? []).length > 0 ? (
        <Panel collapsible="mobile" title={t('research.fichaAdvantages')}><p className="text-sm text-gray-400">{peers.analysis?.methodology ? peerLabel(t, PEERS_METHODOLOGY_KEYS, peers.analysis.methodology) : t('research.fichaNoPeerAnalysis')}</p>{(peers.analysis?.insufficient_data ?? []).length > 0 ? <p className="mt-3 text-sm text-gray-400">{(peers.analysis?.insufficient_data ?? []).map((item) => termLabel(item, locale)).join(', ')}</p> : null}</Panel>
        ) : null}
      </div>
    );
  };

  const buildValuationContent = async (): Promise<React.ReactNode> => {
    return (
      <div className="space-y-6">
        <ValuationView valuation={await viewData('valuation')} ticker={ticker} />
        <div className="scroll-mt-6" id="que-hace-falta-creer"><Suspense fallback={<WhatToBelieveSkeleton />}><WhatToBelieveSection ticker={ticker} /></Suspense></div>
        <div className="scroll-mt-6" id="desglose-partes"><Suspense fallback={<SotpBreakdownSkeleton />}><SotpBreakdownSection ticker={ticker} variant={sotpVariantParam(query.sotp)} /></Suspense></div>
        <Panel title={t('research.valuationHistory.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (valuationHistoryRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <ValuationHistoryPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.valuationHistory.title')} />}
          />
        </Panel>
        <Panel title={t('research.shareholderIrr.title')}>
          <DeferredResearchSection
            build={async () => {
              // En paralelo, no en cadena: esperar la TIR y DESPUÉS pedir el
              // valor justo canónico sumaba las dos latencias y la sección
              // pasaba de 8 s aunque cada lectura por separado entrara.
              const [[result], canonicalFairValue] = await Promise.all([
                shareholderIrrRead ?? [],
                getCanonicalFairValue(ticker),
              ]);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <ShareholderIrrPanel data={result?.value ?? null} locale={locale} canonicalFairValue={canonicalFairValue} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.shareholderIrr.title')} />}
          />
        </Panel>
        <Panel title={t('research.thesis5y.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (thesis5yRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <ThesisProjectionPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.thesis5y.title')} />}
          />
        </Panel>
        <Link className="inline-flex min-h-[44px] items-center text-sm text-teal-300 sm:min-h-0" data-testid="informe-link" href={`/research/${encodeURIComponent(ticker)}/informe`}>{t('research.informe.link')} →</Link>
      </div>
    );
  };

  const buildDocumentsContent = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const fmt = await getFormat();
    // La biblioteca personal y la doctrina arrancan con el archivo SEC
    // pero no lo bloquean: sus lecturas tienen límites y estados propios.
    const libraryRead = readLibraryReadings(ticker);
    const doctrineRead = getKnowledgePrinciplesForTicker(ticker).catch(() => null);
    const archive = await viewData('documents');
    const { documents, documentsTotal, page, pageInfo } = archive;
    const archiveUrl = (n: number) => `?${new URLSearchParams({ view: "fuentes", docPage: String(n), docTitle })}#documentos`;
    const hasNext = pageInfo ? page < pageInfo.pages : documents.length === 50;
    return (
      <div className="space-y-6">
        {/* F249: las fichas enlazan a la fuente primaria cuando el
            documento tiene source_url (filings SEC la traen); sin URL la
            ficha queda como texto, nunca un enlace roto. */}
        <Panel actions={<Link className="inline-flex min-h-11 items-center text-sm text-teal-300" href={`/research/${encodeURIComponent(ticker)}/filings`}>{t('research.fichaYearOverYearReport')}</Link>}>
          {docTitle || page > 1 || hasNext ? (
            <div className="mb-4 space-y-3">
              <form action="#documentos" className="flex flex-wrap gap-2">
                <input type="hidden" name="view" value="fuentes" />
                <input name="docTitle" key={docTitle} defaultValue={docTitle} type="search" maxLength={120}
                  aria-label={t('research.documentsList.archive')} placeholder={t('research.documentsList.archive')}
                  className="min-h-11 min-w-0 flex-1 rounded-md border border-gray-700 bg-gray-900 px-3" />
                <button className="min-h-11 text-teal-300" type="submit">{t('research.documentsList.searchAria')}</button>
              </form>
              <nav className="flex flex-wrap items-center gap-4 text-sm" aria-label={t('research.documentsList.archive')}>
                {page > 1 ? <Link className="inline-flex min-h-11 items-center text-teal-300" href={archiveUrl(page - 1)}>{t('ui.pagination.prev')}</Link> : null}
                {pageInfo && documentsTotal !== null ? <span>{pageInfo.from}–{pageInfo.to} / {documentsTotal}</span> : null}
                {hasNext ? <Link className="inline-flex min-h-11 items-center text-teal-300" href={archiveUrl(page + 1)}>{t('ui.pagination.next')}</Link> : null}
              </nav>
            </div>
          ) : null}
          {documents.length ? (
            <DocumentsList key={archiveUrl(page)}
              documents={documents.map((document) => ({
                id: document.id,
                title: document.title,
                url: safeHttpUrl(document.source_url),
                tier: etiquetaTierFuente(document.source_tier, locale),
                tierRank: tierRankFuente(document.source_tier),
                type: label(document.source_type, t, locale),
                published: document.published_at ? fmt.formatDate(document.published_at) : t('research.fichaUnknownDate'),
                publishedTs: document.published_at ?? null,
              }))}
            />
          ) : docTitle || page > 1 ? (
            <p>{t('research.documentsList.noMatch')}</p>
          ) : (
            <EmptyState
              action={<EmptyLink href="#anadir-fuente">{t('research.fichaImportFirstDoc')}</EmptyLink>}
              title={t('research.fichaNoDocsIngested')}
            />
          )}
        </Panel>
        <Panel title={t('research.dataDepth.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (dataDepthRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <DataDepthPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.dataDepth.title')} />}
          />
        </Panel>
        <Panel title={t('research.claimFreshness.title')}>
          <DeferredResearchSection
            build={async () => {
              const [result] = await (claimFreshnessRead ?? []);
              if (result && !result.ok) throw result.error ?? new Error(result.reason);
              return <ClaimFreshnessPanel data={result?.value ?? null} locale={locale} />;
            }}
            onError={() => <SectionLoadError locale={locale} title={t('research.claimFreshness.title')} />}
          />
        </Panel>
        <Panel title={t('research.fichaLibraryReadings')} actions={<Link className="inline-flex min-h-11 items-center text-sm text-teal-300" href="/knowledge?tab=subir">{t('research.fichaAddToLibrary')}</Link>}>
          <Suspense fallback={<p role="status">{t('common.states.loading')}</p>}>
            <ResearchSectionContent
              build={async () => {
                const libraryReadings = await libraryRead;
                return libraryReadings === null ? (
                    <EmptyState title={t('research.fichaLibraryLoadError')} />
                  ) : libraryReadings.length ? (
                    <ul className="space-y-3">
                      {libraryReadings.map((reading) => (
                        <li className="rounded-lg border border-gray-800 p-4" key={reading.id}>
                          <div className="flex flex-wrap items-center gap-2">
                            <FileText className="h-4 w-4 text-teal-300" />
                            <Link className="font-medium text-gray-200 underline decoration-gray-700 underline-offset-4 transition hover:text-teal-200" href={libraryDocumentHref(reading.id)}>{reading.title}</Link>
                          </div>
                          <p className="mt-2 text-xs text-gray-500">{reading.author ?? t('research.fichaUnknownAuthor')}{reading.publication_date ? ` · ${fmt.formatDate(reading.publication_date)}` : ''}</p>
                        </li>
                      ))}
                    </ul>
                  ) : (
                    <EmptyState
                      action={<EmptyLink href="/knowledge">{t('research.fichaAssignTickerToDoc')}</EmptyLink>}
                      title={t('research.fichaNoLibraryLink', { ticker })}
                    />
                );
              }}
              onError={() => <SectionLoadError locale={locale} title={t('research.fichaLibraryReadings')} />}
            />
          </Suspense>
        </Panel>
        <Panel title={t('research.fichaDoctrineTitle', { ticker })} actions={<LibraryChat label={t('research.fichaAskLibraryTicker', { ticker })} scope="library" ticker={ticker} />}>
          <Suspense fallback={<p role="status">{t('common.states.loading')}</p>}>
            <ResearchSectionContent
              build={async () => {
                const doctrinePrinciples = await doctrineRead;
                const libraryReadings = doctrinePrinciples?.length ? await libraryRead : null;
                return doctrinePrinciples === null ? (
                    <EmptyState title={t('research.fichaLibraryLoadError')} />
                  ) : doctrinePrinciples.length ? (
                    <ul className="space-y-3">
                      {doctrinePrinciples.map((principle) => {
                        const source = libraryReadings?.find((reading) => reading.id === principle.knowledge_document_id);
                        return (
                          <li className="rounded-lg border border-gray-800 p-4" key={principle.id}>
                            <div className="flex flex-wrap items-center gap-2">
                              <Badge variant="outline">{etiquetaValor(principle.category, locale)}</Badge>
                            </div>
                            <p className="mt-2 text-sm leading-6 text-gray-200">{principle.principle}</p>
                            <p className="mt-2 text-xs text-gray-500">
                              <Link className="text-teal-300 underline underline-offset-2 hover:text-teal-200" href={libraryDocumentHref(principle.knowledge_document_id)}>
                                {source?.title ?? t('knowledge.documentRef', { id: principle.knowledge_document_id })}
                              </Link>
                              {principle.page_number !== null && principle.page_number !== undefined ? ` · ${t('knowledge.pageLabel', { page: fmt.formatNumber(principle.page_number, { maximumFractionDigits: 0 }) })}` : ''}
                            </p>
                          </li>
                        );
                      })}
                    </ul>
                  ) : (
                    <EmptyState title={t('research.fichaDoctrineEmpty', { ticker })} />
                );
              }}
              onError={() => <SectionLoadError locale={locale} title={t('research.fichaDoctrineTitle', { ticker })} />}
            />
          </Suspense>
        </Panel>
        <details className="rounded-lg border border-gray-800 bg-surface-1 p-4" data-testid="add-source" id="anadir-fuente">
          <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-teal-300">{t('research.fichaAddSource')}</summary>
          <div className="mt-4">
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
          <Panel title={t('research.fichaUploadPrimarySource')}><MutationForm aria-label={t('research.fichaUploadFormAria')} action={importResearchDocumentFile} className="grid grid-cols-1 gap-3" successMessage={t('research.fichaDocUploaded')}><input type="hidden" name="ticker" value={ticker} /><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.fichaDocTitlePh')}<Input className="min-h-11" name="title" placeholder={t('research.fichaDocTitlePh')} required /></label><FileUploadInput name="file" required /><Button type="submit">{t('research.fichaUpload')}</Button></MutationForm></Panel>
          <Panel title={t('research.fichaImportFromUrl')}><MutationForm aria-label={t('research.fichaImportUrlFormAria')} action={importResearchDocumentUrl} className="grid grid-cols-1 gap-3" successMessage={t('research.fichaDocImported')}><input type="hidden" name="ticker" value={ticker} /><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.fichaDocTitlePh')}<Input className="min-h-11" name="title" placeholder={t('research.fichaDocTitlePh')} required /></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.fichaDocUrlLabel')}<Input className="min-h-11" name="url" type="url" placeholder="https://..." required /></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.fichaDocSourceTypeLabel')}<select name="source_type" defaultValue="url" className="h-11 min-w-0 max-w-full rounded-md border border-gray-800 bg-black px-3 text-base text-gray-200 sm:text-sm"><option value="url">{t('research.sourcesPage.optUrl')}</option><option value="sec_filing">{t('research.sourcesPage.typeSecFiling')}</option><option value="investor_relations">{t('research.sourcesPage.typeCompanyIr')}</option><option value="earnings_call">{t('research.sourcesPage.typeEarningsCall')}</option><option value="manual_transcript">{t('research.sourcesPage.typeTranscript')}</option></select></label><Button type="submit">{t('research.fichaImport')}</Button></MutationForm></Panel>
        </div>
        <div className="mt-6"><Panel title={t('research.sourcesPage.pasteText')}><MutationForm aria-label={t('research.sourcesPage.pasteFormAria')} action={importResearchSource} className="grid grid-cols-1 gap-3" showSuccessInline resetOnSuccess successMessage={t('research.sourcesPage.importedSource')}><input type="hidden" name="ticker" value={ticker} /><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.sourcesPage.colTitle')}<Input className="min-h-11" name="title" placeholder={t('research.sourcesPage.titleExample')} required /></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.sourcesPage.sourceType')}<select id="manual-source-type" name="source_type" defaultValue="manual_upload" className="h-11 min-w-0 max-w-full rounded-md border border-gray-800 bg-black px-3 text-base text-gray-200 sm:text-sm"><option value="manual_upload">{t('research.sourcesPage.optUserText')}</option><option value="manual_transcript">{t('research.sourcesPage.typeTranscript')}</option><option value="company_ir">{t('research.sourcesPage.typeCompanyIr')}</option></select></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.sourcesPage.fPeriod')}<Input className="min-h-11" name="period" placeholder={t('research.sourcesPage.periodExample')} /></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.sourcesPage.fUrl')}<Input className="min-h-11" name="source_url" placeholder="https://..." /></label><label className="grid grid-cols-1 gap-1 text-sm text-gray-300">{t('research.sourcesPage.fText')}<Textarea className="min-h-[180px] border-gray-800 bg-black/30 text-gray-200 focus-visible:ring-teal-500" name="text" placeholder={t('research.sourcesPage.textPlaceholder')} required /></label><Button className="w-full sm:w-fit" type="submit">{t('research.sourcesPage.importSource')}</Button></MutationForm></Panel></div>
          </div>
        </details>
      </div>
    );
  };

  const buildSourcesSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    const fmt = await getFormat();
    const audits = await viewData('sources');
    // Cifra canónica de deuda neta para conciliar en lectura las
    // afirmaciones de deuda de la tesis (ronda A11, datos-coherencia):
    // «NVDA: deuda neta de −54,09 mil M USD (2026-01-25:FY)» frente a
    // −2,14 OFICIAL para el mismo cierre. Solo con estado OFICIAL y cifra
    // finita; si esta lectura falla, no hay conciliación, pero la sección
    // no cae por ello.
    let canonicalNetDebt: { value: number; unit: string; date: string | null } | null = null;
    try {
      const [settled] = await (sourcesDebtLeasesRead ?? []);
      const debtLeases = settled?.ok ? settled.value : null;
      if (debtLeases && debtLeases.status === 'OFICIAL' && typeof debtLeases.net_debt_ex_operating_leases === 'number' && Number.isFinite(debtLeases.net_debt_ex_operating_leases)) {
        canonicalNetDebt = { value: debtLeases.net_debt_ex_operating_leases, unit: debtLeases.unit, date: debtLeases.date ?? null };
      }
    } catch {
      canonicalNetDebt = null;
    }
    const visibleAudits = sortAuditsRecentFirst(audits).slice(0, 100);
    return (
      <Panel title={t('research.fichaSourceAudits')}>
        {audits.length ? (
          <div className="space-y-3">
            <SourceAuditBlockNotice audits={visibleAudits} locale={locale} />
            {audits.length > 100 ? <p className="text-xs text-gray-500">{t('research.fichaAuditsShown', { total: fmt.formatNumber(audits.length, { maximumFractionDigits: 0 }) })}</p> : null}
            {/* Solo la auditoría más reciente a la vista; el historial de
                versiones viejas queda plegado (era un muro de tarjetas casi
                idénticas que se leía como bug). El aviso «Falta conciliar
                SEC/FMP» solo se muestra en la última: en las anteriores se
                repetía una vez por versión (auditoría 5). */}
            {(() => {
              const ordered = visibleAudits;
              const renderAudit = (audit: (typeof ordered)[number], showReconciliation: boolean) => <div className="rounded-lg border border-gray-800 p-4" key={audit.id}><div className="flex flex-wrap gap-2"><Badge>{auditStatusLabel(audit.passed, locale)}</Badge><Badge variant="outline">{auditScoreText(audit.passed, audit.source_coverage_score, String, locale)}</Badge><Badge variant="outline">{audit.thesis_version != null ? t('research.fichaThesisVersionShort', { version: audit.thesis_version }) : t('research.fichaThesisVersionMissing')}</Badge></div><SourceAuditDetail audit={audit} ticker={ticker} locale={locale} showReconciliation={showReconciliation} canonicalNetDebt={canonicalNetDebt} /></div>;
              const previous = ordered.slice(1, 100);
              return <>
                {renderAudit(ordered[0], true)}
                {previous.length ? (
                  <details className="rounded-lg border border-gray-800 p-4">
                    <summary className="flex min-h-11 cursor-pointer items-center text-sm font-medium text-gray-400">{fmt.formatNumber(previous.length, { maximumFractionDigits: 0 })} {previous.length === 1 ? t('research.fichaAuditPreviousSingular') : t('research.fichaAuditPreviousPlural')} {t('research.fichaAuditsOldVersions')}</summary>
                    <div className="mt-3 space-y-3">{previous.map((audit) => renderAudit(audit, false))}</div>
                  </details>
                ) : null}
              </>;
            })()}
          </div>
        ) : (
          <EmptyState
            action={<EmptyLink href={`/research/${encodeURIComponent(ticker)}#tesis-actual`}>{t('research.fichaGenerateThesisForAudit')}</EmptyLink>}
            title={t('research.fichaNoSourceAudits')}
          />
        )}
      </Panel>
    );
  };

  const buildChatSection = async (): Promise<React.ReactNode> => {
    const t = await getT();
    return (
      <div className="space-y-6" id="chat-empresa" style={{ scrollMarginTop: '1rem' }}>
        <LegacyChatRedirect ticker={ticker} question={query.chat} />
        <Panel title={t('research.fichaAskBrain')}>
          {/* Sin chat propio: los atajos y el campo abren el Cerebro (panel
              global) con el ticker puesto, con su contexto de página e historial. */}
          <ChatIntentLinks ticker={ticker} />
          <BrainAskForm locale={locale} ticker={ticker} />
        </Panel>
      </div>
    );
  };

  // Secciones que eran subrutas propias hasta el 29-oct-2026.
  const buildTerminalSection = async (): Promise<React.ReactNode> => {
    const terminal = await viewData('terminal');
    if (!terminal) return <EmptyState title={t('research.fichaTerminalEmpty')} />;
    return <FinancialTerminalSection locale={locale} metrics={terminalQuery.metrics} periodicity={terminalQuery.periodicity} terminal={terminal} ticker={ticker} years={terminalQuery.years} />;
  };
  const buildCapitalSection = async (): Promise<React.ReactNode> => <ShareCapitalSection data={await viewData('capital')} locale={locale} ticker={ticker} />;
  const buildSupuestosSection = async (): Promise<React.ReactNode> => <DriverAssumptionsSection assumptions={await viewData('supuestos')} locale={locale} ticker={ticker} />;
  const buildDirectivaSection = async (): Promise<React.ReactNode> => {
    const dashboard = await viewData('directiva');
    if (!dashboard) return <EmptyState title={t('research.fichaDirectivaEmpty')} />;
    return <ManagementCredibilitySection dashboard={dashboard} locale={locale} ticker={ticker} />;
  };
  const buildLeccionesSection = async (): Promise<React.ReactNode> => <DecisionLessonsSection data={await viewData('lecciones')} locale={locale} ticker={ticker} />;

  type TabSection = { id?: string; title?: string; node: React.ReactNode };

  // Auditoría visual 2026-12-12: cada sección abre con una frase en lenguaje
  // llano que dice qué pregunta responde («Supuestos de drivers», «Foso» o
  // «Terminal financiero» no se explican solos a un usuario nuevo). La intro
  // vive junto al h2, visible en móvil y escritorio, nunca en un title= de
  // hover. Clave por id de sección; sin clave no se pinta nada.
  const SECTION_INTRO_KEYS: Record<string, TranslationKey> = {
    resumen: 'research.fichaSecIntro.resumen',
    'tesis-actual': 'research.fichaSecIntro.tesisActual',
    oportunidad: 'research.fichaSecIntro.oportunidad',
    comparables: 'research.fichaSecIntro.comparables',
    foso: 'research.fichaSecIntro.foso',
    'red-flags': 'research.fichaSecIntro.redFlags',
    valoracion: 'research.fichaSecIntro.valoracion',
    financieros: 'research.fichaSecIntro.financieros',
    terminal: 'research.fichaSecIntro.terminal',
    dilucion: 'research.fichaSecIntro.dilucion',
    modelo: 'research.fichaSecIntro.modelo',
    supuestos: 'research.fichaSecIntro.supuestos',
    eventos: 'research.fichaSecIntro.eventos',
    documentos: 'research.fichaSecIntro.documentos',
    noticias: 'research.fichaSecIntro.noticias',
    fuentes: 'research.fichaSecIntro.fuentes',
    cambios: 'research.fichaSecIntro.cambios',
    superinversores: 'research.fichaSecIntro.superinversores',
    insiders: 'research.fichaSecIntro.insiders',
    politicos: 'research.fichaSecIntro.politicos',
    cortos: 'research.fichaSecIntro.cortos',
    directiva: 'research.fichaSecIntro.directiva',
    incentivos: 'research.fichaSecIntro.incentivos',
    lecciones: 'research.fichaSecIntro.lecciones',
    chat: 'research.fichaSecIntro.chat',
  };

  // Las secciones que no encabezan su pestaña degradan a aviso inline con
  // reintento (nunca a vacío fingido ni a una pestaña entera caída); la de
  // entrada conserva el comportamiento de siempre.
  const optionalSection = async (id: string, title: string, build: () => Promise<React.ReactNode>): Promise<TabSection> => {
    const onError = (error: unknown) => {
      console.warn(`[research] ${ticker} · sección ${id} falló: ${error instanceof Error ? error.message : String(error)}`);
      // Sin retryHref-ancla: un enlace a la misma URL con #id no re-ejecuta
      // la lectura en servidor; ResearchRetryButton hace router.refresh().
      return <SectionLoadError locale={locale} title={title} />;
    };
    return { id, title, node: <DeferredResearchSection build={build} onError={onError} /> };
  };

  // Las tres pestañas y sus secciones, en el orden acordado (auditoría 5,
  // prioridad 9): Resumen (resumen + tesis + debate), Valoración y finanzas
  // (Valoración + Finanzas + modelo + supuestos) y Datos y fuentes (Fuentes
  // + Seguimiento). Las `?view=` antiguas (tesis/finanzas/seguimiento) las
  // redirige el middleware a su pestaña nueva (research-views.ts).
  let sections: TabSection[];
  if (activeView === 'overview') {
    sections = [
      await optionalSection('resumen', t('research.fichaSecResumen'), buildOverviewContent),
      await optionalSection('tesis-actual', t('research.fichaSecTesis'), buildThesisContent),
      await optionalSection('oportunidad', t('research.fichaSecOportunidad'), buildMarketOpportunitySection),
      await optionalSection('comparables', t('research.fichaSecComparables'), buildPeersSection),
      await optionalSection('foso', t('research.fichaSecFoso'), buildMoatSection),
      await optionalSection('red-flags', t('research.redFlags.title'), buildRedFlagsSection),
    ];
  } else if (activeView === 'valuation') {
    sections = [
      await optionalSection('valoracion', t('research.fichaSecValoracion'), buildValuationContent),
      // Finanzas es sección no de entrada: si su workspace falla, degrada
      // a aviso inline con reintento (optionalSection), nunca a una
      // pestaña entera caída ni a un vacío fingido.
      await optionalSection('financieros', t('research.fichaSecFinancieros'), buildFinancialsContent),
      // Jerarquía de decisión: el modelo y sus supuestos (de donde sale el
      // valor justo) van antes que la exploración del terminal y el detalle
      // de dilución, que son consulta a un toque, no la decisión.
      await optionalSection('modelo', t('research.fichaSecModelo'), buildModelSection),
      await optionalSection('supuestos', t('research.fichaSecSupuestos'), buildSupuestosSection),
      await optionalSection('dilucion', t('research.fichaSecDilucion'), buildCapitalSection),
      await optionalSection('terminal', t('research.fichaSecTerminal'), buildTerminalSection),
    ];
  } else {
    sections = [
      await optionalSection('eventos', t('research.fichaSecEventos'), async () => <CompanyEventsSources
        hub={await getCompanyEventsHub(ticker)}
        ticker={ticker}
        today={new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Madrid' }).format(new Date())}
        locale={locale}
      />),
      // Jerarquía de decisión: qué ha cambiado y las noticias van antes que
      // el archivo de documentos y el detalle de fuentes.
      await optionalSection('cambios', t('research.fichaSecCambios'), buildChangesContent),
      await optionalSection('noticias', t('research.fichaSecNoticias'), buildNoticiasSection),
      { id: 'documentos', title: t('research.fichaSecDocumentos'), node: <ResearchDocumentsSection locale={locale} title={t('research.fichaSecDocumentos')} build={buildDocumentsContent} /> },
      await optionalSection('fuentes', t('research.fichaSecFuentes'), buildSourcesSection),
      await optionalSection('superinversores', t('research.fichaSecSuperinversores'), buildHoldersSection),
      await optionalSection('insiders', t('research.insidersV2.title'), buildInsidersSection),
      await optionalSection('politicos', t('research.politicos.title'), buildPoliticosSection),
      await optionalSection('cortos', t('research.publicShorts.title', { ticker }), async () => <ShortsSummary ticker={ticker} />),
      await optionalSection('directiva', t('research.fichaSecDirectiva'), buildDirectivaSection),
      await optionalSection('incentivos', t('research.managementAlignment.title'), async () => <ManagementAlignmentSection data={await getManagementAlignment(ticker)} locale={locale} />),
      await optionalSection('lecciones', t('research.fichaSecLecciones'), buildLeccionesSection),
      await optionalSection('chat', t('research.fichaSecChat'), buildChatSection),
    ];
  }

  // Una consulta distinta monta límites limpios, sin heredar avisos anteriores.
  const sourcesBoundaryKey = activeView === 'sources' ? JSON.stringify([ticker, query]) : '';

  const recentChangeCount = snapshot.recent_changes?.length ?? 0;
  // F143: el distintivo de tenencia sale de la posicion viva del tenant
  // (snapshot.in_portfolio), no de companies.company_type, que es una
  // clase estatica fijada al alta de la ficha y queda desfasada en los
  // dos sentidos (AAPL en cartera decia "candidato de analisis"; SPCX,
  // sin posicion del tenant, "portfolio holding" - ademas en ingles por
  // el fallback de label()). Un company_type portfolio_holding sin
  // posicion viva se muestra como candidato de analisis.
  const holdingBadge = snapshot.in_portfolio
    ? t('research.fichaInPortfolio')
    : companyTypeLabel(company.company_type === 'portfolio_holding' ? 'research_candidate' : company.company_type, locale);

  return (
    <main id="content" tabIndex={-1} className="min-h-screen bg-surface-0 text-gray-100">
      {/* Llegar con ancla (#thesis-change-… desde Inicio, #diario-decisiones):
          el App Router no reintenta el scroll cuando el destino aún no existe
          (Suspense/datos async); este componente sí. */}
      <Suspense fallback={null}><ResearchHashScroll /></Suspense>
      <div className="mx-auto max-w-[1600px]">
        {/* Desde md las migas ya llevan a Research: la flecha solo queda en movil. */}
        <HistoryBackLink className="mb-1 inline-flex min-h-[44px] items-center text-sm text-gray-500 hover:text-gray-200 md:hidden" href="/research" sameDestinationOnly={false} historyChildren={<><ArrowLeft className="mr-2 h-4 w-4" />{t('research.fichaBackHistory')}</>}><ArrowLeft className="mr-2 h-4 w-4" />{t('research.fichaBackResearch')}</HistoryBackLink>
        {/* La barra de pestañas va FUERA del header (A21 escritorio): dentro,
            el sticky solo pegaría hasta el final del header; como hermana,
            pega bajo la cabecera durante toda la pestaña. El bloque de
            precio/novedades/analistas conserva borde y espaciados en el div
            siguiente, así que el orden visual no cambia. */}
        <header className="mb-2 flex flex-col gap-2 sm:mb-4 sm:gap-4">
          {/* flex-wrap + acciones a fila propia en <sm: con los 3 botones en la
              misma línea que el logo (shrink-0, ~200px) la columna del ticker se
              quedaba en ~66px a 375px y el h1 elidía hasta tickers de 4 letras
              («UB…», medido en prod con UBER/ASTS/BFIT.AS). En móvil las acciones
              bajan a una fila completa alineadas a la derecha. Si no caben sus
              objetivos táctiles y etiquetas, envuelven dentro de esa fila;
              ≥sm no cambia nada. */}
          <div className="flex flex-wrap items-start gap-x-3 gap-y-1 sm:gap-4">
            <CompanyLogo ticker={ticker} name={company.name || ticker} className="size-12 shrink-0 rounded-xl sm:size-14" />
            <div className="min-w-0 flex-1">
              <div className="flex min-w-0 flex-wrap items-center gap-2 sm:gap-3"><h1 className="min-w-0 truncate text-2xl font-bold sm:text-3xl">{ticker}</h1><span className="inline-flex items-center gap-2">{exchangeDisplayName(company.exchange) ? <Badge variant="outline">{exchangeDisplayName(company.exchange)}</Badge> : null}<Badge variant="outline">{company.currency}</Badge></span></div>
            </div>
            <div className="flex shrink-0 items-center max-sm:order-3 max-sm:min-w-0 max-sm:basis-full max-sm:flex-wrap max-sm:justify-end sm:-mr-2">
              <FollowButtonSlot symbol={ticker} company={company.name} membership={membership} />
              <Link href={`/research/${encodeURIComponent(ticker)}/foro`} prefetch={false}
                className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg px-2 text-sm text-teal-300 hover:bg-surface-2 sm:text-xs">
                <MessagesSquare aria-hidden className="size-4" />{t('nav.subroutes.foro')}
              </Link>
              {/* Ancla del comando ALERT del buscador (`ASTS ALERT` -> #alerta). */}
              <div id="alerta" className="scroll-mt-6"><QuickAlertButton compact ticker={ticker} currency={company.currency} /></div>
              <CompanyActionsMenu ticker={ticker} changeCount={recentChangeCount} />
            </div>
          </div>
          {/* Nombre y sector a todo el ancho en móvil: dentro de la columna del ticker
              (entre logo y 3 botones) quedaban en ~110px y partían en 3-4 líneas. En
              ≥sm se alinean con la columna del ticker (logo 56px + gap 16px). */}
          <div className="-mt-1 sm:pl-[72px]">
            {/* Identidad en una línea: nombre · sector · tenencia. La
                tenencia en fila propia sumaba una fila antes del precio. */}
            <p className="text-sm text-gray-400 sm:text-base">{company.name}{hasSectorIndustry(company.sector, company.industry) ? <> · {sectorIndustryLine(company.sector, company.industry, locale)}</> : null} <span className="inline-flex items-center gap-1 text-xs text-gray-500">· <Target aria-hidden className="h-3.5 w-3.5" />{holdingBadge}</span></p>
          </div>
        </header>
        <CompanyNavigation ticker={ticker} activeView={activeView} locale={locale} />
        <div className="mb-4 mt-2 flex flex-col gap-2 border-b border-gray-800 pb-4 sm:mb-6 sm:mt-4 sm:gap-4 sm:pb-6">
          <Suspense fallback={null}><ListingStaleBanner exchange={company.exchange} priceAsOf={headerPriceAsOfPromise} quote={headerQuotePromise} /></Suspense>
          {/* Ancla del comando GP del buscador (`ASTS GP` -> #grafico). */}
          {/* Jerarquía de la primera pantalla (<xl): identidad → pestañas →
              precio → decisión → OHLC/gráfico. Antes la decisión compacta
              (3 cifras apiladas) iba ANTES del precio y lo empujaba fuera
              del primer viewport; tras el gráfico quedaba a ~1.900 px. La
              ranura de CompanyHeaderQuote la deja entre precio y detalle.
              La tarjeta completa sigue en su panel de Resumen (xl). */}
          <Suspense fallback={<div id="grafico" className="scroll-mt-6"><CompanyHeaderQuoteSkeleton compact={activeView !== 'overview'} label={t('common.states.loading')} withDecision={activeView === 'overview' && Boolean(snapshot.latest_thesis)} /></div>}>
            <HeaderQuoteBlock
              compact={activeView !== 'overview'}
              market={marketPromise}
              quote={headerQuotePromise}
              decision={activeView === 'overview' ? (
                <Suspense fallback={null}>
                  <OverviewThesisMobileCard
                    read={overviewThesisPromise}
                    currency={company.currency}
                    locale={locale}
                    model={snapshot.model_summary}
                    ticker={ticker}
                    fairValue={canonicalFairValuePromise}
                    quote={headerQuotePromise}
                    quoteSymbol={decisionQuoteSymbol}
                  />
                </Suspense>
              ) : undefined}
            />
          </Suspense>
          <ChangesSinceVisit ticker={ticker} />
          {activeView === 'overview' ? <CompanyNovelties ticker={ticker} /> : null}
        </div>
        {sections.filter((section) => section.id && section.title).length > 1 ? (
          // Sumario local de la pestaña (anclas dentro de la página): nunca
          // otra barra global de menús.
          <nav aria-label={t('research.fichaOnThisPage')} className="mb-6 flex flex-wrap gap-x-4 gap-y-1 text-sm">
            {sections.filter((section) => section.id && section.title).map((section) => (
              <a className="inline-flex min-h-[44px] min-w-11 items-center text-gray-500 hover:text-teal-300 sm:min-h-0 sm:min-w-0" href={`#${section.id}`} key={section.id}>
                {section.title}
              </a>
            ))}
          </nav>
        ) : null}
        <div className="space-y-10">
          {/* DOM/render de la ficha (retest 15-dic): las secciones tras la
              primera difieren su render hasta acercarse al viewport
              (content-visibility); el contenido sigue en el DOM,
              buscable y enlazable por ancla, sin quitar ningún dato. */}
          {sections.map((section, index) => (section.id ? (
            // Sin aria-label: el h2 ya nombra la sección; un region con el
            // MISMO nombre hacía que cada título se anunciara dos veces en
            // el árbol de accesibilidad (QA 15-dic-2026: «Resumen de
            // decisión» repetido). Section sin nombre no es landmark.
            <section className={`scroll-mt-24 space-y-5 ${index > 0 ? '[content-visibility:auto] [contain-intrinsic-size:auto_800px]' : ''}`} id={section.id} key={section.id} tabIndex={-1}>
              {section.title ? <h2 className="flex items-center gap-1 text-lg font-semibold text-gray-100">{section.title}{section.id && SECTION_INTRO_KEYS[section.id] ? <InfoTip label={section.title}><p>{t(SECTION_INTRO_KEYS[section.id])}</p></InfoTip> : null}</h2> : null}
              {activeView === 'sources' && section.title ? (
                // Suspense cubre la espera y optionalSection la lectura. Este
                // límite cubre errores de render posteriores, sin borrar las
                // fuentes/documentos de las secciones hermanas.
                <ErrorBoundary
                  key={sourcesBoundaryKey}
                  fallback={<SectionLoadError locale={locale} reload title={section.title} />}
                >
                  {section.node}
                </ErrorBoundary>
              ) : section.node}
              {section.id === 'valoracion' ? (
                <>
                  {/* Analistas/historial/DCA viven DENTRO de la pestaña
                      Valoración, tras su sección: en la cabecera repetían
                      el bloque de valoración justo encima de las pestañas
                      y empujaban el contenido propio. La puerta sigue en
                      FichaHeaderAnalystBlocks + showAnalystBlocks. */}
                  <FichaHeaderAnalystBlocks
                    activeView={activeView}
                    analystTargets={<div className="scroll-mt-6" id="analistas"><MobileCollapse deferMount title={t('research.fichaAnalystTargetsTitle')}><DeferredAnalystTargets symbol={analystSymbol} currency={company.currency} initial={overviewAnalystsPromise ?? valuationAnalystsPromise} quote={headerQuotePromise} /></MobileCollapse></div>}
                    analystHistory={<div className="scroll-mt-6" id="historial-analistas"><MobileCollapse deferMount title={t('research.fichaAnalystHistoryTitle')}><DeferredAnalystHistory symbol={quoteSymbolFor({ exchange: company.exchange ?? undefined, currency: company.currency ?? undefined }, ticker) ?? ticker} quote={headerQuotePromise} /></MobileCollapse></div>}
                    dca={<MobileCollapse title={t('research.fichaDcaSignalsTitle')}><Suspense fallback={null}><DcaHitRatesSection ticker={ticker} /></Suspense></MobileCollapse>}
                  />
                </>
              ) : null}
            </section>
          ) : (
            <div key={`principal-${index}`}>{section.node}</div>
          )))}
        </div>
      </div>
    </main>
  );
}

