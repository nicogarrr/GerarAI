'use client';

import { useId, useState } from 'react';

import { MutationForm } from '@/components/forms/MutationForm';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { useT, useLocale } from '@/lib/i18n/client';
import { setKnowledgeDocumentVisibilityResult } from '@/lib/actions/research-tools.actions';

const SELECT = 'h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 focus-visible:border-teal-400 focus-visible:outline-none md:text-sm';

/**
 * Compartir una tesis propia desde Biblioteca con confirmación explícita:
 * visibilidad (privada/comunidad), precio preparado opcional y qué pasa
 * al compartir (visible en Comunidad, legible y adoptable; de pago solo
 * resumen y precio, sin cobro todavía). Antes era un toque sin confirmar
 * y sin precio: compartir por error o gratis queriendo cobrar.
 */
export function ShareThesisForm({
  documentId,
  visibility,
  priceCents,
  className,
}: {
  documentId: number;
  visibility?: string;
  priceCents?: number | null;
  className?: string;
}) {
  const t = useT();
  const locale = useLocale();
  // Precio preparado en el formato del locale (CT-02: el parser del servidor
  // valida según el locale de la petición): la precarga debe re-parsear al
  // mismo céntimo sin editar, y el placeholder enseña ese mismo formato.
  const pricePlaceholder = locale === 'en' ? '9.00' : '9,00';
  const priceDefault = priceCents
    ? (priceCents / 100).toLocaleString(locale === 'en' ? 'en-US' : 'es-ES', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
    : '';
  const id = useId();
  const shared = visibility === 'community';
  const [choice, setChoice] = useState(shared ? 'community' : 'tenant_private');
  return (
    <details className={className}>
      <summary className="inline-flex min-h-11 cursor-pointer list-none items-center rounded-md px-3 text-sm text-gray-200 hover:bg-surface-2 [&::-webkit-details-marker]:hidden">
        {t('knowledge.shareCommunity')}
      </summary>
      <MutationForm
        action={setKnowledgeDocumentVisibilityResult.bind(null, documentId)}
        className="grid w-64 max-w-[80vw] gap-2 p-2"
        successMessage={t('knowledge.uploadSuccess')}
      >
        <label className="grid gap-1 text-sm text-gray-300" htmlFor={`${id}-visibility`}>
          {t('knowledge.visibilityLabel')}
          <select
            className={SELECT}
            defaultValue={choice}
            id={`${id}-visibility`}
            name="visibility"
            onChange={(event) => setChoice(event.target.value)}
          >
            <option value="tenant_private">{t('knowledge.visibilityPrivate')}</option>
            <option value="community">{t('knowledge.visibilityCommunity')}</option>
          </select>
        </label>
        {choice === 'community' ? (
          <>
            <label className="grid gap-1 text-sm text-gray-300" htmlFor={`${id}-price`}>
              {t('knowledge.pricePreparedLabel')}
              <Input
                className="h-11"
                defaultValue={priceDefault}
                id={`${id}-price`}
                inputMode="decimal"
                name="price_eur"
                placeholder={pricePlaceholder}
              />
            </label>
            <label className="flex items-start gap-2 text-sm leading-5 text-gray-300">
              <input className="mt-1 size-4 shrink-0" name="share_confirm" required type="checkbox" value="1" />
              <span>{t('knowledge.shareConfirm')}</span>
            </label>
          </>
        ) : null}
        <Button className="h-11 w-full" size="sm" type="submit">
          {choice === 'community' ? t('knowledge.shareCommunity') : t('knowledge.makePrivate')}
        </Button>
      </MutationForm>
    </details>
  );
}

/**
 * Campos de visibilidad/precio/confirmación del formulario de subida de
 * Biblioteca: el precio y la confirmación solo aparecen si se comparte.
 */
export function UploadVisibilityFields() {
  const t = useT();
  const locale = useLocale();
  const pricePlaceholder = locale === 'en' ? '9.00' : '9,00';
  const [choice, setChoice] = useState('tenant_private');
  return (
    <>
      <div>
        <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-visibility">{t('knowledge.visibilityLabel')}</label>
        <select
          className="h-11 w-full rounded-lg border border-gray-700/80 bg-surface-1/90 px-3 text-base text-gray-200 transition-colors focus-visible:border-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:text-sm"
          defaultValue="tenant_private"
          id="kw-visibility"
          name="visibility"
          onChange={(event) => setChoice(event.target.value)}
        >
          <option value="tenant_private">{t('knowledge.visibilityPrivate')}</option>
          <option value="community">{t('knowledge.visibilityCommunity')}</option>
        </select>
      </div>
      {choice === 'community' ? (
        <>
          <div>
            <label className="mb-1 block text-xs font-medium text-gray-400" htmlFor="kw-price">{t('knowledge.pricePreparedLabel')}</label>
            <Input className="h-11 w-full" id="kw-price" inputMode="decimal" name="price_eur" placeholder={pricePlaceholder} />
          </div>
          <label className="flex items-start gap-2 text-sm leading-5 text-gray-300 sm:col-span-2">
            <input className="mt-1 size-4 shrink-0" name="share_confirm" required type="checkbox" value="1" />
            <span>{t('knowledge.shareConfirm')}</span>
          </label>
        </>
      ) : null}
    </>
  );
}
