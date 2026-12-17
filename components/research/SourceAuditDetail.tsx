import Link from 'next/link';
import { auditFixLabel } from '@/lib/audit-status-copy';
import { formatGeneratedDate } from '@/lib/format';
import type { Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import type { ResearchSourceAudit } from '@/lib/actions/research.actions';
import { formatResearchMetric } from '@/lib/research/metric-value';

const MAX_ITEMS = 5;

const RECONCILIATION_CLAIM_RE = /^SEC\/FMP reconciliation missing for reported financial facts\.?$/i;

/**
 * Cifra canónica de deuda neta (GET /api/companies/{ticker}/debt-leases,
 * estado OFICIAL). `value` viene en unidades crudas de la divisa `unit`
 * (p. ej. -2140000000 USD), NO escalado: la afirmación de la tesis sí va
 * escalada («−2,14 mil M USD»). Comparar sin escalar marcaba descuadre
 * siempre, incluso cuando ambas cifras coincidían (A14, datos-coherencia).
 */
export type CanonicalNetDebt = { value: number; unit: string; date: string | null };

/** Afirmación de deuda neta de la tesis: «NVDA: deuda neta de −54,09 mil M USD (2026-01-25:FY)». */
const NET_DEBT_CLAIM_RE = /^([A-Z0-9.]+): deuda neta de ([−–-]?\d[\d\s.,]*)\s+(.+?)\s*\((\d{4}-\d{2}-\d{2}):FY\)$/;

/** Escalas que emite el backend al redactar la afirmación (fact_chunk_service / number_format). */
const CLAIM_SCALES: ReadonlyArray<[RegExp, number]> = [
  [/^mil M ([A-Z]{3})$/, 1e9],
  [/^M ([A-Z]{3})$/, 1e6],
  [/^B ([A-Z]{3})$/, 1e12],
  [/^([A-Z]{3})$/, 1],
];

function parseNetDebtClaim(claim: string): { ticker: string; value: number; currency: string; scale: number; date: string } | null {
  const match = NET_DEBT_CLAIM_RE.exec(claim.trim());
  if (!match) return null;
  const raw = match[2].replace(/[−–]/g, '-').replace(/\s/g, '');
  // Formato español de la plantilla: «−54,09» (coma decimal, punto de miles).
  const normalized = raw.includes(',') ? raw.replace(/\./g, '').replace(',', '.') : raw;
  const scaled = Number(normalized);
  if (!Number.isFinite(scaled)) return null;
  // Sin escala reconocida no se compara: adivinarla inventaría el descuadre.
  for (const [pattern, scale] of CLAIM_SCALES) {
    const unit = pattern.exec(match[3].trim());
    if (unit) return { ticker: match[1], value: scaled * scale, currency: unit[1], scale, date: match[4] };
  }
  return null;
}

/**
 * Conciliación en lectura (rondas A11+A13, datos-coherencia): la afirmación
 * de deuda neta de la tesis se compara con la cifra canónica OFICIAL.
 * Mismo cierre y cifras distintas: aviso de descuadre. Cierre distinto:
 * la afirmación de un cierre ANTERIOR se suprime —la canónica posterior,
 * con su fecha visible, está en Finanzas— y la de un cierre POSTERIOR a la
 * canónica avisa con las dos fechas («afirmación de otro cierre»): la
 * canónica vigente puede ir por detrás de la tesis. Sin canónica, sin fecha
 * o con cifras que coinciden, no hay nada que decir. Nunca dos cifras de
 * deuda neta sin fecha en la misma vista: cada aviso lleva ambas fechas.
 * No se afirma la causa de la diferencia (otra definición del hecho
 * persistido): solo que difiere y sigue sin verificar.
 */
export type NetDebtMismatchKind = 'same-close' | 'other-close';

export type NetDebtMismatch = {
  kind: NetDebtMismatchKind;
  claim: string;
  claimValue: number;
  claimDate: string;
  canonicalValue: number;
  unit: string;
  /** Fecha canónica (cierre OFICIAL vigente). */
  date: string;
  canonicalDate: string;
};

export function netDebtMismatch(
  claim: string,
  canonical: CanonicalNetDebt | null | undefined,
): NetDebtMismatch | null {
  if (!canonical || !Number.isFinite(canonical.value) || !canonical.date) return null;
  const parsed = parseNetDebtClaim(claim);
  if (!parsed) return null;
  // Divisas distintas no se comparan sin tipo de cambio (nunca se mezclan).
  if (parsed.currency !== canonical.unit.trim().toUpperCase()) return null;
  // La afirmación se redacta con 2 decimales de su escala («−2,14 mil M»):
  // coincide si la canónica redondea a esa misma cifra (media unidad del
  // último decimal redactado: 0,005 × escala).
  if (Math.abs(parsed.value - canonical.value) <= 0.005 * parsed.scale + 0.01) return null;
  if (parsed.date === canonical.date) {
    return { kind: 'same-close', claim, claimValue: parsed.value, claimDate: parsed.date, canonicalValue: canonical.value, unit: canonical.unit, date: canonical.date, canonicalDate: canonical.date };
  }
  // Las fechas ISO (AAAA-MM-DD) se comparan como texto.
  if (parsed.date < canonical.date) return null;
  return { kind: 'other-close', claim, claimValue: parsed.value, claimDate: parsed.date, canonicalValue: canonical.value, unit: canonical.unit, date: canonical.date, canonicalDate: canonical.date };
}

const WEAK_CLAIM_ES: ReadonlyArray<[RegExp, string]> = [
  [RECONCILIATION_CLAIM_RE, 'Falta conciliar con SEC/FMP las cifras financieras reportadas.'],
];

export function weakClaimEs(text: string): string {
  for (const [pattern, es] of WEAK_CLAIM_ES) if (pattern.test(text.trim())) return es;
  return text;
}

/** Igual que weakClaimEs, pero con el texto del idioma elegido. */
function weakClaimLabel(text: string, t: TranslateFn): string {
  return RECONCILIATION_CLAIM_RE.test(text.trim()) ? t('research.auditDetail.reconciliationMissing') : text;
}

function ClaimList({ title, items, t }: { title: string; items: string[]; t: TranslateFn }) {
  if (!items.length) return null;
  return (
    <div className="mt-3">
      <div className="text-xs font-semibold uppercase text-gray-500">{title} ({items.length})</div>
      <ul className="mt-1 space-y-1 text-sm text-gray-300">
        {items.slice(0, MAX_ITEMS).map((item) => <li key={item}>{item}</li>)}
      </ul>
      {items.length > MAX_ITEMS ? <p className="mt-1 text-xs text-gray-500">{t('research.auditDetail.moreItems', { count: items.length - MAX_ITEMS })}</p> : null}
    </div>
  );
}

export function SourceAuditDetail({ audit, ticker, locale = 'es', showReconciliation = true, canonicalNetDebt = null }: { audit: ResearchSourceAudit; ticker: string; locale?: Locale; showReconciliation?: boolean; canonicalNetDebt?: CanonicalNetDebt | null }) {
  const t = createTranslator(locale);
  const date = formatGeneratedDate(audit.created_at, undefined, locale);
  const { thesis_version_id: id, thesis_version: version } = audit;
  const canOpen = audit.thesis_published === true
    && id != null && Number.isInteger(id) && id > 0 && id <= 2_147_483_647
    && version != null && Number.isInteger(version) && version > 0 && version <= 2_147_483_647;
  const hasReason = audit.required_fixes.length + audit.unsupported_claims.length + audit.data_conflicts.length > 0;
  // Conciliación de deuda neta en lectura (rondas A11+A13): cada afirmación
  // de deuda neta sin fuente se compara con la canónica OFICIAL; si es de
  // otro cierre posterior a la canónica, avisa con las dos fechas. La de un
  // cierre anterior se suprime: la canónica posterior con su fecha visible
  // está en Finanzas.
  const netDebtMismatches = canonicalNetDebt
    ? [...new Set([...audit.unsupported_claims, ...audit.data_conflicts])]
        .map((claim) => netDebtMismatch(claim, canonicalNetDebt))
        .filter((mismatch): mismatch is NonNullable<typeof mismatch> => mismatch !== null)
    : [];
  // La conciliación ausente es UN aviso, no uno por versión: en el historial
  // plegado se oculta (showReconciliation=false) y solo se muestra en la
  // última auditoría (auditoría 5). Las débiles visibles mandan sobre el
  // motivo de bloqueo: si lo único débil era la conciliación oculta, no se
  // finge un «motivo no registrado».
  const reconciliationClaims = audit.weak_claims.filter((claim) => RECONCILIATION_CLAIM_RE.test(claim.trim()));
  const otherWeakClaims = audit.weak_claims.filter((claim) => !RECONCILIATION_CLAIM_RE.test(claim.trim()));
  const visibleWeak = showReconciliation ? audit.weak_claims : otherWeakClaims;
  const onlyWeak = !audit.passed && !hasReason && visibleWeak.length > 0;
  return (
    <>
      <p className="mt-3 text-xs text-gray-500">
        {date ? `${date} · ` : ''}
        {canOpen ? (
          <Link className="relative whitespace-nowrap text-teal-300 underline underline-offset-2 before:absolute before:-inset-x-2 before:-inset-y-4 before:content-[''] hover:text-teal-200"
            prefetch={false} href={`/research/${encodeURIComponent(ticker)}/tesis?versionId=${id}&version=${version}`}>
            {t('research.auditDetail.viewThesis')} v{version}
          </Link>
        ) : version != null && Number.isInteger(version) && version > 0 ? (
          // La auditoría es de una versión no publicada (final/borrador/
          // sustituida): decir «Tesis no disponible» era falso habiendo
          // tesis y fuentes. Se nombra la versión auditada, sin enlazar
          // a otra versión como si fuera esta.
          <span>{t('research.auditDetail.versionNotPublished', { version })}</span>
        ) : (
          <span>{t('research.auditDetail.versionUnknown')}</span>
        )}
      </p>
      {audit.required_fixes.length ? <p className="mt-3 text-sm text-gray-400">{audit.required_fixes.map((fix) => auditFixLabel(fix, locale)).join(' · ')}</p> : null}
      {onlyWeak ? <p className="mt-3 text-sm text-gray-400">{t('research.auditDetail.blockedWeakOnly')}</p> : null}
      {!audit.passed && !hasReason && !onlyWeak && audit.weak_claims.length === 0 ? <p className="mt-3 text-sm text-gray-400">{t('research.auditDetail.blockedNoReason')}</p> : null}
      <ClaimList t={t} title={t('research.auditDetail.unsupportedClaims')} items={audit.unsupported_claims} />
      <ClaimList t={t} title={t('research.auditDetail.dataConflicts')} items={audit.data_conflicts} />
      {netDebtMismatches.map((mismatch) => {
        // Misma escala que Finanzas (DebtLeasesPanel): la canónica cruda
        // -2140000000 USD se lee «-2,14 mil M US$», no el entero sin escalar.
        const canonicalText = formatResearchMetric(mismatch.canonicalValue, mismatch.unit, locale);
        const canonicalDate = formatGeneratedDate(mismatch.canonicalDate, undefined, locale) ?? mismatch.canonicalDate;
        return (
          <p key={mismatch.claim} role="status" className="mt-3 rounded-lg border border-gray-700/60 bg-gray-800/20 p-3 text-xs text-gray-300">
            {mismatch.kind === 'other-close'
              ? t('research.auditDetail.netDebtOtherClose', {
                  claim: mismatch.claim,
                  claimDate: formatGeneratedDate(mismatch.claimDate, undefined, locale) ?? mismatch.claimDate,
                  canonical: canonicalText,
                  canonicalDate,
                })
              : t('research.auditDetail.netDebtMismatch', {
                  claim: mismatch.claim,
                  canonical: canonicalText,
                  date: canonicalDate,
                })}
          </p>
        );
      })}
      {/* La conciliación ausente NO es una afirmación de baja confianza, aunque
          el backend la devuelva en weak_claims: con su propio título el -5 de la
          puntuación se puede explicar con lo que se muestra. */}
      <ClaimList t={t} title={t('research.auditDetail.lowConfidence')} items={otherWeakClaims.map((claim) => weakClaimLabel(claim, t))} />
      {showReconciliation ? <ClaimList t={t} title={t('research.auditDetail.reconciliation')} items={reconciliationClaims.map((claim) => weakClaimLabel(claim, t))} /> : null}
    </>
  );
}
