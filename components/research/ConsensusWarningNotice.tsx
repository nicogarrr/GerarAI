import { getFormat, getT } from '@/lib/i18n/server';
import { consensusWarningCurrency, extractConsensusWarning } from '@/lib/research/consensus-warning';

/**
 * Aviso visible cuando nuestro valor y el de los analistas no cuadran y el motor
 * no ha podido explicar por qué. No bloquea nada: avisa, no esconde.
 */
export async function ConsensusWarningNotice({
    valuationBasis,
    currency,
}: {
    valuationBasis: unknown;
    currency: string;
}) {
    const warning = extractConsensusWarning(valuationBasis);
    if (!warning) return null;
    const [t, f] = await Promise.all([getT(), getFormat()]);
    // Unidad del valor guardado por el motor, no la de la ficha (GBp vs GBP).
    const unit = consensusWarningCurrency(valuationBasis, currency);
    const gap = f.formatPercent(Math.abs(warning.gap));
    const params = {
        ours: f.formatPrice(warning.ourValue, unit),
        consensus: f.formatPrice(warning.consensus, unit),
        gap,
    };
    return (
        <aside
            aria-label={t('research.consensusWarning.title')}
            className="rounded-xl border border-amber-800/70 bg-amber-950/20 p-4 text-amber-100"
            data-testid="consensus-warning"
            role="note"
        >
            <h2 className="text-sm font-semibold">{t('research.consensusWarning.title')}</h2>
            <p className="mt-2 text-sm">
                {warning.above
                    ? t('research.consensusWarning.above', params)
                    : t('research.consensusWarning.below', params)}
            </p>
            {warning.targetLow !== null && warning.targetHigh !== null ? (
                <p className="mt-1 text-sm">
                    {t('research.consensusWarning.range', {
                        low: f.formatPrice(warning.targetLow, unit),
                        high: f.formatPrice(warning.targetHigh, unit),
                    })}
                </p>
            ) : null}
            <p className="mt-2 text-xs text-amber-200/80">{t('research.consensusWarning.caution')}</p>
        </aside>
    );
}
