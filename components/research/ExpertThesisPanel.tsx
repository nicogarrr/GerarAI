import Link from 'next/link';
import ExpertTeamRunButton from '@/components/research/ExpertTeamRunButton';
import { InfoTip } from '@/components/ui/info-tip';
import { ExpertRivalAssumptions } from '@/components/research/LeanSealBadge';
import type { ExpertThesis } from '@/lib/actions/expert-thesis.actions';
import { isInternalSourcePath } from '@/lib/chat/citations';
import type { TranslateFn } from '@/lib/i18n/translate';
import { DEFAULT_LOCALE, type Locale } from '@/lib/i18n/locale';
import type { TranslationKey } from '@/lib/i18n/t';

const EXPERT_KEYS: Record<string, TranslationKey> = {
    fundamental: 'brain.expertTeam.experts.fundamental',
    valuation: 'brain.expertTeam.experts.valuation',
    risk: 'brain.expertTeam.experts.risk',
    news: 'brain.expertTeam.experts.news',
    tax: 'brain.expertTeam.experts.tax',
    portfolio: 'brain.expertTeam.experts.portfolio',
    library_rag: 'brain.expertTeam.experts.library_rag',
    red_team: 'brain.expertTeam.experts.red_team',
};

const STANCE_KEYS: Record<string, TranslationKey> = {
    positive: 'brain.expertTeam.stance.positive',
    bullish: 'brain.expertTeam.stance.positive',
    negative: 'brain.expertTeam.stance.negative',
    bearish: 'brain.expertTeam.stance.negative',
    neutral: 'brain.expertTeam.stance.neutral',
};

const CONFIDENCE_KEYS: Record<string, TranslationKey> = {
    high: 'brain.expertTeam.confidence.high',
    medium: 'brain.expertTeam.confidence.medium',
    low: 'brain.expertTeam.confidence.low',
};

const STATUS_KEYS: Record<string, TranslationKey> = {
    timeout: 'brain.expertTeam.thesis.statusTimeout',
    no_data: 'brain.expertTeam.thesis.statusNoData',
    error: 'brain.expertTeam.thesis.statusError',
};

function expertNames(experts: string[] | undefined, t: TranslateFn): string {
    return (experts ?? []).map((expert) => (EXPERT_KEYS[expert] ? t(EXPERT_KEYS[expert]) : expert)).join(' · ');
}

/** Solo http(s): un enlace de fuente nunca ejecuta nada en la página. */
function safeUrl(url: string | null | undefined): string | null {
    if (!url) return null;
    try {
        const parsed = new URL(url);
        return parsed.protocol === 'https:' || parsed.protocol === 'http:' ? parsed.href : null;
    } catch {
        return null;
    }
}

/**
 * Tesis guardada del equipo de expertos: una sección por experto con sus
 * afirmaciones (cada una con su [n]) y las fuentes numeradas, con enlace
 * cuando la fuente lo tiene (p. ej. el filing de la SEC, o la pantalla de
 * valoración / cartera de la propia app). Debajo, un
 * historial corto de corridas anteriores (la más reciente primero); con
 * `basePath`, cada una se abre entera (`?expertRun=N`, solo lectura).
 */
