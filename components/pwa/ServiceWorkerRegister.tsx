'use client';

import { useEffect } from 'react';
import { toast } from 'sonner';

import { useT } from '@/lib/i18n/client';

/**
 * Service worker (app shell + fallback offline). Solo en build de producción
 * (lo decide el layout): en dev las cachés del SW estorban al hot-reload.
 *
 * Antes era un `<script dangerouslySetInnerHTML>` inline en el layout raíz:
 * el último script inline de la app. Con la CSP de `script-src` sin
 * 'unsafe-inline' (nonce por middleware) habría que noncearlo a mano; como
 * componente cliente pasa a ser parte del bundle y hereda la confianza del
 * bootstrap nonceado vía 'strict-dynamic'. El registro ocurre en cuanto
 * hidrata el cliente en vez de esperar al evento `load`: mismo efecto (el
 * registro es asíncrono y no bloquea) y menos código.
 *
 * Actualización de versión: el SW nuevo se instala en espera por diseño
 * (public/sw.js no hace skipWaiting salvo kill-switch). Aquí se detecta ese
 * SW en espera —ya descargado al volver a la app, o instalándose ahora con
 * una versión vieja controlando la pestaña— y se ofrece «Actualizar»: la
 * pestaña que acepta manda SKIP_WAITING y se recarga cuando el SW nuevo toma
 * el control (controllerchange). Las demás pestañas no se tocan: sus
 * navegaciones ya van a red y los estáticos son inmutables con hash, así que
 * convivir un rato con el SW viejo es coherente. La primera instalación (sin
 * controller previo) nunca avisa: no es una actualización.
 */
const UPDATE_TOAST_ID = 'sw-update-available';

export default function ServiceWorkerRegister() {
    const t = useT();
    useEffect(() => {
        if (!('serviceWorker' in navigator)) return;
        // Capturado una vez: si otro efecto/test reemplaza navigator.serviceWorker,
        // la limpieza sigue quitando el listener del MISMO contenedor.
        const swc = navigator.serviceWorker;
        // Solo true tras pulsar «Actualizar» AQUÍ: una pestaña que no aceptó
        // no se recarga sola (puede tener un formulario a medias).
        let activateHere = false;
        const onControllerChange = () => {
            if (!activateHere) return;
            activateHere = false;
            window.location.reload();
        };
        swc.addEventListener?.('controllerchange', onControllerChange);

        let disposed = false;
        let watched: ServiceWorkerRegistration | null = null;
        let watchedWorker: ServiceWorker | null = null;
        let onUpdateFound: (() => void) | null = null;
        let onStateChange: (() => void) | null = null;

        const promptUpdate = (registration: ServiceWorkerRegistration) => {
            toast(t('ui.pwa.updateAvailable'), {
                id: UPDATE_TOAST_ID,
                duration: Infinity,
                action: {
                    label: t('ui.pwa.updateAction'),
                    onClick: () => {
                        const waiting = registration.waiting;
                        if (!waiting) return;
                        activateHere = true;
                        waiting.postMessage({ type: 'SKIP_WAITING' });
                    },
                },
                cancel: {
                    label: t('ui.pwa.updateDismiss'),
                    onClick: () => {},
                },
            });
        };

        const watch = (registration: ServiceWorkerRegistration) => {
            if (disposed) return;
            watched = registration;
            // Actualización ya descargada y en espera al abrir la app.
            if (registration.waiting && swc.controller) {
                promptUpdate(registration);
            }
            onUpdateFound = () => {
                const worker = registration.installing;
                if (!worker) return;
                watchedWorker = worker;
                onStateChange = () => {
                    if (worker.state === 'installed' && swc.controller) {
                        promptUpdate(registration);
                    }
                };
                worker.addEventListener('statechange', onStateChange);
            };
            registration.addEventListener?.('updatefound', onUpdateFound);
        };

        swc.register('/sw.js')
            .then(watch)
            .catch(() => {});
        return () => {
            // El efecto se reejecuta si cambia el locale (t): sin quitar los
            // listeners del registro y del worker, cada cambio apilaba una
            // copia y el aviso (y el recuento de listeners) crecía solo.
            disposed = true;
            swc.removeEventListener?.('controllerchange', onControllerChange);
            if (watched && onUpdateFound) watched.removeEventListener?.('updatefound', onUpdateFound);
            if (watchedWorker && onStateChange) watchedWorker.removeEventListener?.('statechange', onStateChange);
        };
    }, [t]);
    return null;
}
