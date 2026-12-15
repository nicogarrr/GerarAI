import type { ResearchClaimEvidence } from '@/lib/actions/research.actions';
import type { Locale } from '@/lib/i18n/locale';
import type { TranslateFn } from '@/lib/i18n/translate';
import type { TranslationKey } from '@/lib/i18n/t';
import { formatDate, formatPercent, naFor } from '@/lib/format';
import { VersionEvidenceJump } from '@/components/research/VersionEvidenceJump';
import { etiquetaTierFuente } from '@/lib/labels';
import { auditClaimEvidence, traceEvidence, type TraceField } from '@/lib/research/evidence-audit';
import { normalizedClaimText } from '@/lib/research/claim-groups';

const MAX_ITEMS = 5;

/**
 * F249: source_url se persiste tal cual en varios caminos de ingesta, así que
 * no basta con que sea truthy: solo se enlaza una URL absoluta http(s) con
 * hostname. Cualquier otra cosa (javascript:, data:, relativa, malformada) se
 * queda como texto plano.
 */
export function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    if ((url.protocol === 'https:' || url.protocol === 'http:') && url.hostname) {
      return url.toString();
    }
  } catch {
    // malformada: texto plano
  }
  return null;
}

// The relation is persisted, not inferred from a claim's aggregate status or from sentiment.
const RELATIONS = {
  contradicts: 'research.claimProof.contradicts',
  supersedes: 'research.claimProof.supersedes',
  uncertain: 'research.claimProof.uncertain',
  context: 'research.claimProof.context',
  supports: 'research.claimProof.supports',
} as const;

/**
 * La misma prueba repetida (misma cita/resumen, documento o URL, periodo y
 * relación) cuenta una vez: NVDA enseñaba la misma afirmación/evidencia
 * varias veces y el conteo parecía más respaldo del que hay. Una cita que
 * apoya y la misma que contradice no se fusionan: la relación manda.
 */
