/**
 * Fachada perezosa de sonner para componentes del shell (header, menús):
 * `import { toast } from 'sonner'` mete la librería (chunk medido: 34,7 KB
 * min / 9,8 KB gzip) en la primera carga de quien la importa; aquí sonner se
 * carga la primera vez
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

function call(method: 'success' | 'error' | 'info' | 'warning'): ToastMethod {
  // Sin segundo argumento cuando no hay opciones: misma firma que sonner
  // (toast.info(msg) y toast.info(msg, undefined) no son llamadas iguales).
  return (message, options) => defer((toast) =>
    options === undefined ? toast[method](message) : toast[method](message, options));
}

export const lazyToast: {
  message: ToastMethod;
  success: ToastMethod;
  error: ToastMethod;
  info: ToastMethod;
  warning: ToastMethod;
} = {
  // `toast(msg)` de sonner (aviso neutro, p. ej. el de actualización del SW).
  message: (message, options) => defer((toast) =>
    options === undefined ? toast(message) : toast(message, options)),
  success: call('success'),
  error: call('error'),
  info: call('info'),
  warning: call('warning'),
};
