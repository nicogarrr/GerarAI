/**
 * Fachada perezosa de sonner para componentes del shell (header, menús):
 * `import { toast } from 'sonner'` mete la librería (~20 KB min) en el chunk
 * de primera carga de quien la importa; aquí sonner se carga la primera vez
 * que se muestra un toast y las llamadas previas se descartan solo si la
 * importación falla (el toast simplemente no aparece, sin romper la acción).
 *
 * Para mensajes de error accionables con clasificación de causa usa
 * `showErrorToast` de `@/lib/toast` (que sigue importando sonner directo:
 * sus llamadores ya cargan sonner por otros caminos).
 */
import type { ExternalToast } from 'sonner';

type SonnerModule = typeof import('sonner');

let pending: Promise<SonnerModule> | null = null;

function loadSonner(): Promise<SonnerModule> {
  if (!pending) {
    pending = import('sonner');
    // Si la descarga falla (red), el siguiente toast reintenta la importación.
    pending.catch(() => { pending = null; });
  }
  return pending;
}

type ToastMethod = (message: string, options?: ExternalToast) => void;

function defer(call: (toast: SonnerModule['toast']) => void): void {
  void loadSonner().then((mod) => call(mod.toast)).catch(() => {});
}

export const lazyToast: {
  success: ToastMethod;
  error: ToastMethod;
  info: ToastMethod;
  warning: ToastMethod;
} = {
  success: (message, options) => defer((toast) => toast.success(message, options)),
  error: (message, options) => defer((toast) => toast.error(message, options)),
  info: (message, options) => defer((toast) => toast.info(message, options)),
  warning: (message, options) => defer((toast) => toast.warning(message, options)),
};
