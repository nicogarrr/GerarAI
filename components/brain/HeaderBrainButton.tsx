'use client';

import { openBrain } from '@/lib/brain/open-brain';
import { markEarlyOpenHydrated } from '@/lib/early-open';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { useT } from '@/lib/i18n/client';

/**
 * Acceso al Cerebro desde la cabecera movil. Antes el Cerebro ocupaba una de
 * las seis celdas de BottomNav; al devolver la barra a cinco destinos, el
 * acceso directo vive aqui, junto a la campana, y sigue existiendo en el
 * menu hamburguesa para quien lo busque alli.
 */
export default function HeaderBrainButton() {
    const t = useT();
    return (
        <button
            type="button"
            ref={markEarlyOpenHydrated}
            data-early-open="brain"
            aria-label={t('brain.openAria')}
            title={t('brain.name')}
            onClick={() => openBrain()}
            className="flex h-11 w-11 items-center justify-center rounded-lg border border-transparent text-teal-300 transition-colors hover:border-gray-700/70 hover:bg-surface-2/80"
        >
            <BrainGlassesIcon aria-hidden="true" className="h-5 w-5" />
        </button>
    );
}
