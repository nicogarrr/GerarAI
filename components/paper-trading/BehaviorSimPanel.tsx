import { getBehaviorPatterns, getSimVsReal } from '@/lib/actions/strategy-lab.actions';
import { getT } from '@/lib/i18n/server';

type Rec = Record<string, unknown>;
const rec = (v: unknown): Rec | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Rec) : null);
const arr = (v: unknown): Rec[] => (Array.isArray(v) ? v.map(rec).filter((x): x is Rec => x !== null) : []);
const str = (v: unknown): string | null => (typeof v === 'string' && v ? v : null);
const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null);

/**
 * Comportamiento del inversor y seguimiento simuladas vs reales (P3.8/P3.9).
 * Solo lectura: si el motor no responde se dice, nunca se inventa un patrón.
 */
export async function BehaviorSimPanel({ demoRows, demoHistoryIncomplete = false }: {
    demoRows: unknown[] | null;
    demoHistoryIncomplete?: boolean;
}) {
    const t = await getT();
    let patterns: Rec[] = [];
    let cohorts: Rec[] = [];
    let failed = false;
    try {
        const [behavior, sim] = await Promise.all([
            getBehaviorPatterns(),
            demoRows === null || demoHistoryIncomplete ? null : getSimVsReal(demoRows),
        ]);
        patterns = arr(rec(behavior)?.patterns);
        cohorts = arr(rec(sim)?.cohorts ?? rec(sim)?.cohortes);
    } catch {
        failed = true;
    }
    return (
        <section className="mt-6 rounded-xl border border-zinc-800 p-4 sm:p-5" data-testid="behavior-sim-panel">
            <h2 className="text-lg font-semibold">{t('paperTrading.behavior.title')}</h2>
            <p className="mt-1 text-sm text-zinc-400">{t('paperTrading.behavior.intro')}</p>
            {failed ? (
                <p className="mt-3 text-sm text-red-400" data-testid="behavior-error">{t('paperTrading.behavior.loadError')}</p>
            ) : (
                <>
                    <ul className="mt-3 space-y-2 text-sm leading-6">
                        {patterns.map((p, i) => (
                            <li key={i}>
                                <span className="font-medium">{str(p.pattern) ?? t('paperTrading.behavior.pattern')}</span>
                                {': '}
                                {str(p.status) === 'observado'
                                    ? (str(p.definicion) ?? t('paperTrading.behavior.observed'))
                                    : t('paperTrading.behavior.insufficient')}
                            </li>
                        ))}
                    </ul>
                    {demoHistoryIncomplete || demoRows === null ? (
                        <p className="mt-3 text-sm text-zinc-400">
                            {t(demoHistoryIncomplete ? 'paperTrading.behavior.incompleteHistory' : 'ui.system.failedDetail')}
                        </p>
                    ) : null}
                    {cohorts.length > 0 ? (
                        <ul className="mt-3 space-y-1 text-sm leading-6" data-testid="sim-vs-real-cohorts">
                            {cohorts.map((c, i) => (
                                <li key={i}>
                                    {t('paperTrading.behavior.cohort', {
                                        name: str(c.cohort_label) ?? str(c.cohort) ?? '—',
                                        paired: String(num(c.paired_ops) ?? 0),
                                        simulated: String(num(c.simulated_ops) ?? 0),
                                        real: String(num(c.real_ops) ?? 0),
                                    })}
                                </li>
                            ))}
                        </ul>
                    ) : null}
                </>
            )}
        </section>
    );
}
