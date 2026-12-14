'use client';

import { InfoTip } from '@/components/ui/info-tip';
import { useLocale, useT } from '@/lib/i18n/client';
import {
    formatPriceProvenance,
    priceProvenanceEnabled,
    type PriceProvenance,
} from '@/lib/market/price-provenance';

/**
 * Hora y fuente junto al precio (idea OpenStock), tras flag apagado por
 * defecto: con NEXT_PUBLIC_PRICE_PROVENANCE_ENABLED sin activar no pinta
 * nada y ninguna pantalla cambia. La explicación vive en la (i), no como
 * texto repetido junto a cada cifra.
 */
export default function PriceProvenanceLine({
    provenance,
    className = '',
    align = 'start',
}: {
    provenance: PriceProvenance;
    className?: string;
    align?: 'start' | 'end';
}) {
    const t = useT();
    const locale = useLocale();
    if (!priceProvenanceEnabled()) return null;
    const text = formatPriceProvenance(provenance, locale);
    if (!text) return null;
    return (
        <span className={`inline-flex items-center gap-0.5 text-sm font-normal text-gray-400 ${className}`}>
            <span>{text}</span>
            <InfoTip label={t('markets.provenance.label')} align={align}>
                <p>{t('markets.provenance.help')}</p>
            </InfoTip>
        </span>
    );
}
