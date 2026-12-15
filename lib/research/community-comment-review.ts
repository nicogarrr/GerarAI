import type { components } from '@/lib/research/openapi.generated';

export type ReportReason = components['schemas']['CommunityCommentReportIn']['reason'];
export type ReviewAction = components['schemas']['CommunityCommentModerationIn']['action'];
export type ReviewPage = components['schemas']['CommunityCommentReviewOut'];
export type ReviewState = 'pending' | 'removed';

export const REPORT_KEYS = {
  spam: 'reasonSpam',
  abuso: 'reasonAbuse',
  datos_falsos: 'reasonFalseData',
  datos_personales: 'reasonPersonalData',
  promesa: 'reasonReturnPromise',
  otro: 'reasonOther',
} as const satisfies Record<ReportReason, string>;

export const REPORT_REASONS = Object.keys(REPORT_KEYS) as ReportReason[];
