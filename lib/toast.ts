/**
 * Toasts de error accionables para componentes de cliente.
 *
 * Clasifica la causa del error (motor caído, duplicado, validación...) con
 * `classifyError` y traduce el mensaje con `getFriendlyErrorMessage`; cuando
 * el fallo es recuperable añade la acción "Reintentar" al toast.
 *
 * Pasa por `lazyToast` (sonner diferido): quien muestra solo errores no mete
 * sonner en su chunk de primera carga.
 */
import { lazyToast } from '@/lib/lazy-toast';
import {
  classifyError,
  getFriendlyErrorMessage,
  type ErrorCause,
} from '@/lib/types/errors';
import { documentLocale, type Locale } from '@/lib/i18n/locale';
import { createTranslator } from '@/lib/i18n/translate';

export interface ErrorToastOptions {
  /** Se ejecuta con el botón "Reintentar" (causas `offline` y `rate_limited`: reintento manual, nunca automático tras un 429) */
  onRetry?: () => void | Promise<void>;
  /** Mensaje específico para el caso "ya existe / duplicado" */
  duplicateMessage?: string;
  /** Toast de éxito a mostrar cuando el reintento funciona */
  successMessage?: string;
  /** Idioma del aviso; por defecto, el de la página (`<html lang>`). */
  locale?: Locale;
}

export function showErrorToast(error: unknown, options: ErrorToastOptions = {}): ErrorCause {
  const cause = classifyError(error);
  const locale = options.locale ?? documentLocale();
  const t = createTranslator(locale);
  const message = getFriendlyErrorMessage(error, {
    duplicateMessage: options.duplicateMessage,
    locale,
  });

  if (cause === 'duplicate') {
    lazyToast.info(message);
    return cause;
  }

  if (cause === 'stale') {
    lazyToast.error(message, {
      action: {
        label: t('errors.friendly.reload'),
        onClick: () => window.location.reload(),
      },
    });
    return cause;
  }

  const retry =
    (cause === 'offline' || cause === 'rate_limited') && options.onRetry
      ? {
          label: t('common.actions.retry'),
          onClick: () => {
            void Promise.resolve()
              .then(() => options.onRetry?.())
              .then(() => {
                if (options.successMessage) lazyToast.success(options.successMessage);
              })
              .catch((error: unknown) => {
                showErrorToast(error, options);
              });
          },
        }
      : undefined;

  lazyToast.error(message, retry ? { action: retry } : undefined);
  return cause;
}
