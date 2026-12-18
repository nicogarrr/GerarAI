import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useNativeNavDrawer } from '@/hooks/useNativeNavDrawer';

let dialog: HTMLDialogElement;
let trigger: HTMLButtonElement;
let closeButton: HTMLButtonElement;
let breakpoint: (() => void) | undefined;
let matches = false;
const onClose = vi.fn();
const show = vi.fn(function (this: HTMLDialogElement) { this.open = true; });
const close = vi.fn(function (this: HTMLDialogElement) {
    if (!this.open) return;
    this.open = false;
    this.dispatchEvent(new Event('close'));
});

beforeEach(() => {
    matches = false;
    breakpoint = undefined;
    vi.clearAllMocks();
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value: show });
    Object.defineProperty(HTMLDialogElement.prototype, 'close', { configurable: true, value: close });
    dialog = document.createElement('dialog');
    trigger = document.createElement('button');
    closeButton = document.createElement('button');
    dialog.append(closeButton);
    document.body.append(trigger, dialog);
    vi.stubGlobal('matchMedia', vi.fn(() => ({
        get matches() { return matches; },
        addEventListener: (_: string, cb: () => void) => { breakpoint = cb; },
        removeEventListener: vi.fn(),
    })));
});
afterEach(() => { dialog.remove(); trigger.remove(); });
const options = () => ({ active: true, onClose, dialogRef: { current: dialog }, closeButtonRef: { current: closeButton }, triggerRef: { current: trigger } });

