'use client';

import { useEffect, useRef, useState, useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { Button } from '@/components/ui/button';
import { refreshCompanyWacc } from '@/lib/actions/research.actions';
import { showErrorToast } from '@/lib/toast';
import { useT } from '@/lib/i18n/client';

/**
 * Acción que faltaba para desbloquear una tesis: calcula el WACC con fuentes
 * fechadas y deja al usuario regenerar la tesis con ese input trazable.
 * No publica ni regenera nada por sí sola.
 */
export default function WaccRefreshButton({ ticker }: { ticker: string }) {
  const t = useT();
  const router = useRouter();
  const [pending, startTransition] = useTransition();
  const [note, setNote] = useState<string | null>(null);
  // Reintentar desde el toast recalcula; la referencia apunta al run del
  // último render para que la guarda de busy vea el pending actual.
  const runRef = useRef<() => Promise<void>>(async () => {});

  const run = async () => {
    // El Reintentar del toast puede llegar con un cálculo en curso.
    if (pending) return;
    try {
      const result = await refreshCompanyWacc(ticker);
      const riskFree = result.riskFreeUnavailableForCurrency
        ? t('research.memo.waccMissingRiskFreeCurrency', { currency: result.riskFreeUnavailableForCurrency })
        : t('research.memo.waccMissingRiskFree');
      const missing = result.missing.map((metric) => {
        if (metric === 'risk_free_rate') return riskFree;
        if (metric === 'beta') return t('research.memo.waccMissingBeta');
        if (metric === 'market_cap') return t('research.memo.waccMissingMarketCap');
        return metric;
      });
      if (missing.length > 0) {
        const message = t('research.memo.waccRefreshPartial', { missing: missing.join(', ') });
        setNote(message);
        toast.warning(message);
      } else {
        setNote(null);
        toast.success(t('research.memo.waccRefreshOk'));
      }
      router.refresh();
    } catch (error) {
      showErrorToast(error, { onRetry: () => startTransition(() => runRef.current()) });
    }
  };
  useEffect(() => {
    runRef.current = run;
  });

  return (
    <div className="grid gap-1.5">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={pending}
        aria-busy={pending}
        onClick={() => startTransition(run)}
      >
        <RefreshCw aria-hidden="true" className={pending ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
        {pending ? t('research.memo.waccRefreshBusy') : t('research.memo.waccRefresh')}
      </Button>
      {note ? <p role="status" className="max-w-xs text-xs leading-5 text-amber-300">{note}</p> : null}
    </div>
  );
}
