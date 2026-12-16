import { ShieldCheck } from 'lucide-react';

import { formatGeneratedDate } from '@/lib/format';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import { createTranslator, type TranslateFn } from '@/lib/i18n/translate';
import {
    extractLeanSeal,
    extractRivalAssumptions,
    shortHash,
    sealMatchesThesis,
    type LeanSeal,
    type RivalAssumptionSet,
} from '@/lib/research/lean-seal';

/**
 * El servidor guarda etiquetas históricas. El alcance se explica aquí
 * según la versión del fichero, nunca se presenta la tesis como verdadera.
 */
export function LeanSealBadge({
    thesis,
    seal: sealProp,
    locale = DEFAULT_LOCALE,
    t: tProp,
}: {
    /** Payload de tesis completo; el sello se extrae de forma defensiva. */
    thesis?: unknown;
    seal?: LeanSeal | null;
    locale?: Locale;
    t?: TranslateFn;
}) {
    const seal = sealProp ?? extractLeanSeal(thesis);
    if (!seal || !sealMatchesThesis(seal, thesis)) return null;
    const t = tProp ?? createTranslator(locale);
    const label = t('research.leanSeal.title');
    const date = seal.verifiedAt ? formatGeneratedDate(seal.verifiedAt, undefined, locale) : null;
    return (
        <div
            data-testid="lean-seal"
            role="note"
            aria-label={label}
            className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-teal-900/60 bg-teal-950/20 px-3 py-2 text-sm leading-6 text-teal-100"
        >
            <span className="inline-flex min-w-0 items-center gap-1.5 font-medium">
                <ShieldCheck aria-hidden="true" className="h-4 w-4 shrink-0" />
                <span className="min-w-0">{label}</span>
            </span>
            <span className="text-xs text-teal-200/80">
                {t('research.leanSeal.hash')}{' '}
                <code title={seal.sha256} className="break-all tabular-nums">
                    {shortHash(seal.sha256)}…
                </code>
            </span>
            {seal.version !== null ? (
                <span className="text-xs tabular-nums text-teal-200/80">v{seal.version}</span>
            ) : null}
            {date && seal.verifiedAt ? (
                <time dateTime={seal.verifiedAt} className="text-xs tabular-nums text-teal-200/80">
                    {t('research.leanSeal.verifiedAt', { date })}
                </time>
            ) : null}
            {seal.proofUrl ? (
                <a
                    href={seal.proofUrl}
                    {...(seal.proofUrl.startsWith('http')
                        ? { target: '_blank', rel: 'noopener noreferrer' }
                        : {})}
                    className="inline-flex min-h-11 items-center text-xs font-medium text-teal-200 underline underline-offset-2 hover:text-teal-100 sm:min-h-0"
                >
                    {t('research.leanSeal.proofLink')}
                </a>
            ) : null}
            <span className="w-full text-xs leading-5 text-teal-200/70">
                {seal.proofSchema === 3 ? t('research.leanSeal.recoveredNote') : seal.proofSchema === 2 ? t('research.leanSeal.note') : t('research.leanSeal.legacyNote')}
            </span>
        </div>
    );
}

/**
 * Disenso visible (Fase 3): conjuntos de supuestos rivales de cada experto,
 * cada uno con su propio sello o declarado «sin verificar». Nunca se mezclan
 * en silencio con los supuestos de la tesis publicada. Sin rivales en el
 * payload no se pinta nada.
 */
export function ExpertRivalAssumptions({
    payload,
    rivals: rivalsProp,
    locale = DEFAULT_LOCALE,
    t: tProp,
    expertName,
}: {
    payload?: unknown;
    rivals?: RivalAssumptionSet[];
    locale?: Locale;
    t?: TranslateFn;
    /** Nombre visible del experto (i18n) a partir de su clave; por defecto, la clave. */
    expertName?: (expert: string) => string;
}) {
    const rivals = rivalsProp ?? extractRivalAssumptions(payload);
    if (!rivals.length) return null;
    const t = tProp ?? createTranslator(locale);
    return (
        <div data-testid="expert-rival-assumptions" className="mt-6 text-sm leading-6 text-gray-300">
            <h3 className="font-semibold text-gray-100">{t('research.rivalAssumptions.title')}</h3>
            <p className="mt-1 text-xs leading-5 text-gray-400">{t('research.rivalAssumptions.note')}</p>
            <ul className="mt-2 space-y-2">
                {rivals.map((rival, index) => {
                    const label = t('research.leanSeal.title');
                    return (
                        <li
                            key={`${rival.expert}-${index}`}
                            data-testid={`expert-rival-${rival.expert}`}
                            className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border border-gray-800 bg-surface-1 px-3 py-2"
                        >
                            <span className="font-medium text-gray-100">
                                {expertName ? expertName(rival.expert) : rival.expert}
                            </span>
                            {rival.compiled && rival.sha256 ? (
                                <>
                                    <span className="inline-flex min-w-0 items-center gap-1.5 text-teal-200">
                                        <ShieldCheck aria-hidden="true" className="h-4 w-4 shrink-0" />
                                        <span className="min-w-0">{label}</span>
                                    </span>
                                    <span className="text-xs text-gray-400">
                                        {t('research.leanSeal.hash')}{' '}
                                        <code title={rival.sha256} className="break-all tabular-nums">
                                            {shortHash(rival.sha256)}…
                                        </code>
                                    </span>
                                </>
                            ) : (
                                <span className="text-gray-400">{t('research.rivalAssumptions.unverified')}</span>
                            )}
                        </li>
                    );
                })}
            </ul>
        </div>
    );
}
