'use client';

import { useEffect } from 'react';
import { lazyToast as toast } from '@/lib/lazy-toast';

import { useT } from '@/lib/i18n/client';
import { reloadUpdatedPage } from '@/lib/pwa/reload-updated-page';
import { dismissSwUpdate, dismissSwUpdateUnknown, isSwUpdateDismissed, isSwUpdateDismissalUnknownActive, requestWaitingWorkerVersion } from '@/lib/pwa/sw-update-dismissal';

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
        let activateHere: ServiceWorker | null = null;
        const onControllerChange = () => {
            if (!activateHere || swc.controller !== activateHere) return;
            activateHere = null;
            reloadUpdatedPage();
        };
        swc.addEventListener?.('controllerchange', onControllerChange);

        let disposed = false;
        let watched: ServiceWorkerRegistration | null = null;
        let onUpdateFound: (() => void) | null = null;
        let onVisibility: (() => void) | null = null;
        let lastUpdateCheck = 0;
        // Cada worker con su handler: si en la vida del efecto hay varios
        // updatefound, TODOS se desenganchan en la limpieza, no solo el último.
        const stateListeners = new Map<ServiceWorker, () => void>();
        let prompting: ServiceWorker | null = null;
        const attachWorker = (worker: ServiceWorker, registration: ServiceWorkerRegistration) => {
            if (stateListeners.has(worker)) return;
            const onStateChange = () => {
                if (worker.state === 'installed' && registration.waiting === worker && swc.controller) {
                    void promptUpdate(registration);
                }
            };
            stateListeners.set(worker, onStateChange);
            worker.addEventListener('statechange', onStateChange);
        };

        const promptUpdate = async (registration: ServiceWorkerRegistration) => {
            const worker = registration.waiting;
            if (disposed || !worker || !swc.controller || worker === prompting) return;
            prompting = worker;
            const controller = swc.controller;
            const version = await requestWaitingWorkerVersion(worker);
            if (disposed || registration.waiting !== worker || swc.controller !== controller || prompting !== worker) return;
            // Sin versión (el worker no contestó en 350 ms) el descarte sin
            // versión con caducidad corta también suprime el aviso: si no,
            // «Ahora no» no persistía nada y el aviso reaparecía en la
            // siguiente carga (re-auditoría A10).
            if (version ? isSwUpdateDismissed(version) : isSwUpdateDismissalUnknownActive()) return;
            toast.message(t('ui.pwa.updateAvailable'), {
                id: UPDATE_TOAST_ID,
                duration: Infinity,
                // Posición propia, no top-center: arriba en el centro el
                // aviso tapaba la cabecera y cubría el buscador (auditorías
                // 9/10/11 y listón 0.7); abajo no tapa ni el buscador ni las
                // acciones de la cabecera. Solo este toast se mueve: el resto
                // sigue en top-center (posición global del Toaster). En móvil
                // la tira inferior queda cubierta mientras el aviso está
                // visible, pero es descartable y aparece como mucho una vez
                // por versión del SW. Sonner 2.x admite position por toast
                // (ExternalToast) y lazyToast la pasa tal cual.
                position: 'bottom-center',
                action: {
                    label: t('ui.pwa.updateAction'),
                    onClick: () => {
                        if (disposed || registration.waiting !== worker || swc.controller !== controller) return;
                        activateHere = worker;
                        worker.postMessage({ type: 'SKIP_WAITING' });
                    },
                },
                cancel: {
                    label: t('ui.pwa.updateDismiss'),
                    onClick: () => {
                        if (!disposed && registration.waiting === worker && swc.controller === controller) {
                            if (version) dismissSwUpdate(version);
                            else dismissSwUpdateUnknown();
                        }
                    },
                },
            });
        };

        const watch = (registration: ServiceWorkerRegistration) => {
            if (disposed) return;
            watched = registration;
            // Actualización ya descargada y en espera al abrir la app.
            if (registration.waiting && swc.controller) {
                void promptUpdate(registration);
            }
            // Un worker ya instalándose al (re)ejecutarse el efecto —p.ej.
            // cambio de locale durante la descarga— también necesita su
            // statechange: su updatefound ya se disparó y no se repetirá.
            if (registration.installing) attachWorker(registration.installing, registration);
            onUpdateFound = () => {
                const worker = registration.installing;
                if (!worker) return;
                attachWorker(worker, registration);
            };
            registration.addEventListener?.('updatefound', onUpdateFound);
            // Al volver a la pestaña se pide la versión nueva del SW en vez de
            // esperar al chequeo de 24 h del navegador: una app que vive
            // instalada y siempre abierta no navega, y sin esto las mejoras
            // tardan un día en llegar. Cortafuegos de 60 s para no martillear
            // la red si el usuario alterna pestañas sin parar.
            onVisibility = () => {
                if (document.visibilityState !== 'visible') return;
                const now = Date.now();
                if (now - lastUpdateCheck < 60_000) return;
                lastUpdateCheck = now;
                void registration.update?.().catch(() => {});
            };
            document.addEventListener?.('visibilitychange', onVisibility);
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
            if (onVisibility) document.removeEventListener?.('visibilitychange', onVisibility);
            for (const [worker, handler] of stateListeners) {
                worker.removeEventListener?.('statechange', handler);
            }
            stateListeners.clear();
        };
    }, [t]);
    return null;
}
