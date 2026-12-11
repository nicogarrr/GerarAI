'use client';

import { useRouter } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

/**
 * Reintento propio de cada sección de Ajustes (auditoría 6, hallazgo 12):
 * las páginas son Server Components y el fallo es de su fetch de datos;
 * router.refresh() vuelve a pedir solo los datos de esa página, sin
 * recargar toda la app ni mandar al usuario a «Recarga la página».
 */
export default function SectionRetry() {
  const t = useT();
  const router = useRouter();
  return (
    <div className="space-y-3">
      <p className="text-sm text-gray-400">{t('settings.unavailable')}</p>
      <button
        type="button"
        onClick={() => router.refresh()}
        className="min-h-11 rounded border border-teal-600 px-4 text-sm text-teal-300"
      >
        {t('settings.common.retry')}
      </button>
    </div>
  );
}
