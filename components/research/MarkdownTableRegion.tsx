'use client';

import type { ReactNode } from 'react';
import { useT } from '@/lib/i18n/client';

/**
 * Región con scroll horizontal de las tablas markdown (min-w 480 px): sin
 * `tabIndex` el contenido de la derecha era inalcanzable con teclado en
 * móvil (WCAG 2.1.1), igual que en BrainAnswerMarkdown. Componente cliente
 * aparte porque `markdownComponents` se usa también desde server components
 * (knowledge/page) y no puede llevar hooks ni 'use client'.
 */
export function MarkdownTableRegion({ children }: { children: ReactNode }) {
    const t = useT();
    return (
        <div
            className="scroll-affordance-x mb-2 min-w-0 max-w-full overflow-x-auto"
            role="region"
            aria-label={t('researchShared.documentTableRegion')}
            tabIndex={0}
        >
            {children}
        </div>
    );
}
