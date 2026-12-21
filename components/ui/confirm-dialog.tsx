'use client';

import { useRef } from 'react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

/**
 * Confirmación compartida: sustituye window.confirm (alerta nativa del SO,
 * sin el estilo de la app y bloqueante en iOS) por el diálogo Radix común.
 * Controlado: el llamador guarda qué elemento se está confirmando y ejecuta
 * la acción en `onConfirm`. `tone="destructive"` pinta el botón en rojo;
 * para confirmaciones neutras (p. ej. una descarga) usa `tone="default"`.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel = 'Eliminar',
  cancelLabel = 'Cancelar',
  tone = 'destructive',
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  tone?: 'destructive' | 'default';
  onConfirm: () => void;
}) {
  const opener = useRef<HTMLElement | null>(null);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        className="max-w-md"
        onOpenAutoFocus={() => {
          const focused = document.activeElement;
          opener.current = focused instanceof HTMLElement && focused !== document.body ? focused : null;
        }}
        onCloseAutoFocus={(event) => {
          // Este diálogo controlado no tiene DialogTrigger dentro de Radix.
          event.preventDefault();
          const target = opener.current;
          opener.current = null;
          // Otro diálogo o la acción de cierre pueden haber movido ya el foco.
          if (document.activeElement !== document.body) return;
          if (target?.isConnected) {
            target.focus({ preventScroll: true });
            if (document.activeElement === target) return;
          }
          // Si la fila se desmontó o el disparador quedó deshabilitado, volver al contenido.
          document.getElementById('content')?.focus({ preventScroll: true });
        }}
      >
        <DialogHeader>
          <DialogTitle className="text-ink-heading">{title}</DialogTitle>
          <DialogDescription className="text-foreground">{description}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {cancelLabel}
          </Button>
          <Button
            type="button"
            variant={tone === 'destructive' ? 'destructive' : 'default'}
            onClick={() => {
              onOpenChange(false);
              onConfirm();
            }}
          >
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
