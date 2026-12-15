'use client';
import { useAiAvailability, AiAvailabilityNotice } from '@/components/ai/AiAvailabilityNotice';

import { useLayoutEffect, useRef, useState } from 'react';
import { Scale } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { useT } from '@/lib/i18n/client';
import { runThesisDebate, type ThesisDebateResult } from '@/lib/actions/thesis-jobs.actions';
import { isNextRedirectError } from '@/lib/types/errors';
import { debateVerdict, parsePersistedVerdict, type DebateVerdict } from '@/lib/research/debate-verdict';

interface ThesisDebatePanelProps {
    ticker: string;
    /** Identidad de la tesis revisada. Nunca se sustituye por la última. */
    thesisVersionId: number;
    /** Cuerpo persistido de la seccion thesis_debate (veredicto previo, si existe). */
    initialVerdict?: string | null;
}

/**
 * Debate bull/bear de la tesis (fase "abogado del diablo").
 * Vista bull/bear + badge degraded/determinista cuando el juez LLM no esta
 * disponible. Los fallos muestran el error con reintento, nunca un 500.
 */
export default function ThesisDebatePanel(props: ThesisDebatePanelProps) {
    return <DebateForView key={JSON.stringify([props.ticker, props.thesisVersionId])} {...props} />;
}

function DebateForView({ ticker, thesisVersionId, initialVerdict }: ThesisDebatePanelProps) {
    const availability = useAiAvailability('debate');
    const t = useT();
    const [debate, setDebate] = useState<ThesisDebateResult | null>(null);
    const [phase, setPhase] = useState<'checking' | 'running' | null>(null);
    const context = useRef<symbol | null>(null);
    const request = useRef<symbol | null>(null);
    useLayoutEffect(() => {
        context.current = Symbol();
        return () => {
            context.current = null;
            request.current = null;
        };
    }, []);
    const [error, setError] = useState<{ text: string; needsReload?: true } | null>(null);
    const verdictLabel = (verdict: DebateVerdict) =>
        verdict === 'bullish'
            ? t('research.thesisDebate.verdictLabels.bullish')
            : verdict === 'bearish'
              ? t('research.thesisDebate.verdictLabels.bearish')
              : t('research.thesisDebate.verdictLabels.neutral');
    const shownVerdict = (value: string) => {
        const known = debateVerdict(value);
        return known ? verdictLabel(known) : value;
    };
    const persisted = parsePersistedVerdict(initialVerdict);

    const run = async () => {
        const view = context.current;
        if (view === null || request.current !== null || error?.needsReload || !availability.canStart) return;
        const runToken = Symbol();
        request.current = runToken;
        const stillCurrent = () => context.current === view && request.current === runToken;
        setPhase('checking');
        try {
            if (!await availability.refresh() || !stillCurrent()) return;
            setPhase('running');
            setError(null);
            const outcome = await runThesisDebate(ticker, thesisVersionId);
            if (!stillCurrent()) return;
            if (outcome.ok) {
                setDebate(outcome.debate);
            } else {
                setError({ text: outcome.error, needsReload: outcome.needsReload });
            }
        } catch (exc) {
            if (isNextRedirectError(exc)) throw exc;
            if (stillCurrent()) setError({ text: exc instanceof Error ? exc.message : t('research.thesisDebate.failedFallback') });
        } finally {
            if (stillCurrent()) {
                request.current = null;
                setPhase(null);
            }
        }
    };

    return (
        <div className="space-y-4">
            <AiAvailabilityNotice availability={availability} />
            <div className="flex flex-wrap items-center gap-3">
                <Button type="button" variant="outline" onClick={run} disabled={phase !== null || error?.needsReload || !availability.canStart} aria-busy={phase !== null} className="h-auto min-h-11 max-w-full whitespace-normal py-2 text-center">
                    <Scale aria-hidden="true" className="mr-2 h-4 w-4 shrink-0" />
                    {phase === 'running' ? t('research.thesisDebate.running') : debate ? t('research.thesisDebate.retryDebate') : t('research.thesisDebate.generate')}
                </Button>
                {debate?.degraded ? (
                    <Badge variant="outline" className="border-gray-700/60 text-gray-400">
                        {t('research.thesisDebate.degraded')}
                    </Badge>
                ) : debate ? (
                    <Badge>{t('research.thesisDebate.llmJudge')}</Badge>
                ) : null}
                {debate ? (
                    <span className="text-xs text-gray-500">
                        {t('research.thesisDebate.calls', { count: debate.llm_calls, model: debate.model ?? t('research.thesisDebate.deterministic') })}
                    </span>
                ) : null}
            </div>

            {error ? (
                <div className="rounded-lg border border-red-900/50 bg-red-950/20 p-4" role="alert">
                    <p className="text-sm text-red-200">{t('research.thesisDebate.failed', { error: error.text })}</p>
                    {error.needsReload ? (
                        <Button type="button" size="sm" variant="outline" onClick={() => window.location.reload()} className="mt-3 min-h-11">
                            {t('shell.error.reload')}
                        </Button>
                    ) : (
                        <Button type="button" size="sm" variant="outline" onClick={run} disabled={phase !== null || !availability.canStart} className="mt-3">
                            {t('research.thesisDebate.retry')}
                        </Button>
                    )}
                </div>
            ) : null}

            {debate ? (
                <div className="grid gap-3 md:grid-cols-2">
                    <div className="rounded-lg border border-teal-900/60 bg-teal-950/10 p-4">
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-teal-300">
                            {t('research.thesisDebate.bullTitle')}
                        </h4>
                        <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-gray-300">
                            {debate.bull_case || t('research.thesisDebate.bullEmpty')}
                        </p>
                    </div>
                    <div className="rounded-lg border border-red-900/50 bg-red-950/10 p-4">
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-red-300">
                            {t('research.thesisDebate.bearTitle')}
                        </h4>
                        <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-gray-300">
                            {debate.bear_case || t('research.thesisDebate.bearEmpty')}
                        </p>
                    </div>
                    <div className="rounded-lg border border-gray-800 bg-black/20 p-4 md:col-span-2">
                        <div className="flex flex-wrap items-center gap-2">
                            <Badge
                                variant={debate.verdict === 'bearish' ? 'outline' : 'default'}
                            >
                                {t('research.thesisDebate.verdict', { verdict: shownVerdict(debate.verdict) })}
                            </Badge>
                            {debate.persisted === false ? (
                                <span className="text-xs text-gray-400">
                                    {t('research.thesisDebate.notPersisted')}
                                </span>
                            ) : null}
                        </div>
                        <p className="mt-2 text-sm leading-6 text-gray-300">
                            {debate.verdict_rationale}
                        </p>
                    </div>
                </div>
            ) : initialVerdict ? (
                <p className="rounded-lg border border-gray-800 bg-black/20 p-4 text-sm leading-6 text-gray-400">
                    {persisted
                        ? [t('research.thesisDebate.verdict', { verdict: verdictLabel(persisted.verdict) }), persisted.rationale]
                              .filter(Boolean)
                              .join(' · ')
                        : initialVerdict}
                </p>
            ) : (
                <p className="text-sm text-gray-500">
                    {t('research.thesisDebate.empty')}
                </p>
            )}
        </div>
    );
}
