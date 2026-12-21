'use client';

import type { ExpertName, ExpertSummary, ExpertTeamFallback } from '@/lib/chat/expert-team';
import { useT } from '@/lib/i18n/client';
import { ownKey } from '@/lib/i18n/own-key';

// satisfies Record<ExpertName, string>: si el registro de expertos crece,
// el typecheck rompe aquí hasta añadir la clave i18n del nuevo experto.
const EXPERT_KEYS = {
    fundamental: 'brain.expertTeam.experts.fundamental',
    valuation: 'brain.expertTeam.experts.valuation',
    risk: 'brain.expertTeam.experts.risk',
    news: 'brain.expertTeam.experts.news',
    tax: 'brain.expertTeam.experts.tax',
    portfolio: 'brain.expertTeam.experts.portfolio',
    library_rag: 'brain.expertTeam.experts.library_rag',
    red_team: 'brain.expertTeam.experts.red_team',
} as const satisfies Record<ExpertName, string>;

const STANCE_KEYS = {
    positive: 'brain.expertTeam.stance.positive',
    negative: 'brain.expertTeam.stance.negative',
    neutral: 'brain.expertTeam.stance.neutral',
} as const;

const CONFIDENCE_KEYS = {
    high: 'brain.expertTeam.confidence.high',
    medium: 'brain.expertTeam.confidence.medium',
    low: 'brain.expertTeam.confidence.low',
} as const;

/**
 * Aviso de que la respuesta la dio el equipo de expertos: quién respondió,
 * un resumen compacto por experto (postura, confianza y afirmaciones con
 * fuente) y quién no llegó a tiempo.
 */
export function BrainExpertTeam({
    experts,
    timedOut,
    summary,
    fallback,
}: {
    experts?: ExpertName[] | null;
    timedOut?: ExpertName[] | null;
    summary?: ExpertSummary[] | null;
    fallback?: ExpertTeamFallback | null;
}) {
    const t = useT();
    // Nombres, posturas y confianzas llegan del backend: solo claves
    // propias; un token desconocido (o heredado de Object) se pinta en crudo.
    const label = (map: Record<string, string>, token: string) => {
        const key = ownKey(map, token);
        return key ? t(key as Parameters<typeof t>[0]) : token;
    };
    if (!experts?.length) {
        if (!fallback) return null;
        const key = fallback === 'disabled' ? 'brain.expertTeam.fallbackDisabled'
            : fallback === 'no_budget' || fallback === 'timeout' ? 'brain.expertTeam.fallbackTimeout'
            : fallback === 'no_cited_evidence' ? 'brain.expertTeam.fallbackEvidence'
            : 'brain.expertTeam.fallbackUnavailable';
        return <p className="mt-2 text-xs text-slate-400 not-prose">{t(key)}</p>;
    }
    return (
        <div data-testid="brain-expert-team" className="mt-2 text-xs text-slate-400 not-prose">
            <span className="font-semibold text-slate-300">{t('brain.expertTeam.title')}</span>
            {': '}
            {experts.map((name) => t(EXPERT_KEYS[name])).join(' · ')}
            {summary?.length ? (
                <ul data-testid="brain-expert-team-summary" className="mt-1 space-y-0.5">
                    {summary.map((row) => (
                        <li key={row.expert}>
                            <span className="text-slate-300">{label(EXPERT_KEYS, row.expert)}</span>
                            {': '}
                            {label(STANCE_KEYS, row.stance)}
                            {row.confidence ? ` · ${label(CONFIDENCE_KEYS, row.confidence)}` : null}
                            {` · ${t('brain.expertTeam.sourced', { cited: row.cited, total: row.total })}`}
                        </li>
                    ))}
                </ul>
            ) : null}
            {timedOut?.length ? (
                <span data-testid="brain-expert-team-timeout" className="block text-gray-400">
                    {t('brain.expertTeam.timedOut', { experts: timedOut.map((name) => label(EXPERT_KEYS, name)).join(' · ') })}
                </span>
            ) : null}
            <span className="block">{t('brain.expertTeam.note')}</span>
        </div>
    );
}
