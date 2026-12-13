import type { Metadata } from 'next';
import { getStrategyVerdicts } from '@/lib/actions/strategy-lab.actions';
import { StrategyAuditCard } from '@/components/strategyLab/StrategyAuditCard';
import { parseStrategyAudits } from '@/lib/research/strategy-audit';
import { getT } from '@/lib/i18n/server';
import { InfoTip } from '@/components/ui/info-tip';

export const dynamic = 'force-dynamic';
export const revalidate = 0;

export async function generateMetadata(): Promise<Metadata> {
    const t = await getT();
    return { title: t('propicks.audit.title'), description: t('propicks.audit.intro') };
}

export default async function EstrategiasPage() {
    const t = await getT();
    let audits: ReturnType<typeof parseStrategyAudits> = [];
    let failed = false;
    try {
        audits = parseStrategyAudits(await getStrategyVerdicts(20));
    } catch {
        failed = true;
    }
    return (
        <main className="mx-auto w-full max-w-4xl space-y-4 py-4">
            <h1 className="flex items-center gap-1 text-xl font-semibold">{t('propicks.audit.title')}<InfoTip label={t('propicks.audit.title')}><p>{t('propicks.audit.intro')}</p></InfoTip></h1>
            <p className="text-xs text-amber-300">{t('propicks.audit.dataCaveat')}</p>
            {failed ? (
                <p className="text-sm text-red-400" data-testid="audit-error">{t('propicks.audit.loadError')}</p>
            ) : audits.length === 0 ? (
                <p className="text-sm" data-testid="audit-empty">{t('propicks.audit.empty')}</p>
            ) : (
                audits.map((a) => <StrategyAuditCard audit={a} key={a.runKey} />)
            )}
        </main>
    );
}
