'use client';

import { useEffect, useRef, useState, type ChangeEvent, type ComponentPropsWithoutRef } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';
import { useFormat, useT } from '@/lib/i18n/client';
import { cn } from '@/lib/utils';

// Límite real de subida: el backend acepta documentos de hasta 15 MB
// (MAX_DOCUMENT_BYTES) y next.config.ts admite bodies de server action de
// 16 MB para el multipart. Antes la UI cortaba en 4 MB lo que el motor
// acepta. Si el archivo supera el límite se avisa al elegirlo y se bloquea
// el envío del formulario (botones de submit deshabilitados + submit
// interceptado + validación nativa).
export const MAX_UPLOAD_MB = 15;

type FileUploadInputProps = Omit<ComponentPropsWithoutRef<'input'>, 'type' | 'onChange'> & {
  maxMB?: number;
};

export function FileUploadInput({ maxMB = MAX_UPLOAD_MB, className, id, name, ...props }: FileUploadInputProps) {
  const t = useT();
  const { formatNumber } = useFormat();
  const rootRef = useRef<HTMLDivElement>(null);
  const [warning, setWarning] = useState<string | null>(null);
  // F142: el texto del input file nativo («Choose File / No file chosen»)
  // lo fija el idioma del NAVEGADOR, no el de la app - en una interfaz
  // española se veía en inglés. El control real queda sr-only y el
  // disparador visible es nuestro, en español, con el nombre del archivo.
  const [fileName, setFileName] = useState<string | null>(null);
  const tooBig = warning !== null;
  const inputId = id ?? name ?? 'file-upload';
  const warningId = `${inputId}-limite`;

  function applyFile(target: HTMLInputElement) {
    const file = target.files?.[0];
    setFileName(file?.name ?? null);
    if (!file) {
      setWarning(null);
      target.setCustomValidity('');
      return;
    }
    const limitBytes = maxMB * 1024 * 1024;
    if (file.size > limitBytes) {
      const sizeMb = formatNumber(file.size / (1024 * 1024), {
        minimumFractionDigits: 1,
        maximumFractionDigits: 1,
      });
      const message = t('errors.upload.tooBig', { name: file.name, sizeMb, maxMB });
      setWarning(message);
      target.setCustomValidity(message);
      toast.warning(message);
    } else {
      setWarning(null);
      target.setCustomValidity('');
    }
  }

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    applyFile(event.target);
  }

  // Si el usuario elige el archivo ANTES de que React hidrate (p. ej. CI con
  // CPU justa: setInputFiles gana la carrera al bundle), el onChange nunca se
  // dispara pero el input nativo conserva el FileList. Al montar se sincroniza
  // el estado visible (nombre, aviso de tamaño y validez) con lo que el input
  // ya tiene (rojo F142 en investor-knowledge).
  useEffect(() => {
    const input = rootRef.current?.querySelector<HTMLInputElement>('input[type="file"]');
    if (!input?.files?.length) return;
    queueMicrotask(() => applyFile(input));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Bloquea el envío del formulario padre mientras el archivo supere el límite:
  // deshabilita sus botones de submit (marcados con data-upload-blocked para no
  // tocar los deshabilitados por otros motivos) e intercepta el submit
  // (cubre el envío con tecla Enter, que no pasa por el botón).
  useEffect(() => {
    const form = rootRef.current?.querySelector('input[type="file"]')?.closest('form');
    if (!form) return;
    const submits = Array.from(
      form.querySelectorAll<HTMLButtonElement | HTMLInputElement>(
        'button[type="submit"], input[type="submit"]'
      )
    );
    submits.forEach((el) => {
      if (tooBig) {
        if (!el.disabled) {
          el.disabled = true;
          el.dataset.uploadBlocked = '1';
        }
        el.setAttribute('aria-disabled', 'true');
      } else {
        if (el.dataset.uploadBlocked === '1') {
          el.disabled = false;
          delete el.dataset.uploadBlocked;
        }
        el.removeAttribute('aria-disabled');
      }
    });
    const onSubmit = (event: Event) => {
      if (tooBig) {
        event.preventDefault();
        event.stopPropagation();
        if (warning) toast.warning(warning);
      }
    };
    // F142: un reset del formulario padre (p. ej. MutationForm tras una
    // subida exitosa) limpia el input nativo pero NO el estado de React -
    // sin esto, el nombre del archivo anterior quedaba en pantalla sin
    // archivo seleccionado. El state se sincroniza con el reset.
    const onReset = () => {
      setFileName(null);
      setWarning(null);
      rootRef.current
        ?.querySelector<HTMLInputElement>('input[type="file"]')
        ?.setCustomValidity('');
    };
    form.addEventListener('submit', onSubmit, true);
    form.addEventListener('reset', onReset);
    return () => {
      form.removeEventListener('submit', onSubmit, true);
      form.removeEventListener('reset', onReset);
      submits.forEach((el) => {
        if (el.dataset.uploadBlocked === '1') {
          el.disabled = false;
          delete el.dataset.uploadBlocked;
        }
        el.removeAttribute('aria-disabled');
      });
    };
  }, [tooBig, warning]);

  return (
    <div ref={rootRef} className={cn('group w-full', className)}>
      {/* <input> nativo a propósito: ui/Input impone w-full/h-10/borde en la
          base y, con sr-only, el width:100% ganaba a width:1px (sr-only se
          ordena antes en el stylesheet), dejando una caja invisible al 100%
          que desbordaba en /research?view=documents y /knowledge?tab=subir
          (F303). */}
      <input
        {...props}
        id={inputId}
        name={name}
        type="file"
        aria-invalid={tooBig}
        aria-describedby={warningId}
        className="sr-only"
        onChange={handleChange}
      />
      <div className="flex min-h-[44px] items-center gap-3">
        <label
          htmlFor={inputId}
          className={cn(
            'inline-flex min-h-11 cursor-pointer items-center rounded-md border border-gray-700 bg-gray-900 px-3 py-2 text-sm font-medium text-gray-200 hover:border-gray-500 hover:text-white group-has-[:focus-visible]:outline-2 group-has-[:focus-visible]:outline-offset-2 group-has-[:focus-visible]:outline-teal-400',
            warning ? 'border-red-500' : null,
          )}
        >
          {t('errors.upload.choose')}
        </label>
        <span className="truncate text-sm text-gray-400">{fileName ?? t('errors.upload.noFile')}</span>
      </div>
      {warning ? (
        <p id={warningId} role="alert" className="mt-1 text-xs text-red-400">
          {warning} El envío está bloqueado hasta que elijas un archivo válido.
        </p>
      ) : (
        <p id={warningId} className="mt-1 text-xs text-gray-500">
          Máximo {maxMB} MB.
        </p>
      )}
    </div>
  );
}
