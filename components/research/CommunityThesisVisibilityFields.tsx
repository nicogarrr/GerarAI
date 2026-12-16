'use client';

import { useEffect, useRef, useState } from 'react';

import { useT } from '@/lib/i18n/client';

const INPUT = 'h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm';

export type CommunityThesisVisibility = 'private' | 'public' | 'paid';

/**
 * Visibilidad con solo los campos que esa visibilidad exige: en
 * privada (el defecto al subir) no hay precio que rellenar ni
 * confirmación larga que marcar — el servidor tampoco los pide —;
 * el precio solo aparece en «de pago» y la confirmación solo al
 * compartir. Antes ambos campos salían siempre y un precio escrito
 * en una tesis privada rebotaba con error tras enviar.
 */
export function CommunityThesisVisibilityFields({
  initialVisibility = 'private',
  initialPrice = '',
  compact = false,
}: {
  initialVisibility?: CommunityThesisVisibility;
  initialPrice?: string;
  compact?: boolean;
}) {
  // Una nueva lectura del servidor puede cambiar la visibilidad o el
  // precio sin desmontar la tarjeta. No arrastres entonces el borrador
  // anterior ni su confirmación. Un render sin cambios sí los conserva.
  return (
    <VisibilityEditor
      key={`${initialVisibility}:${initialPrice}`}
      initialVisibility={initialVisibility}
      initialPrice={initialPrice}
      compact={compact}
    />
  );
}

function VisibilityEditor({ initialVisibility, initialPrice, compact }: {
  initialVisibility: CommunityThesisVisibility;
  initialPrice: string;
  compact: boolean;
}) {
  const t = useT();
  const [visibility, setVisibility] = useState<CommunityThesisVisibility>(initialVisibility);
  const [price, setPrice] = useState(initialPrice);
  const selectRef = useRef<HTMLSelectElement>(null);

  // MutationForm resetea el formulario al subir bien: sin esto el
  // estado seguiría en «de pago» con el precio ya borrado.
  useEffect(() => {
    const form = selectRef.current?.closest('form');
    if (!form) return;
    const reset = () => {
      setVisibility(initialVisibility);
      setPrice(initialPrice);
    };
    form.addEventListener('reset', reset);
    return () => form.removeEventListener('reset', reset);
  }, [initialVisibility, initialPrice]);

  const label = compact
    ? 'grid min-w-0 flex-1 basis-40 gap-1 text-sm text-gray-300'
    : 'grid gap-1 text-sm text-gray-300';

  return (
    <>
      <label className={label}>
        {t('research.communityTheses.visibilityLabel')}
        <select
          ref={selectRef}
          className={INPUT}
          name="visibility"
          value={visibility}
          onChange={(event) => setVisibility(event.target.value as CommunityThesisVisibility)}
        >
          <option value="private">{t('research.communityTheses.private')}</option>
          <option value="public">{t('research.communityTheses.public')}</option>
          <option value="paid">{t('research.communityTheses.paid')}</option>
        </select>
      </label>
      {visibility === 'paid' ? (
        <label className={label}>
          {t('research.communityTheses.priceLabel')}
          <input
            autoComplete="off"
            className={INPUT}
            inputMode="decimal"
            name="price_eur"
            pattern="(?:[0-9]+(?:[.,][0-9]{1,2})?|[0-9]{1,3}(?:\.[0-9]{3})+(?:,[0-9]{1,2})?)"
            placeholder="9,00"
            required
            value={price}
            onChange={(event) => setPrice(event.target.value)}
          />
        </label>
      ) : null}
      {visibility !== 'private' ? (
        <label className={`flex min-h-11 items-center gap-2 text-sm leading-5 text-gray-300 ${compact ? 'min-w-0 flex-1 basis-64' : 'sm:col-span-2'}`}>
          {/* Solo se confirma la pareja elegida, no el siguiente precio o audiencia. */}
          <input
            key={`${visibility}:${price}`}
            className="size-5 shrink-0" name="share_confirm" required type="checkbox" value="1"
          />
          <span>{t('research.communityTheses.shareConfirm')}</span>
        </label>
      ) : null}
    </>
  );
}
