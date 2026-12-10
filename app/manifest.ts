import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: '/',
    name: 'GerarAI — Research OS de inversión',
    short_name: 'GerarAI',
    description: 'Tu memoria de inversor a largo plazo: tesis, alertas y cartera.',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    orientation: 'portrait',
    background_color: '#0a0a0b',
    theme_color: '#0a0a0b',
    lang: 'es',
    dir: 'ltr',
    categories: ['finance', 'business'],
    icons: [
      { src: '/assets/icons/icon-192.png', sizes: '192x192', type: 'image/png', purpose: 'any' },
      { src: '/assets/icons/icon-512.png', sizes: '512x512', type: 'image/png', purpose: 'any' },
      {
        src: '/assets/icons/icon-maskable-192.png',
        sizes: '192x192',
        type: 'image/png',
        purpose: 'maskable',
      },
      {
        src: '/assets/icons/icon-maskable-512.png',
        sizes: '512x512',
        type: 'image/png',
        purpose: 'maskable',
      },
    ],
    // Capturas REALES de /metodologia (página pública, sin datos de usuario),
    // tomadas con viewport 390x844 (móvil) y 1920x1080 (escritorio).
    screenshots: [
      {
        src: '/assets/screenshots/metodologia-narrow.png',
        sizes: '390x844',
        type: 'image/png',
        form_factor: 'narrow',
        label: 'Metodología de GerarAI en móvil',
      },
      {
        src: '/assets/screenshots/metodologia-wide.png',
        sizes: '1920x1080',
        type: 'image/png',
        form_factor: 'wide',
        label: 'Metodología de GerarAI en escritorio',
      },
    ],
  };
}
