'use client';

import { useTransition } from 'react';
import { useRouter } from 'next/navigation';

export function ResearchRetryButton({ label, className }: { label: string; className: string }) {
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  return <button type="button" className={className} disabled={pending} aria-busy={pending} onClick={() => startTransition(() => router.refresh())}>
    {label}
  </button>;
}
