import type { TranslationKey } from '@/lib/i18n/t';

/**
 * Enums de estado que persiste el backend y que la ficha (/research/[ticker])
 * pinta como etiquetas: clave del enum → clave i18n de research.labels.*.
 * Los ratings y los estados compartidos con el memo (blocked,
 * insufficient_data, quema_de_caja) viven en RATING_KEYS (rating-keys.ts);
 * label() de la ficha consulta primero este mapa y luego aquel.
 */
export const FICHA_STATUS_KEYS: Record<string, TranslationKey> = {
  final: 'research.labels.final',
  draft: 'research.labels.draft',
  review: 'research.labels.review',
  approved: 'research.labels.approved',
  published: 'research.labels.published',
  rejected: 'research.labels.rejected',
  changes_requested: 'research.labels.changesRequested',
  'changes requested': 'research.labels.changesRequested',
  draft_failed_audit: 'research.labels.draftFailedAudit',
  superseded: 'research.labels.superseded',
  stale: 'research.labels.stale',
  proposed: 'research.labels.proposed',
  unknown: 'research.labels.unknown',
  low: 'research.labels.low',
  medium: 'research.labels.medium',
  high: 'research.labels.high',
  supported: 'research.labels.supported',
  refuted: 'research.labels.refuted',
  open: 'research.labels.open',
  available: 'research.labels.available',
  ok: 'research.labels.available',
  unavailable: 'research.labels.unavailable',
  partial: 'research.labels.partial',
  missing: 'research.labels.missing',
  positive: 'research.labels.positive',
  negative: 'research.labels.negative',
  neutral: 'research.labels.neutral',
  mixed: 'research.labels.mixed',
  up: 'research.labels.up',
  down: 'research.labels.down',
  operating_company: 'research.labels.operatingCompany',
  research_candidate: 'research.labels.researchCandidate',
  fund: 'research.labels.fund',
  etf: 'research.labels.etf',
  trust: 'research.labels.trust',
  rising: 'research.labels.rising',
  falling: 'research.labels.falling',
  stable: 'research.labels.stable',
};
