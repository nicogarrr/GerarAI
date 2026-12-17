'use client';

import dynamic from 'next/dynamic';
import type { Appearance } from '@/lib/ui/appearance';

// Sonner (~34 KB min / ~10 KB gzip) no hace falta para pintar la página:
// el Toaster se carga tras la hidratación como chunk diferido. Cuando una
// ruta llama a `toast()`, el runtime comparte el mismo módulo ya cargado.
const Toaster = dynamic(() => import('./sonner').then((m) => m.Toaster), { ssr: false });

export default function LazyToaster({ appearance = 'dark' }: { appearance?: Appearance }) {
  return <Toaster theme={appearance} />;
}
