import type { MetadataRoute } from 'next';

export default function manifest(): MetadataRoute.Manifest {
  return {
    id: '/',
    name: 'GerarAI — Research OS de inversión',
    short_name: 'GerarAI',
    description: 'Tu memoria de inversor para cualquier plazo —intradía, corto, medio o largo—: tesis, alertas y cartera.',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    orientation: 'portrait',
    background_color: '#0a0a0b',
    theme_color: '#0a0a0b',
    lang: 'es',
    dir: 'ltr',
    categories: ['finance', 'business'],
    // Abrir un acceso directo o una notificación reutiliza la ventana ya
    // abierta en vez de apilar otra instancia de la app instalada.
    launch_handler: { client_mode: 'navigate-existing' },
    // Pulsación larga sobre el icono (Android/Windows; iOS lo ignora):
    // los tres recorridos diarios sin pasar por la portada.
    shortcuts: [
      {
        name: 'Mi cartera',
        short_name: 'Cartera',
        description: 'Posiciones, peso y efectivo de tu cartera',
        url: '/portfolio',
        icons: [{ src: '/assets/icons/icon-192.png', sizes: '192x192', type: 'image/png' }],
      },
      {
        name: 'Alertas',
        short_name: 'Alertas',
        description: 'Avisos de tesis, resultados y macro',
        url: '/alerts',
        icons: [{ src: '/assets/icons/icon-192.png', sizes: '192x192', type: 'image/png' }],
      },
      {
        name: 'Buscar empresa',
        short_name: 'Buscar',
        description: 'Busca una empresa y abre su ficha',
        url: '/search',
        icons: [{ src: '/assets/icons/icon-192.png', sizes: '192x192', type: 'image/png' }],
      },
    ],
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
