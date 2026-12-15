'use client';

import { useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { reloadPage } from '@/lib/reload-page';

export function ResearchRetryButton({ label, className, reload = false }: { label: string; className: string; reload?: boolean }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return <button type="button" className={className} disabled={pending} aria-busy={pending} onClick={() => reload ? reloadPage() : startTransition(() => router.refresh())}>
    {label}
  </button>;
}
