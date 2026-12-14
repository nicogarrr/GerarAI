import type { TranslationKey } from '@/lib/i18n/t';

/**
 * Identificadores internos de fuentes y evidencia (tipos, niveles, tipos de
 * entidad y estados canónicos) → claves i18n de researchShared.sourceLabels.*.
 * Los textos viven en los diccionarios; los ids desconocidos se humanizan
 * (guiones bajos → espacios) en las funciones de source-display.ts.
 */
export const SOURCE_KEY_LABELS: Record<string, TranslationKey> = {
  financial_facts: 'researchShared.sourceLabels.source.financialFacts',
  primary_official: 'researchShared.sourceLabels.source.primaryOfficial',
  yahoo_finance_intraday: 'researchShared.sourceLabels.source.yahooFinanceIntraday',
  yahoo_finance: 'researchShared.sourceLabels.source.yahooFinance',
  yfinance: 'researchShared.sourceLabels.source.yfinance',
  yahoo_fundamentals: 'researchShared.sourceLabels.source.yahooFundamentals',
  'YAHOO_FUNDAMENTALS': 'researchShared.sourceLabels.source.YAHOO_FUNDAMENTALS',
  manual_upload: 'researchShared.sourceLabels.source.manualUpload',
  upload: 'researchShared.sourceLabels.source.upload',
  manual: 'researchShared.sourceLabels.source.manual',
  seed: 'researchShared.sourceLabels.source.seed',
  company_ir: 'researchShared.sourceLabels.source.companyIr',
  manual_transcript: 'researchShared.sourceLabels.source.manualTranscript',
  filing: 'researchShared.sourceLabels.source.filing',
  transcript: 'researchShared.sourceLabels.source.transcript',
  sec: 'researchShared.sourceLabels.source.sec',
  esef: 'researchShared.sourceLabels.source.esef',
  cnmv: 'researchShared.sourceLabels.source.cnmv',
  url: 'researchShared.sourceLabels.source.url',
  fmp: 'researchShared.sourceLabels.source.fmp',
  fmp_profile: 'researchShared.sourceLabels.source.fmpProfile',
  gdelt: 'researchShared.sourceLabels.source.gdelt',
  calculated_metric: 'researchShared.sourceLabels.source.calculatedMetric',
  ibkr_flex: 'researchShared.sourceLabels.source.ibkrFlex',
  market_refresh: 'researchShared.sourceLabels.source.marketRefresh',
  sec_filing: 'researchShared.sourceLabels.source.secFiling',
  investor_relations: 'researchShared.sourceLabels.source.investorRelations',
  earnings_call: 'researchShared.sourceLabels.source.earningsCall',
  sec_edgar: 'researchShared.sourceLabels.source.sec',
  yahoo: 'researchShared.sourceLabels.source.yahooFinance',
};

export const SOURCE_TIER_KEY_LABELS: Record<string, TranslationKey> = {
  tier_1_regulatory: 'researchShared.sourceLabels.tier.tier1Regulatory',
  tier_2_company: 'researchShared.sourceLabels.tier.tier2Company',
  tier_3_transcript: 'researchShared.sourceLabels.tier.tier3Transcript',
  tier_4_reputable_media: 'researchShared.sourceLabels.tier.tier4ReputableMedia',
  tier_5_data_provider: 'researchShared.sourceLabels.tier.tier5DataProvider',
  tier_6_bootstrap: 'researchShared.sourceLabels.tier.tier6Bootstrap',
  tier_7_user_input: 'researchShared.sourceLabels.tier.tier7UserInput',
  tier_unknown: 'researchShared.sourceLabels.tier.tierUnknown',
  primary: 'researchShared.sourceLabels.tier.primary',
  secondary: 'researchShared.sourceLabels.tier.secondary',
};

export const ENTITY_TYPE_KEY_LABELS: Record<string, TranslationKey> = {
  document_chunk: 'researchShared.sourceLabels.entityType.documentChunk',
  knowledge_chunk: 'researchShared.sourceLabels.entityType.knowledgeChunk',
  thesis_section: 'researchShared.sourceLabels.entityType.thesisSection',
  investment_case: 'researchShared.sourceLabels.entityType.investmentCase',
  investment_principle: 'researchShared.sourceLabels.entityType.investmentPrinciple',
  decision: 'researchShared.sourceLabels.entityType.decision',
  decision_lesson: 'researchShared.sourceLabels.entityType.decisionLesson',
  claim: 'researchShared.sourceLabels.entityType.claim',
  company_fact: 'researchShared.sourceLabels.entityType.companyFact',
  document: 'researchShared.sourceLabels.entityType.document',
  news: 'researchShared.sourceLabels.entityType.news',
};

export const EVIDENCE_STATUS_KEY_LABELS: Record<string, TranslationKey> = {
  active: 'researchShared.sourceLabels.evidenceStatus.active',
  approved: 'researchShared.sourceLabels.evidenceStatus.approved',
  verified: 'researchShared.sourceLabels.evidenceStatus.verified',
  draft: 'researchShared.sourceLabels.evidenceStatus.draft',
  proposed: 'researchShared.sourceLabels.evidenceStatus.proposed',
  rejected: 'researchShared.sourceLabels.evidenceStatus.rejected',
  superseded: 'researchShared.sourceLabels.evidenceStatus.superseded',
  archived: 'researchShared.sourceLabels.evidenceStatus.archived',
  deprecated: 'researchShared.sourceLabels.evidenceStatus.deprecated',
  published: 'researchShared.sourceLabels.evidenceStatus.published',
  pending_review: 'researchShared.sourceLabels.evidenceStatus.pendingReview',
};
