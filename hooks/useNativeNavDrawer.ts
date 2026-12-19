import { useEffect, useRef, type RefObject } from 'react';

type NativeNavDrawerOptions = {
    /** Mientras sea true el drawer esta abierto y el comportamiento activo. */
    active: boolean;
    onClose: () => void;
    dialogRef: RefObject<HTMLDialogElement | null>;
    closeButtonRef: RefObject<HTMLButtonElement | null>;
    triggerRef: RefObject<HTMLButtonElement | null>;
    /** Media query que oculta el disparador de este drawer. */
    desktopQuery?: string;
};

/**
 * Comportamiento del drawer de navegación móvil sobre <dialog> NATIVO modal
 * (guía Modern Web Guidance, dialog regla 1). El navegador aporta lo que la
 * versión anterior reconstruía a mano en useNavDrawer: página inerte, foco
 * contenido, top layer, Esc (cancel -> close) y devolución del foco al
 * disparador. Aquí solo queda lo que el navegador NO hace:
 *
 * - abrir con showModal() al montar y propagar el cierre nativo a React
 *   (evento 'close' -> onClose, que desmonta el componente);
 * - cerrar al cruzar el breakpoint de escritorio (un modal
 *   nativo invisible no puede quedar activo);
 * - cierre por fondo SIEMPRE, tambien donde closedby="any" existe: el
 *   atributo se pone como mejora, pero el cierre no puede depender de
 *   que el navegador lo honre (exponer la propiedad no garantiza el
 *   light-dismiss; si no lo hace, tocar fuera no cerraba el menu). Se
 *   mide la posición del puntero, no el target - el propio <dialog> es
 *   target de su padding y de los huecos entre sus hijos. Cerrar dos
 *   veces (fondo manual + nativo) es inocuo: close() sobre un dialog
 *   cerrado no hace nada y onClose se notifica una sola vez;
 * - foco inicial en el botón de cerrar (paridad con la versión manual).
 *
 * No se modifica el scroll del body: la contención va en CSS con
 * overscroll-behavior como mejora progresiva, sin retirar la barra raíz.
 * El top layer bloquea interacción, pero no garantiza scroll lock en Safari.
 *
 * Sin directiva 'use client': un hook la hereda del componente que lo usa.
 */
export function useNativeNavDrawer({
    active, onClose, dialogRef, closeButtonRef, triggerRef,
    desktopQuery = '(min-width: 768px)',
}: NativeNavDrawerOptions): void {
    // onClose puede cambiar de identidad entre renders del padre; el efecto
    // solo se reejecuta al abrir/cerrar, nunca a mitad de una interacción.
    const onCloseRef = useRef(onClose);
    useEffect(() => {
        onCloseRef.current = onClose;
    });

    useEffect(() => {
        if (!active) return;
        const dialog = dialogRef.current;
        if (!dialog) return;

        // closedby se lee al abrir: debe estar puesto ANTES de showModal.
        // React todavía no tipa el atributo; setAttribute evita el cast.
        dialog.setAttribute('closedby', 'any');
        if (!dialog.open) dialog.showModal();

        // Cierre nativo (Esc, gesto atrás, backdrop con closedby o fallback,
        // breakpoint): se propaga a React, que desmonta el drawer. Si el
        // cierre fue por resize a escritorio el disparador está oculto y el foco no
        // puede quedar en un elemento invisible (#1076): se suelta al documento.
        // Una sola notificacion por apertura: el cierre manual (fondo,
        // breakpoint) avisa en sincrono sin esperar al evento nativo
        // 'close' (encolado como tarea; si se pierde en una navegacion
        // el estado React quedaba abierto y el menu no cerraba), y el
        // evento que llegue despues no vuelve a avisar.
        let notified = false;
        const notifyClose = () => {
            if (notified) return;
            notified = true;
            const trigger = triggerRef.current;
            if (trigger && trigger.getClientRects().length === 0) {
                (document.activeElement as HTMLElement | null)?.blur?.();
            }
            onCloseRef.current();
        };
        const onNativeClose = () => {
            // Ignore an old queued close event after a StrictMode reopen.
            if (dialog.open) return;
            notifyClose();
        };
        dialog.addEventListener('close', onNativeClose);

        // Cierre por fondo manual siempre (ver cabecera), exigiendo
        // presión Y suelta fuera (un arrastre de selección que termina
        // en el fondo no despide el drawer).
        const outside = (e: PointerEvent) => {
            const r = dialog.getBoundingClientRect();
            return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
        };
        // No mezclar la presión de un dedo con la suelta de otro, ni
        // reutilizar una presión cancelada al comenzar el scroll táctil.
        let pressedPointer: number | null = null;
        const onDown = (e: PointerEvent) => {
            // isPrimary === false: un puntero secundario real; undefined
            // (evento sintético sin PointerEvent) cuenta como primario.
            if (e.button !== 0 || e.isPrimary === false || pressedPointer !== null) return;
            if (outside(e)) pressedPointer = e.pointerId;
        };
        const onCancel = (e: PointerEvent) => {
            if (pressedPointer === e.pointerId) pressedPointer = null;
        };
        const onUp = (e: PointerEvent) => {
            if (pressedPointer !== e.pointerId) return;
            pressedPointer = null;
            if (outside(e)) {
                dialog.close();
                notifyClose();
            }
        };
        dialog.addEventListener('pointerdown', onDown);
        dialog.addEventListener('pointerup', onUp);
        dialog.addEventListener('pointercancel', onCancel);
        const removeLightDismiss = () => {
            dialog.removeEventListener('pointerdown', onDown);
            dialog.removeEventListener('pointerup', onUp);
            dialog.removeEventListener('pointercancel', onCancel);
        };

        // Cuando desaparece el disparador, no puede quedar un modal invisible.
        const mq = window.matchMedia(desktopQuery);
        const onBreakpoint = () => {
            if (mq.matches && dialog.open) {
                dialog.close();
                notifyClose();
            }
        };
        mq.addEventListener('change', onBreakpoint);

        // showModal enfoca el diálogo; la paridad con la versión anterior pide
        // el foco en el botón de cerrar (primer control del panel).
        closeButtonRef.current?.focus();
        // The lazy chunk can arrive after the viewport already crossed the breakpoint.
        onBreakpoint();

        return () => {
            mq.removeEventListener('change', onBreakpoint);
            removeLightDismiss();
            dialog.removeEventListener('close', onNativeClose);
            if (dialog.open) dialog.close();
        };
    }, [active, desktopQuery, dialogRef, closeButtonRef, triggerRef]);
}
