'use client';

import dynamic from 'next/dynamic';
import { useT } from '@/lib/i18n/client';
import { useEffect, useState } from 'react';
import { consumeEarlyAlertOpen, markEarlyOpenHydrated } from '@/lib/early-open';
import { Button } from '@/components/ui/button';
import { BellPlus, X } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';

// El cuerpo del popover (selector de tipo, objetivo y la acción de crear la
// alerta) solo hace falta al abrirlo: con import estático viajaba en el
// bundle inicial de /research/[ticker]. El gatillo queda eager con precarga
// del chunk en pointerdown/focus; el contenido llega al abrir.
const loadQuickAlertPopoverBody = () => import('./QuickAlertPopoverBody');
function QuickAlertLoading() {
  const t = useT();
  return (
    <div role="status" aria-label={t('alerts.quick.loadingAria')} className="flex min-h-[120px] items-center justify-center">
      <span className="block h-4 w-1/3 animate-pulse rounded bg-gray-700/60" aria-hidden="true" />
    </div>
  );
}
const QuickAlertPopoverBody = dynamic(loadQuickAlertPopoverBody, { loading: QuickAlertLoading });

/**
 * Alerta rápida desde la ficha de research: botón campana que abre un
 * popover con la creación simple y deep-link a /alerts para tipos complejos.
 */
export default function QuickAlertButton({ ticker, currency, compact = false, iconOnly = false }: { ticker: string; currency?: string | null; compact?: boolean; iconOnly?: boolean }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  // Una vez abierto por primera vez, el cuerpo se queda montado (oculto por
  // Radix al cerrar) para conservar lo escrito si se cierra sin crear.
  const [openedOnce, setOpenedOnce] = useState(false);

  // Un clic sobre el gatillo antes de hidratar queda retenido por el script
  // del layout (data-early-open="alert" + identidad en el detalle): al montar
  // se consume aquí — solo si el ticker coincide — y el popover se abre como
  // si React hubiera atendido ese primer clic.
  useEffect(() => {
    if (consumeEarlyAlertOpen(ticker)) {
      void loadQuickAlertPopoverBody();
      queueMicrotask(() => {
        setOpenedOnce(true);
        setOpen(true);
      });
    }
  }, [ticker]);

  return (
    <Popover
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setOpenedOnce(true);
      }}
    >
      <PopoverTrigger asChild>
        <Button
          ref={markEarlyOpenHydrated}
          data-early-open="alert"
          data-early-open-detail={JSON.stringify({ ticker })}
          size="sm"
          variant={compact || iconOnly ? 'ghost' : 'outline'}
          aria-label={t('alerts.quick.button')}
          title={t('alerts.quick.button')}
          onPointerDown={() => void loadQuickAlertPopoverBody()}
          onFocus={() => void loadQuickAlertPopoverBody()}
          className={iconOnly ? 'h-11 w-11 px-0 text-gray-300 hover:text-teal-300 sm:h-8 sm:w-8' : compact ? 'h-11 gap-1.5 px-3 text-gray-300 hover:text-teal-300 sm:h-8 sm:w-auto sm:px-3 sm:text-xs' : 'min-h-[44px] gap-1.5 px-3 text-sm sm:min-h-0 sm:h-8 sm:text-xs'}
        >
          <BellPlus aria-hidden="true" className="h-4 w-4 sm:h-3.5 sm:w-3.5" />
          {iconOnly ? null : compact ? <><span className="sm:hidden">{t('alerts.quick.buttonShort')}</span><span className="hidden sm:inline">{t('alerts.quick.button')}</span></> : t('alerts.quick.button')}
        </Button>
      </PopoverTrigger>
      {/* align="end" + tope 92vw: con align="start" y w-80 fijo el panel
          nacía en el borde derecho del gatillo (a la derecha de la ficha) y
          el campo de precio quedaba recortado en móvil (auditorías 9/10/11).
          La cabecera con X es el cierre visible que no tenía (Escape ya
          cerraba por Radix). */}
      <PopoverContent align="end" collisionPadding={12} className="w-[min(92vw,20rem)] max-w-[calc(100vw-24px)] border-gray-700 bg-gray-900">
        <div className="mb-3 flex items-center justify-between gap-2">
          <span className="text-sm font-medium text-gray-200">{t('alerts.quick.button')}</span>
          <button
            type="button"
            aria-label={t('common.actions.close')}
            onClick={() => setOpen(false)}
            className="flex size-9 shrink-0 items-center justify-center rounded-lg text-gray-400 hover:bg-gray-800 hover:text-gray-200"
          >
            <X aria-hidden="true" className="h-4 w-4" />
          </button>
        </div>
        {openedOnce && <QuickAlertPopoverBody ticker={ticker} currency={currency} />}
      </PopoverContent>
    </Popover>
  );
}