export function dedupeEvidence(evidence: ResearchClaimEvidence[]): ResearchClaimEvidence[] {
  const seen = new Set<string>();
  const out: ResearchClaimEvidence[] = [];
  for (const item of evidence) {
    const key = [
      item.claim_id,
      item.evidence_type,
      normalizedClaimText(item.quote ?? item.summary),
      item.document_id ?? normalizedClaimText(item.source_url),
      normalizedClaimText(item.period),
      normalizedClaimText(item.document_published_at),
    ].join(':');
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}

function priority(item: ResearchClaimEvidence) {
  const rank = Object.keys(RELATIONS).indexOf(item.evidence_type);
  return rank === -1 ? 5 : rank;
}

type ClaimRef = { id: number; company_id: number | null; thesis_version_id: number | null; evidence: ResearchClaimEvidence[] };
type Version = { id: number; version: number };
type Group<T extends ClaimRef = ClaimRef> = { key: string; label: string; claims: T[] };

/** Review opposing evidence before pagination, without crossing claim or company boundaries. */
export function reviewVersionGroup<T extends ClaimRef>(group: Group<T>, companyId: number, history: Version[], t: TranslateFn) {
  const claims = group.claims.filter(claim => claim.company_id === companyId).map(claim => ({
    ...claim, evidence: dedupeEvidence(claim.evidence.filter(item => item.claim_id === claim.id)),
  }));
  const version = history.find(entry => entry.id === claims[0]?.thesis_version_id);
  const label = version ? t('research.claimGroups.version', { version: version.version }) : group.label;
  const rank = (claim: ClaimRef) => claim.evidence.reduce((min, item) => Math.min(min, priority(item)), 6);
  return { ...group, version, label, claims: claims.sort((a, b) => rank(a) - rank(b)) };
}

type Review = Group & { version?: Version };

export function VersionProofLinks({ versions, groups, ticker, t }: {
  versions: Version[]; groups: Review[]; ticker: string; t: TranslateFn;
}) {
  return (
    <div className="flex flex-wrap gap-x-4">
      {versions.map(version => {
        const matching = groups.find(row => row.version?.id === version.id);
        const evidence = matching?.claims.flatMap(claim => claim.evidence);
        return evidence?.length ? (
          <VersionEvidenceJump versionId={version.id} key={version.id}>
            {t('research.claimProof.review', { ticker, version: version.version })}
            <AgainstCount evidence={evidence} t={t} />
          </VersionEvidenceJump>
        ) : null;
      })}
    </div>
  );
}

export function VersionProofHeading({ group, ticker, t }: { group: Review; ticker: string; t: TranslateFn }) {
  const evidence = group.claims.flatMap(claim => claim.evidence);
  return (
    <>
      <summary id={group.version ? `thesis-claims-${group.version.id}` : undefined}
        className="min-h-11 scroll-mt-24 cursor-pointer py-2 text-sm font-semibold text-gray-300">
        {group.claims.length === 1 ? t('research.claimProof.claimsOne', { label: group.label })
          : t('research.fichaGroupClaims', { label: group.label, count: group.claims.length })}
        <AgainstCount evidence={evidence} t={t} />
      </summary>
      {group.version && evidence.length > 0 ? (
        <VersionEvidenceJump versionId={group.version.id} back>
          {t('research.claimProof.back', { ticker, version: group.version.version })}
        </VersionEvidenceJump>
      ) : null}
    </>
  );
}

function AgainstCount({ evidence, t }: { evidence: ResearchClaimEvidence[]; t: TranslateFn }) {
  const count = dedupeEvidence(evidence).filter(row => row.evidence_type === 'contradicts').length;
  return count ? <span className="ml-2 text-gray-400">{t('research.claimProof.against', { count })}</span> : null;
}

type Props = { evidence: ResearchClaimEvidence[]; locale: Locale; t: TranslateFn };

function Source({ item, locale, t }: Omit<Props, 'evidence'> & { item: ResearchClaimEvidence }) {
  const url = safeHttpUrl(item.source_url);
  const relation = Object.hasOwn(RELATIONS, item.evidence_type)
    ? RELATIONS[item.evidence_type as keyof typeof RELATIONS] : 'research.claimProof.unknown';
  const quote = item.quote?.trim();
  return (
    <div className="min-w-0 space-y-1 break-words border-t border-gray-800 py-3 text-sm text-gray-300 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <strong className={item.evidence_type === 'contradicts' ? 'text-gray-400' : 'text-gray-100'}>{t(relation)}</strong>
        <span>{etiquetaTierFuente(item.source_tier, locale)}</span>
        <span>{t('common.labels.confidence')}: {formatPercent(item.confidence, { digits: 0 }, naFor(locale), locale)}</span>
        <span>{t('research.claimProof.recorded', { date: formatDate(item.created_at, undefined, undefined, locale) })}</span>
      </div>
      {quote ? (
        <blockquote className="whitespace-pre-wrap border-l-2 border-gray-600 pl-3 leading-6 text-gray-100">{item.quote}</blockquote>
      ) : <p className="text-gray-400">{t('research.claimProof.noQuote')}</p>}
      {item.summary?.trim() && item.summary.trim() !== quote ? (
        <p><span className="text-gray-400">{t('research.claimProof.summary')}: </span><span>{item.summary}</span></p>
      ) : null}
      <p className="text-xs text-gray-400">
        {t('research.claimProof.document')} <span>{item.document_title?.trim() || (item.document_id != null ? `#${item.document_id}` : naFor(locale))}</span>
        {item.document_chunk_id != null ? <> · {t('research.claimProof.chunk', { id: item.document_chunk_id })}</> : null}
        {item.document_published_at ? <> · {t('research.claimProof.documentDate', { date: formatDate(item.document_published_at, undefined, undefined, locale) })}</> : null}
        {item.period?.trim() ? <> · {t('research.claimProof.period', { period: item.period.trim() })}</> : null}
        {item.currency?.trim() ? <> · {item.currency.trim().toUpperCase()}</> : null}
      </p>
      <TraceMissing item={item} t={t} />
      {url ? (
        <a className="inline-flex min-h-11 items-center text-teal-300 underline underline-offset-4" href={url}
          rel="noopener noreferrer" target="_blank">{url}</a>
      ) : null}
    </div>
  );
}

const TRACE_LABELS: Record<TraceField, TranslationKey> = {
  documento: 'research.claimProof.traceDocumento',
  fecha_documento: 'research.claimProof.traceFechaDocumento',
  periodo: 'research.claimProof.tracePeriodo',
  divisa: 'research.claimProof.traceDivisa',
  fuente: 'research.claimProof.traceFuente',
  cita: 'research.claimProof.traceCita',
};

/** Fail-closed: lo no registrado se declara; no se infiere de la cita. */
function TraceMissing({ item, t }: { item: ResearchClaimEvidence; t: TranslateFn }) {
  const { missing } = traceEvidence(item);
  if (!missing.length) return null;
  const fields = missing.map((field) => t(TRACE_LABELS[field])).join(', ');
  return <p className="text-xs text-gray-400/80">{t('research.claimProof.traceMissing', { fields })}</p>;
}

export function ClaimEvidenceList({ evidence: rawEvidence, locale, t }: Props) {
  const evidence = dedupeEvidence(rawEvidence);
  if (!evidence.length) return null;
  const ordered = [...evidence].sort((a, b) => priority(a) - priority(b));
  const audit = auditClaimEvidence(evidence);
  return (
    <details className="mt-3 rounded-lg border border-gray-800 p-3">
      <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold text-gray-300">
        <span>{evidence.length === 1 ? t('research.claimProof.one') : t('research.fichaEvidenceCount', { count: evidence.length })}</span>
        <AgainstCount evidence={evidence} t={t} />
        {audit.verdict === 'contradicha' || audit.verdict === 'contestada' ? (
          <span className="ml-2 text-gray-400">
            {t(audit.verdict === 'contradicha' ? 'research.claimProof.verdictContradicha' : 'research.claimProof.verdictContestada')}
          </span>
        ) : null}
      </summary>
      <ul className="mt-2">
        {ordered.slice(0, MAX_ITEMS).map(item => (
          <li key={item.id}><Source item={item} locale={locale} t={t} /></li>
        ))}
      </ul>
      {ordered.length > MAX_ITEMS ? (
        <details>
          <summary className="min-h-11 cursor-pointer py-2 text-sm text-teal-300">
            {t('research.auditDetail.moreItems', { count: ordered.length - MAX_ITEMS })}
          </summary>
          {ordered.slice(MAX_ITEMS).map(item => (
            <article key={item.id}><Source item={item} locale={locale} t={t} /></article>
          ))}
        </details>
      ) : null}
    </details>
  );
}