describe('useNativeNavDrawer React wiring (not native focus/inert simulation)', () => {
    it('does nothing while inactive or without a mounted dialog', () => {
        const { rerender } = renderHook(({ active, mounted }) => useNativeNavDrawer({ ...options(), active, dialogRef: { current: mounted ? dialog : null } }), { initialProps: { active: false, mounted: true } });
        expect(show).not.toHaveBeenCalled();
        rerender({ active: true, mounted: false });
        expect(show).not.toHaveBeenCalled();
    });
    it('does not reopen an already-open dialog and ignores stale close events', () => {
        dialog.open = true;
        renderHook(() => useNativeNavDrawer(options()));
        expect(show).not.toHaveBeenCalled();
        act(() => { dialog.dispatchEvent(new Event('close')); });
        expect(onClose).not.toHaveBeenCalled();
    });
    it('uses native light-dismiss when supported and cleans up an open dialog', () => {
        Object.defineProperty(HTMLDialogElement.prototype, 'closedBy', { configurable: true, value: 'any' });
        try {
            const { unmount } = renderHook(() => useNativeNavDrawer(options()));
            expect(dialog.open).toBe(true);
            act(() => { breakpoint?.(); }); // Below md: no close.
            expect(dialog.open).toBe(true);
            unmount();
            expect(dialog.open).toBe(false);
            expect(onClose).not.toHaveBeenCalled();
        } finally { Reflect.deleteProperty(HTMLDialogElement.prototype, 'closedBy'); }
    });
    it('does not blur a visible invoker and uses the latest onClose', () => {
        vi.spyOn(trigger, 'getClientRects').mockReturnValue([{}] as unknown as DOMRectList);
        const next = vi.fn();
        const refs = options();
        const { rerender } = renderHook(({ cb }) => useNativeNavDrawer({ ...refs, onClose: cb }), { initialProps: { cb: onClose } });
        rerender({ cb: next });
        expect(show).toHaveBeenCalledTimes(1);
        trigger.focus();
        act(() => { dialog.close(); });
        expect(next).toHaveBeenCalledTimes(1);
        expect(onClose).not.toHaveBeenCalled();
        expect(document.activeElement).toBe(trigger);
    });
    it('closes at md and blurs an invoker hidden by the breakpoint', () => {
        renderHook(() => useNativeNavDrawer(options()));
        trigger.focus();
        matches = true;
        act(() => { breakpoint?.(); });
        expect(dialog.open).toBe(false);
        expect(document.activeElement).not.toBe(trigger);
        expect(onClose).toHaveBeenCalledTimes(1);
        act(() => { breakpoint?.(); });
        expect(onClose).toHaveBeenCalledTimes(1);
    });
    it('closes if the lazy drawer mounts after the viewport already crossed md', () => {
        matches = true;
        renderHook(() => useNativeNavDrawer(options()));
        expect(dialog.open).toBe(false);
        expect(onClose).toHaveBeenCalledTimes(1);
    });
    describe('cierre por fondo manual (siempre, con o sin closedby="any")', () => {
        // El fallback se instala siempre: exponer closedBy no garantiza
        // que el navegador honre el light-dismiss.
        // Rectángulo real para distinguir dentro/fuera (jsdom devuelve todo 0).
        const rect = { left: 100, right: 300, top: 100, bottom: 400 } as DOMRect;
        const dispatch = (type: string, x: number, y: number, pointerId = 1) => {
            const event = new MouseEvent(type, { clientX: x, clientY: y });
            Object.defineProperties(event, { pointerId: { value: pointerId }, isPrimary: { value: pointerId !== 2 } });
            act(() => { dialog.dispatchEvent(event); });
        };
        const down = (x: number, y: number) => dispatch('pointerdown', x, y);
        const up = (x: number, y: number) => dispatch('pointerup', x, y);
        beforeEach(() => { vi.spyOn(dialog, 'getBoundingClientRect').mockReturnValue(rect); });

        it('presión y suelta fuera cierran el drawer y propagan a React', () => {
            renderHook(() => useNativeNavDrawer(options()));
            down(50, 50);
            up(50, 50);
            expect(dialog.open).toBe(false);
            expect(onClose).toHaveBeenCalledTimes(1);
        });
        it.each([
            ['izquierda', 50, 150],
            ['derecha', 350, 150],
            ['arriba', 150, 50],
            ['abajo', 150, 450],
        ])('fuera por el borde %s con el resto dentro también cierra', (_borde, x, y) => {
            renderHook(() => useNativeNavDrawer(options()));
            down(x, y);
            up(x, y);
            expect(dialog.open).toBe(false);
            expect(onClose).toHaveBeenCalledTimes(1);
        });
        it('presión fuera pero suelta dentro NO cierra (arrastre de selección)', () => {
            renderHook(() => useNativeNavDrawer(options()));
            down(50, 50);
            up(150, 150);
            expect(dialog.open).toBe(true);
            expect(onClose).not.toHaveBeenCalled();
        });
        it('presión dentro y suelta fuera NO cierra (la intención manda en la presión)', () => {
            renderHook(() => useNativeNavDrawer(options()));
            down(150, 150);
            up(50, 50);
            expect(dialog.open).toBe(true);
            expect(onClose).not.toHaveBeenCalled();
        });
        it('no cierra al soltar otro dedo o después de cancelar el gesto', () => {
            renderHook(() => useNativeNavDrawer(options()));
            const pointer = (type: string, id: number) => dispatch(type, 50, 50, id);
            pointer('pointerdown', 1);
            pointer('pointerup', 2);
            expect(dialog.open).toBe(true);
            pointer('pointercancel', 1);
            pointer('pointerup', 1);
            expect(dialog.open).toBe(true);
            pointer('pointerdown', 3);
            pointer('pointerup', 3);
            expect(dialog.open).toBe(false);
            expect(onClose).toHaveBeenCalledTimes(1);
        });
        it('también cierra por fondo cuando closedBy existe (no depende del nativo)', () => {
            Object.defineProperty(HTMLDialogElement.prototype, 'closedBy', { configurable: true, value: 'any' });
            try {
                renderHook(() => useNativeNavDrawer(options()));
                down(50, 50);
                up(50, 50);
                expect(dialog.open).toBe(false);
                expect(onClose).toHaveBeenCalledTimes(1);
            } finally { Reflect.deleteProperty(HTMLDialogElement.prototype, 'closedBy'); }
        });
        it('al desmontar se retiran los listeners del fallback', () => {
            const { unmount } = renderHook(() => useNativeNavDrawer(options()));
            unmount();
            dialog.open = true;
            down(50, 50);
            up(50, 50);
            expect(dialog.open).toBe(true);
        });
    });
    it('supports absent optional controls', () => {
        renderHook(() => useNativeNavDrawer({ ...options(), closeButtonRef: { current: null }, triggerRef: { current: null } }));
        act(() => { dialog.close(); });
        expect(onClose).toHaveBeenCalledTimes(1);
    });
});
