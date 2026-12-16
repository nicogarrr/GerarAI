'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import type { ComponentProps } from 'react';

import { isFixedEnglishPath } from '@/lib/public/fixed-english';

/**
 * Enlace que cruza la frontera de idioma fijo (/en, /demo ↔ resto) con
 * recarga del documento: los layouts raíz y público no se remontan con
 * next/link, así que `<html lang>` y la cabecera/pie conservarían el
 * idioma de origen (PAS-13). Dentro del mismo lado de la frontera
 * (ES↔ES, /en↔/demo) conserva la navegación cliente habitual.
 */
export function LocaleBoundaryLink({ href, children, ...rest }: ComponentProps<typeof Link>) {
    const pathname = usePathname() ?? '';
    const crossing = isFixedEnglishPath(pathname) !== isFixedEnglishPath(String(href));
    if (crossing) {
        const { prefetch: _prefetch, replace: _replace, scroll: _scroll, ...anchorRest } = rest;
        return <a href={String(href)} {...(anchorRest as ComponentProps<'a'>)}>{children}</a>;
    }
    return <Link href={href} {...rest}>{children}</Link>;
}
