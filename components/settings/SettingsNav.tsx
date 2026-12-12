'use client';

import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

/**
 * Navegación entre las páginas reales de Ajustes. Antes eran anclas de una
 * página infinita; cada enlace es ahora una página con su propio estado.
 * Zona táctil 44×44 (contrato de tests/unit/accessibility/InlineLinkHitArea).
 */
export default function SettingsNav() {
  const t = useT();
  const pathname = usePathname();
  const links = [
    { href: '/settings/perfil', label: t('settings.pages.profile.title') },
    { href: '/settings/conexiones', label: t('settings.pages.connections.title') },
    { href: '/settings/dca-alertas', label: t('settings.pages.dcaAlerts.title') },
    { href: '/settings/ia', label: t('settings.pages.ai.title') },
    { href: '/settings/fiscalidad', label: t('settings.pages.tax.title') },
  ];
  return (
    <nav aria-label={t('settings.navAria')} className="flex flex-wrap gap-2 text-base">
      {links.map(({ href, label }) => {
        const active = pathname === href;
        return (
          <Link
            key={href}
            href={href}
            aria-current={active ? 'page' : undefined}
            className={`flex min-h-11 min-w-11 items-center justify-center rounded-xl border px-4 transition-colors focus-visible:outline-2 focus-visible:outline-teal-400 ${
              active
                ? 'border-teal-500/60 bg-surface-2 text-teal-300'
                : 'border-gray-700/70 bg-surface-1/80 text-gray-300 hover:border-teal-500/50 hover:bg-surface-2 hover:text-teal-300'
            }`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