export function ExpertThesisPanel({
    thesis,
    t,
    formatDate,
    basePath,
    ticker,
    locale = DEFAULT_LOCALE,
}: {
    thesis: ExpertThesis | null;
    t: TranslateFn;
    formatDate?: (iso: string) => string;
    /** Ruta de la pantalla de la tesis; sin ella el historial no enlaza. */
    basePath?: string;
    /** Con ticker, el panel se pinta también sin corridas: estado vacío honesto + botón. */
    ticker?: string;
    locale?: Locale;
}) {
    if (!thesis || !thesis.sections?.length) {
        if (!ticker) return null;
        return (
            <section id="expert-thesis" data-testid="expert-thesis" aria-labelledby="expert-thesis-title" className="mt-12 border-t border-gray-800 pt-8">
                <h2 id="expert-thesis-title" className="text-2xl text-gray-50">{t('brain.expertTeam.thesis.title')}</h2>
                <p className="mt-2 text-sm leading-6 text-gray-400" data-testid="expert-thesis-empty">
                    {t('brain.expertTeam.thesis.empty')}
                </p>
                <ExpertTeamRunButton ticker={ticker} hasRun={false} />
            </section>
        );
    }
    const sources = thesis.sources ?? [];
    const known = new Set(sources.map((source) => source.n));
    const anchor = (n: number) => `expert-source-${thesis.run_id}-${n}`;
    const dateOf = (iso: string) => (formatDate ? formatDate(iso) : iso.slice(0, 10));
    return (
        <section id="expert-thesis" data-testid="expert-thesis" aria-labelledby="expert-thesis-title" className="mt-12 border-t border-gray-800 pt-8">
            <div className="flex items-center gap-1">
                <h2 id="expert-thesis-title" className="text-2xl text-gray-50">{t('brain.expertTeam.thesis.title')}</h2>
                {/* El aviso de investigación va tras la (i), no en letra
                    pequeña al pie de la sección. */}
                <InfoTip label={t('brain.expertTeam.thesis.title')}><p data-testid="expert-thesis-disclaimer">{t('brain.expertTeam.thesis.disclaimer')}</p></InfoTip>
            </div>
            {thesis.finished_at && formatDate ? (
                <p className="mt-1 text-xs text-gray-500">{t('brain.expertTeam.thesis.generatedAt', { date: formatDate(thesis.finished_at) })}</p>
            ) : null}
            {thesis.is_latest === false ? (
                <p data-testid="expert-thesis-older" className="mt-2 text-sm leading-6 text-gray-400">
                    {t('brain.expertTeam.thesis.olderRun', { date: thesis.finished_at ? dateOf(thesis.finished_at) : '—' })}
                    {basePath ? (
                        <>
                            {' '}
                            <Link href={`${basePath}#expert-thesis`} className="text-teal-300 underline underline-offset-2">
                                {t('brain.expertTeam.thesis.backToLatest')}
                            </Link>
                        </>
                    ) : null}
                </p>
            ) : null}
            <p className="mt-2 text-sm leading-6 text-gray-400">{t('brain.expertTeam.thesis.note')}</p>
            <div className="mt-6 space-y-6">
                {thesis.sections.map((section) => {
                    const name = EXPERT_KEYS[section.expert] ? t(EXPERT_KEYS[section.expert]) : section.expert;
                    const claims = section.claims ?? [];
                    return (
                        <div key={section.expert} data-testid={`expert-thesis-${section.expert}`}>
                            <h3 className="text-lg font-semibold text-gray-100">{name}</h3>
                            {claims.length > 0 ? (
                                <p className="mt-1 text-xs text-gray-400" data-testid={`expert-thesis-${section.expert}-meta`}>
                                    {t(STANCE_KEYS[section.stance ?? 'neutral'] ?? STANCE_KEYS.neutral)}
                                    {section.confidence && CONFIDENCE_KEYS[section.confidence]
                                        ? ` · ${t(CONFIDENCE_KEYS[section.confidence])}`
                                        : null}
                                    {typeof section.cited === 'number'
                                        ? ` · ${t('brain.expertTeam.sourced', { cited: section.cited, total: section.cited + (section.dropped ?? 0) })}`
                                        : null}
                                </p>
                            ) : null}
                            {claims.length === 0 ? (
                                <p className="mt-1 text-sm text-gray-500">
                                    {t(STATUS_KEYS[section.status ?? ''] ?? STATUS_KEYS.error)}
                                </p>
                            ) : (
                                <>
                                    {section.summary ? <p className="mt-1 text-sm leading-6 text-gray-300">{section.summary}</p> : null}
                                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-gray-200">
                                        {claims.map((claim, index) => (
                                            <li key={`${section.expert}-${index}`}>
                                                {claim.text}
                                                {(claim.refs ?? []).filter((n) => known.has(n)).map((n) => (
                                                    <a key={n} href={`#${anchor(n)}`} className="ml-1 text-teal-300 no-underline hover:underline">[{n}]</a>
                                                ))}
                                            </li>
                                        ))}
                                    </ul>
                                </>
                            )}
                        </div>
                    );
                })}
            </div>
            {thesis.conflicts?.length ? (
                <div className="mt-6 text-sm leading-6 text-gray-300">
                    <h3 className="font-semibold text-gray-100">{t('brain.expertTeam.thesis.conflicts')}</h3>
                    <ul className="list-disc pl-5">
                        {thesis.conflicts.map((conflict) => <li key={conflict}>{conflict}</li>)}
                    </ul>
                </div>
            ) : null}
            {thesis.verdict ? (
                <p className="mt-4 text-sm leading-6 text-gray-200" data-testid="expert-thesis-verdict">
                    <span className="font-semibold">{t('brain.expertTeam.thesis.verdict')}</span>
                    {`: ${thesis.verdict.label}. ${thesis.verdict.rationale ?? ''}`.trimEnd()}
                </p>
            ) : thesis.judge_timed_out ? (
                <p className="mt-4 text-sm leading-6 text-gray-400" data-testid="expert-thesis-judge-timeout">
                    {t('brain.expertTeam.thesis.judgeTimeout')}
                </p>
            ) : null}
            <ExpertRivalAssumptions
                payload={thesis}
                locale={locale}
                t={t}
                expertName={(expert) => (EXPERT_KEYS[expert] ? t(EXPERT_KEYS[expert]) : expert)}
            />
            {thesis.history?.length ? (
                <div className="mt-6" data-testid="expert-thesis-history">
                    <h3 className="text-sm font-semibold text-gray-100">{t('brain.expertTeam.thesis.history')}</h3>
                    <ol className="mt-2 space-y-1 text-xs leading-5 text-gray-400">
                        {thesis.history.map((run) => (
                            <li key={run.run_id} data-testid={`expert-thesis-run-${run.run_id}`}>
                                {basePath ? (
                                    <Link
                                        href={`${basePath}?expertRun=${run.run_id}#expert-thesis`}
                                        className="text-teal-300 underline underline-offset-2"
                                    >
                                        {run.finished_at ? dateOf(run.finished_at) : '—'}
                                    </Link>
                                ) : (
                                    <span className="text-gray-300">{run.finished_at ? dateOf(run.finished_at) : '—'}</span>
                                )}
                                {' · '}
                                {run.verdict
                                    ? t('brain.expertTeam.thesis.historyVerdict', { label: run.verdict })
                                    : run.judge_timed_out
                                      ? t('brain.expertTeam.thesis.historyJudgeTimeout')
                                      : t('brain.expertTeam.thesis.historyNoVerdict')}
                                {run.answered?.length
                                    ? ` · ${t('brain.expertTeam.thesis.historyAnswered', { experts: expertNames(run.answered, t) })}`
                                    : null}
                                {run.timed_out?.length
                                    ? ` · ${t('brain.expertTeam.thesis.historyTimedOut', { experts: expertNames(run.timed_out, t) })}`
                                    : null}
                            </li>
                        ))}
                    </ol>
                </div>
            ) : null}
            {sources.length ? (
                <div className="mt-6">
                    <h3 className="text-sm font-semibold text-gray-100">{t('brain.expertTeam.thesis.sources')}</h3>
                    <ol className="mt-2 space-y-1 text-xs leading-5 text-gray-400">
                        {sources.map((source) => {
                            const internal = isInternalSourcePath(source.url) ? source.url : null;
                            const url = internal ? null : safeUrl(source.url);
                            return (
                                <li key={source.n} id={anchor(source.n)}>
                                    {internal ? (
                                        <Link href={internal} className="text-teal-300 underline underline-offset-2">
                                            [{source.n}] {source.title}
                                        </Link>
                                    ) : url ? (
                                        <a href={url} target="_blank" rel="noopener noreferrer" className="text-teal-300 underline underline-offset-2">
                                            [{source.n}] {source.title}
                                        </a>
                                    ) : (
                                        <span>[{source.n}] {source.title}</span>
                                    )}
                                </li>
                            );
                        })}
                    </ol>
                </div>
            ) : null}
            {ticker ? <ExpertTeamRunButton ticker={ticker} hasRun /> : null}
        </section>
    );
}
