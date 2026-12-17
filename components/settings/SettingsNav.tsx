'use client';

import { useId, useRef, useState } from 'react';
import { ChevronDown, List } from 'lucide-react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

/** Una única lista de enlaces, también si la barra lateral estrecha el panel. */
export default function SettingsNav() {
  const t = useT();
  const pathname = usePathname();
  const listId = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const [expanded, setExpanded] = useState(false);
  const links = [
    { href: '/settings', label: t('settings.title') },
    { href: '/settings/perfil', label: t('settings.pages.profile.title') },
    { href: '/settings/conexiones', label: t('settings.pages.connections.title') },
    { href: '/settings/dca-alertas', label: t('settings.pages.dcaAlerts.title') },
    { href: '/settings/ia', label: t('settings.pages.ai.title') },
    { href: '/settings/fiscalidad', label: t('settings.pages.tax.title') },
    { href: '/security', label: t('settings.pages.security.title') },
    { href: '/help', label: t('settings.pages.help.title') },
  ];

  return (
    <nav
      aria-label={t('settings.navAria')}
      className="@container"
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || !expanded) return;
        event.preventDefault();
        setExpanded(false);
        trigger.current?.focus();
      }}
    >
      <button
        ref={trigger}
        type="button"
        aria-controls={listId}
        aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}
        className="flex min-h-11 w-full items-center gap-2 rounded-xl border border-choice-border bg-surface-1 px-3 text-base font-medium text-ink-heading focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-ink @2xl:hidden [@media(scripting:none)]:hidden"
      >
        <List aria-hidden="true" className="size-4 shrink-0 text-accent-ink" />
        {t('settings.navAria')}
        <ChevronDown aria-hidden="true" className={`ml-auto size-4 shrink-0 ${expanded ? 'rotate-180' : ''}`} />
      </button>
      <div
        id={listId}
        className={`${expanded ? 'flex' : 'hidden'} mt-2 flex-col gap-1 rounded-xl border border-theme-separator/70 bg-surface-1 p-0.5 @2xl:mt-0 @2xl:flex @2xl:flex-row @2xl:flex-wrap [@media(scripting:none)]:flex`}
      >
        {links.map(({ href, label }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              aria-current={active ? 'page' : undefined}
              className={`flex min-h-11 min-w-11 items-center rounded-lg px-3 text-base font-medium focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-accent-ink @2xl:grow @2xl:justify-center @2xl:px-2 ${
                active
                  ? 'bg-nav-active/10 font-semibold text-accent-ink underline decoration-2 underline-offset-4'
                  : 'text-chrome-ink hover:bg-surface-2 hover:text-accent-ink'
              }`}
            >
              {label}
            </Link>
          );
        })}
      </div>
    </nav>
  );
}
