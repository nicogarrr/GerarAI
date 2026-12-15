'use client';

import { useEffect } from 'react';

import { TEXT_SIZE_COOKIE, type TextSize } from '@/lib/ui/text-size';

/**
 * Sincroniza el tamaño de letra de la cuenta con <html> y la cookie.
 * El layout raíz pinta desde la cookie (también en páginas públicas);
 * al entrar, si la cuenta trae otra elección (otro dispositivo), esta
 * manda y se refleja en la cookie para el siguiente primer pintado.
 */
export default function TextSizeSync({ size }: { size: TextSize }) {
  useEffect(() => {
    document.documentElement.dataset.textSize = size;
    document.cookie = `${TEXT_SIZE_COOKIE}=${size}; path=/; max-age=31536000; samesite=lax`;
  }, [size]);
  return null;
}
