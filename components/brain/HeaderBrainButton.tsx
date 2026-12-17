'use client';

import { openBrain } from '@/lib/brain/open-brain';
import { markEarlyOpenHydrated } from '@/lib/early-open';
import { BrainGlassesIcon } from '@/components/brain/BrainGlassesIcon';
import { useT } from '@/lib/i18n/client';

/**
 * Acceso al Cerebro desde la cabecera, en todos los anchos. Sustituye al
 * botón flotante rosa de abajo a la derecha, que tapaba controles en casi
 * todas las páginas (auditoría 2026-12-14); en móvil ya vivía aquí, junto
 * a la campana, y sigue existiendo en el menú hamburguesa.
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
            onPointerDown={() => { void import('./GlobalBrainPanel'); }}
            onFocus={() => { void import('./GlobalBrainPanel'); }}
            onClick={() => openBrain()}
            className="flex h-11 min-w-11 items-center justify-center gap-2 rounded-lg border border-transparent px-2 text-accent-ink transition-colors hover:border-theme-separator/70 hover:bg-surface-2/80"
        >
            <BrainGlassesIcon aria-hidden="true" className="h-5 w-5 shrink-0" />
            {/* Etiqueta visible cuando hay sitio: sin la pista del flotante,
                el icono suelto no se reconocía (Tester Nico). */}
            <span aria-hidden="true" className="hidden text-sm font-medium xl:inline">{t('brain.name')}</span>
        </button>
    );
}
