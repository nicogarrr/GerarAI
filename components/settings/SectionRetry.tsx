'use client';

import { createContext, useContext, useId, useLayoutEffect, useRef, useState, useTransition, type ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { useT } from '@/lib/i18n/client';

function useRetryController() {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [active, setActive] = useState<{ id: string } | null>(null);
  const locked = useRef(false);

  useLayoutEffect(() => {
    if (!pending) locked.current = false;
  }, [pending, active]);

  function retry(id: string) {
    // Close the gap before React paints aria-disabled.
    if (locked.current) return;
    locked.current = true;
    setActive({ id });
    startTransition(() => router.refresh());
  }

  return { pending, active, retry };
}

const RetryContext = createContext<ReturnType<typeof useRetryController> | null>(null);

/** Use when several sections on the same page refresh the same route. */
export function SettingsRetryScope({ children }: { children: ReactNode }) {
  const controller = useRetryController();
  return <RetryContext.Provider value={controller}>{children}</RetryContext.Provider>;
}

function RetryView({ controller }: { controller: ReturnType<typeof useRetryController> }) {
  const t = useT();
  const id = useId();
  const { pending, active, retry } = controller;
  return (
    <div className="space-y-3">
      <p className="text-base text-foreground">{t('settings.unavailable')}</p>
      <button
        type="button"
        aria-disabled={pending}
        onClick={() => retry(id)}
        className="min-h-11 rounded border border-accent-border-strong px-4 text-base text-accent-ink aria-disabled:opacity-70"
      >
        <span aria-live="polite">{t(pending && active?.id === id ? 'ui.rateLimit.retrying' : 'settings.common.retry')}</span>
      </button>
    </div>
  );
}

function StandaloneRetry() {
  const controller = useRetryController();
  return <RetryView controller={controller} />;
}

/** Reintenta la lectura de esta página sin recargar toda la app. */
export default function SectionRetry() {
  const scope = useContext(RetryContext);
  return scope ? <RetryView controller={scope} /> : <StandaloneRetry />;
}
