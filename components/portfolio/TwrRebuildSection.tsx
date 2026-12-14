'use client';

import { useState } from 'react';

import { applyTwrRebuild, getTwrRebuildPlan, type TwrRebuildPlan } from '@/lib/actions/portfolio.actions';
import { useFormat, useT } from '@/lib/i18n/client';
import { InfoTip } from '@/components/ui/info-tip';

type Phase =
    | { kind: 'idle' }
    | { kind: 'loading-plan' }
    | { kind: 'plan'; plan: TwrRebuildPlan }
    | { kind: 'applying'; plan: TwrRebuildPlan }
    | { kind: 'done'; applied: boolean; inserted?: number; deleted?: number; reason?: string }
    | { kind: 'error' };

const buttonClass =
    'inline-flex min-h-11 items-center rounded-md border border-teal-700 bg-teal-950/60 px-4 py-2 text-sm font-medium text-teal-100 transition hover:border-teal-500 disabled:cursor-not-allowed disabled:opacity-50';

/**
 * Reconstrucción TWR del historial (A12, nuevas APIs): el tearsheet lee
 * `daily_return` de las instantáneas y, con solo 2 observaciones de
 * rentabilidad, Sharpe, caída máxima y días positivos quedan en N/D. El
 * servicio de reconstrucción existía sin ruta HTTP; estos endpoints
 * (`GET /api/portfolio/twr/rebuild/plan`, `POST /api/portfolio/twr/rebuild`)
 * lo exponen y este bloque lo ofrece donde se ve el N/D: primero el plan
 * (dry-run, no escribe) y solo después, con el plan verificado, aplicar.
 */
export default function TwrRebuildSection({ userId }: { userId: string }) {
    const ti = useT();
    const f = useFormat();
    const [phase, setPhase] = useState<Phase>({ kind: 'idle' });

    const loadPlan = async () => {
        setPhase({ kind: 'loading-plan' });
        try {
            const plan = await getTwrRebuildPlan(userId);
            setPhase({ kind: 'plan', plan });
        } catch {
            setPhase({ kind: 'error' });
        }
    };

    const apply = async (plan: TwrRebuildPlan) => {
        setPhase({ kind: 'applying', plan });
        try {
            const result = await applyTwrRebuild(userId);
            setPhase({
                kind: 'done',
                applied: result.applied,
                inserted: result.inserted_snapshots,
                deleted: result.deleted_snapshots,
                reason: result.reason,
            });
        } catch {
            setPhase({ kind: 'error' });
        }
    };

    const busy = phase.kind === 'loading-plan' || phase.kind === 'applying';

    return (
        <div className="mt-4 rounded-lg border border-gray-800 bg-gray-900/30 p-3" data-testid="twr-rebuild-section">
            <p className="flex items-center gap-1 text-sm font-medium text-gray-200">
                {ti('portfolio.tearsheetExtra.rebuildTitle')}
                <InfoTip label={ti('portfolio.tearsheetExtra.rebuildTitle')}>
                    <span className="block max-w-xs text-sm">{ti('portfolio.tearsheetExtra.rebuildScope')}</span>
                </InfoTip>
            </p>
            <p className="mt-1 text-sm text-gray-400">{ti('portfolio.tearsheetExtra.rebuildIntro')}</p>

            {phase.kind === 'idle' && (
                <button className={buttonClass} disabled={busy} onClick={loadPlan} type="button">
                    {ti('portfolio.tearsheetExtra.rebuildPlanButton')}
                </button>
            )}
            {phase.kind === 'loading-plan' && (
                <p className="mt-2 text-sm text-gray-400">{ti('portfolio.tearsheetExtra.rebuildChecking')}</p>
            )}
            {phase.kind === 'plan' &&
                (phase.plan.status !== 'ok' ? (
                    <div className="mt-2 space-y-2">
                        <p className="text-sm text-gray-400">
                            {ti('portfolio.tearsheetExtra.rebuildNotVerified')}
                        </p>
                        <button className={buttonClass} onClick={loadPlan} type="button">
                            {ti('portfolio.tearsheetExtra.rebuildRetry')}
                        </button>
                    </div>
                ) : (
                    <div className="mt-2 space-y-2">
                        <p className="text-sm text-gray-300">
                            {ti('portfolio.tearsheetExtra.rebuildRange', {
                                first: phase.plan.range ? f.formatDate(phase.plan.range.first) : '—',
                                last: phase.plan.range ? f.formatDate(phase.plan.range.last) : '—',
                                rows: phase.plan.rows_to_insert ?? 0,
                                returns: phase.plan.returns_linked ?? 0,
                            })}
                        </p>
                        <p className="text-sm text-gray-500">
                            {ti('portfolio.tearsheetExtra.rebuildReplace', { n: phase.plan.existing_snapshots_in_range ?? 0 })}
                        </p>
                        <button className={buttonClass} disabled={busy} onClick={() => apply(phase.plan)} type="button">
                            {ti('portfolio.tearsheetExtra.rebuildApplyButton')}
                        </button>
                    </div>
                ))}
            {phase.kind === 'applying' && (
                <p className="mt-2 text-sm text-gray-400">{ti('portfolio.tearsheetExtra.rebuildApplying')}</p>
            )}
            {phase.kind === 'done' &&
                (phase.applied ? (
                    <div className="mt-2 space-y-1">
                        <p className="text-sm text-teal-300">
                            {ti('portfolio.tearsheetExtra.rebuildApplied', {
                                inserted: phase.inserted ?? 0,
                                deleted: phase.deleted ?? 0,
                            })}
                        </p>
                        <p className="text-sm text-gray-500">{ti('portfolio.tearsheetExtra.rebuildReload')}</p>
                    </div>
                ) : (
                    <div className="mt-2 space-y-2">
                        <p className="text-sm text-gray-400">
                            {ti('portfolio.tearsheetExtra.rebuildNotVerified')}
                        </p>
                        <button className={buttonClass} onClick={loadPlan} type="button">
                            {ti('portfolio.tearsheetExtra.rebuildRetry')}
                        </button>
                    </div>
                ))}
            {phase.kind === 'error' && (
                <div className="mt-2 space-y-2">
                    <p className="text-sm text-gray-400" role="status">
                        {ti('portfolio.tearsheetExtra.rebuildError')}
                    </p>
                    <button className={buttonClass} onClick={loadPlan} type="button">
                        {ti('portfolio.tearsheetExtra.rebuildRetry')}
                    </button>
                </div>
            )}
        </div>
    );
}
