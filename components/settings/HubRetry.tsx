'use client';

import { useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

/**
 * Reintento del índice de Ajustes: cuando alguna lectura del índice falla,
 * sus tarjetas muestran «No disponible ahora» pero el índice no tenía
 * ningún botón para volver a pedir los datos (solo «Recarga la página»).
 * router.refresh() vuelve a pedir solo los datos del índice, sin recargar
 * toda la app. Las páginas de cada sección ya tienen su propio
 * SectionRetry; esto es solo el del índice.
 */
export default function HubRetry() {
  const t = useT();
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return (
    <button
      type="button"
      aria-disabled={pending}
      onClick={() => { if (!pending) startTransition(() => router.refresh()); }}
      className="min-h-11 self-start rounded border border-accent-border-strong px-4 text-base text-accent-ink aria-disabled:opacity-70"
    >
      <span aria-live="polite">{t(pending ? 'ui.rateLimit.retrying' : 'settings.common.retry')}</span>
    </button>
  );
}
