'use client';

import { useEffect } from 'react';

import { markNotFound } from '@/lib/ui/not-found-signal';

/**
 * Publica la señal «estoy en una 404» mientras la página de error está
 * montada: el banner de instalación PWA la usa para no salir sobre el error
 * y para ocultarse si ya estaba visible al llegar (QA 2026-12-16).
 */
export default function NotFoundMarker() {
    useEffect(() => {
        markNotFound(true);
        return () => markNotFound(false);
    }, []);
    return null;
}
