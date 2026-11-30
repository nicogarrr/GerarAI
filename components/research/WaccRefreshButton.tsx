'use client';

import { useTransition } from 'react';
import { useRouter } from 'next/navigation';
import { RefreshCw } from 'lucide-react';
import { toast } from 'sonner';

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

  return (
    <Button
      type="button"
      variant="outline"
      size="sm"
      disabled={pending}
      aria-busy={pending}
      onClick={() =>
        startTransition(async () => {
          try {
            await refreshCompanyWacc(ticker);
            toast.success(t('research.memo.waccRefreshOk'));
            router.refresh();
          } catch (error) {
            showErrorToast(error);
          }
        })
      }
    >
      <RefreshCw aria-hidden="true" className={pending ? 'h-4 w-4 animate-spin' : 'h-4 w-4'} />
      {pending ? t('research.memo.waccRefreshBusy') : t('research.memo.waccRefresh')}
    </Button>
  );
}
