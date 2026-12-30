'use client';
import { AiAvailabilityNotice, useAiAvailability, type AiAvailabilityHandle } from '@/components/ai/AiAvailabilityNotice';

import { useLayoutEffect, useRef, useState } from 'react';
import { Users } from 'lucide-react';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { useT } from '@/lib/i18n/client';
import type { TranslationKey } from '@/lib/i18n/t';
import { isNextRedirectError } from '@/lib/types/errors';
import { runTradeCommittee, type TradeCommitteeResult, type TradeCommitteeVote } from '@/lib/actions/trade-committee.actions';

const decisionKey = {
    tomar: 'propicks.paper.committee.decisionTomar',
    no_tomar: 'propicks.paper.committee.decisionNoTomar',
    esperar: 'propicks.paper.committee.decisionEsperar',
} as const;

const stanceKey = {
    favor: 'propicks.paper.committee.stanceFavor',
    contra: 'propicks.paper.committee.stanceContra',
    abstencion: 'propicks.paper.committee.stanceAbstencion',
} as const;

/**
 * Comité de 21 agentes sobre una propuesta simulada: 20 votos y el acta del
 * juez. La decisión la fija el recuento del servidor; aquí solo se pinta.
 */
export default function TradeCommitteePanel({ proposalId, availability }: { proposalId: number; availability?: AiAvailabilityHandle }) {
    // Con handle de la lista (uso normal) no se sondea otra vez; sin él (una
    // tarjeta suelta, o un test que la pinta sola) sondea por su cuenta.
    if (!availability) return <SelfProbingCommittee proposalId={proposalId} />;
    return <CommitteeForProposal key={proposalId} proposalId={proposalId} availability={availability} />;
}

/** Respaldo sin handle: un sondeo propio, aislado en su componente (nada de hooks condicionales). */
function SelfProbingCommittee({ proposalId }: { proposalId: number }) {
    const availability = useAiAvailability('debate');
    return <CommitteeForProposal key={proposalId} proposalId={proposalId} availability={availability} />;
}

function CommitteeForProposal({ proposalId, availability }: { proposalId: number; availability: AiAvailabilityHandle }) {
    // El sondeo es uno por lista y vive en la vista; la tarjeta solo lo usa.
    const t = useT();
    const [committee, setCommittee] = useState<TradeCommitteeResult | null>(null);
    const [running, setRunning] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const context = useRef<symbol | null>(null);
    useLayoutEffect(() => {
        context.current = Symbol();
        return () => {
            context.current = null;
        };
    }, []);

    const run = async () => {
        const view = context.current;
        if (view === null || running || !availability.canStart) return;
        setRunning(true);
        setError(null);
        try {
            if (!await availability.refresh() || context.current !== view) return;
            const outcome = await runTradeCommittee(proposalId);
            if (context.current !== view) return;
            if (outcome.ok) setCommittee(outcome.committee);
            else setError(outcome.message);
        } catch (exc) {
            if (isNextRedirectError(exc)) throw exc;
            if (context.current === view) setError(exc instanceof Error ? exc.message : t('propicks.paper.committee.failed', { error: '' }));
        } finally {
            if (context.current === view) setRunning(false);
        }
    };

    const agentLabel = (agent: string) => t(`propicks.paper.committee.agents.${agent}` as TranslationKey);
    const stanceClass = (vote: TradeCommitteeVote) =>
        vote.stance === 'favor' ? 'text-teal-300' : vote.stance === 'contra' ? 'text-red-300' : 'text-gray-400';

    return (
        <section className="space-y-3 rounded-lg border border-gray-700 p-4" aria-label={t('propicks.paper.committee.title')}>
            <div className="flex flex-wrap items-center gap-3">
                <Button type="button" variant="outline" onClick={run} disabled={running || !availability.canStart} aria-busy={running} className="h-auto min-h-11 max-w-full whitespace-normal py-2 text-center">
                    <Users aria-hidden="true" className="mr-2 h-4 w-4 shrink-0" />
                    {running ? t('propicks.paper.committee.running') : committee ? t('propicks.paper.committee.retry') : t('propicks.paper.committee.run')}
                </Button>
                <span className="text-xs text-gray-400">{t('propicks.paper.committee.intro')}</span>
            </div>
            <AiAvailabilityNotice availability={availability} />
            {error ? (
                <p className="rounded-lg border border-red-900/50 bg-red-950/20 p-3 text-sm text-red-200" role="alert">
                    {t('propicks.paper.committee.failed', { error })}
                </p>
            ) : null}
            {committee ? (
                <div className="space-y-3">
                    <div className="flex flex-wrap items-center gap-2">
                        <Badge variant={committee.decision === 'no_tomar' ? 'outline' : 'default'}>
                            {t(decisionKey[committee.decision])}
                        </Badge>
                        <span className="text-xs text-gray-400">
                            {t('propicks.paper.committee.tally', {
                                favor: committee.tally.favor,
                                contra: committee.tally.contra,
                                abstencion: committee.tally.abstencion,
                            })}
                        </span>
                        <span className="text-xs text-gray-500">
                            {t('propicks.paper.committee.calls', { count: committee.llm_calls, model: committee.model ?? t('propicks.paper.committee.deterministic') })}
                        </span>
                        {committee.degraded ? (
                            <Badge variant="outline" className="border-gray-700/60 text-gray-400">
                                {t('propicks.paper.committee.degraded')}
                            </Badge>
                        ) : null}
                    </div>
                    <p className="text-sm leading-6 text-gray-300">{committee.decision_reason}</p>
                    <div>
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-teal-300">{t('propicks.paper.committee.votesTitle')}</h4>
                        <ul className="mt-2 space-y-1">
                            {committee.votes.map((vote) => (
                                <li key={vote.agent} className="text-sm leading-6">
                                    <span className={`font-medium ${stanceClass(vote)}`}>
                                        {agentLabel(vote.agent)}
                                    </span>
                                    {' · '}
                                    <span className="text-gray-400">{t(stanceKey[vote.stance])}</span>
                                    {' · '}
                                    <span className="text-gray-300">{vote.reason}</span>
                                </li>
                            ))}
                        </ul>
                    </div>
                    <div>
                        <h4 className="text-xs font-semibold uppercase tracking-wide text-teal-300">{t('propicks.paper.committee.actaTitle')}</h4>
                        <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-gray-300">{committee.acta}</p>
                    </div>
                </div>
            ) : null}
        </section>
    );
}
