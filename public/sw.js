/*
 * GerarAI — service worker mínimo y honesto.
 *
 * SIN LECTURA OFFLINE: no existe ninguna página pública offline en la app
 * (todo exige sesión y datos vivos de mercado), así que NADA autenticado se
 * cachea: ni '/' (redirige a sign-in o sirve datos por usuario), ni server
 * actions, ni /api/*, ni respuestas con cabecera Set-Cookie. Cachear '/'
 * serviría la sesión de otro usuario o un shell roto: queda prohibido aquí.
 *
 * Alcance deliberado:
 *   1) Caché runtime de estáticos inmutables (/_next/static/, /assets/).
 *   2) Fallback offline: toda navegación que falle por red recibe una página
 *      sintética «sin conexión» que pide reconectar. No pretende ser lectura
 *      offline: lo documenta en el propio mensaje.
 *
 * Versionado y kill-switch: un SW mal cacheado rompe deploys, así que el
 * nombre de la caché lleva la versión y cada cambio del SW sube SW_VERSION
 * (el byte-diff es lo que hace que el navegador instale la nueva). Si un SW
 * desplegado rompe prod: sube SW_VERSION con KILL_SWITCH = true — al
 * instalarse salta la espera, en activate borra TODAS las cachés y se
 * desregistra a sí mismo, y la app queda sin SW (las páginas controladas lo
 * sueltan al recargar). Para reactivarlo, despliega otra versión con false:
 * ServiceWorkerRegister lo vuelve a registrar en cada carga.
 */
const SW_VERSION = '2026-12-15.1';
const KILL_SWITCH = false;
const CACHE = `cavaai-static-${SW_VERSION}`;
// El aviso offline sigue el idioma del navegador (Accept-Language de la
// navegación): la app es es/en y un usuario en inglés no debe caer en un
// aviso solo en español justo cuando pierde la red. Sin cabecera o con
// cualquier otro idioma, español (idioma por defecto del producto).
const OFFLINE_COPY = {
  es: {
    title: 'GerarAI — sin conexión',
    heading: 'Sin conexión',
    body: 'GerarAI necesita red para leer tus tesis y datos de mercado.<br>Sin lectura offline: reconecta y vuelve a intentarlo.',
    retry: 'Reintentar',
  },
  en: {
    title: 'GerarAI — offline',
    heading: 'You are offline',
    body: 'GerarAI needs a network connection to read your theses and market data.<br>No offline reading: reconnect and try again.',
    retry: 'Retry',
  },
};

function offlineHtml(lang) {
  const copy = OFFLINE_COPY[lang] || OFFLINE_COPY.es;
  return (
    '<!doctype html><html lang="' + lang + '"><meta charset="utf-8">' +
    '<meta name="viewport" content="width=device-width, initial-scale=1">' +
    '<title>' + copy.title + '</title>' +
    // Foco visible AA para quien reintenta con teclado: el botón es la única
    // acción de la página y no puede depender del outline por defecto sobre
    // fondo oscuro.
    '<style>button:focus-visible{outline:3px solid #2dd4bf;outline-offset:2px}</style>' +
    '<body style="background:#0a0a0b;color:#d1d5db;font-family:system-ui,sans-serif;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0">' +
    // <main>: el aviso es el contenido de la página y debe estar dentro de un
    // landmark (axe «region», visto en el barrido móvil de la ronda 3).
    '<main style="text-align:center;padding:24px">' +
    '<h1 style="font-size:20px;color:#f3f4f6">' + copy.heading + '</h1>' +
    '<p style="font-size:14px;color:#9ca3af">' + copy.body + '</p>' +
    // Al volver la red la pagina se recarga sola: en 3G flojo el usuario no
    // tiene que estar mirando el aviso para pulsar Reintentar.
    '<script>addEventListener("online",function(){location.reload()})</' + 'script>' +
    '<button type="button" onclick="location.reload()" style="margin-top:16px;min-height:44px;min-width:44px;padding:10px 20px;border-radius:8px;border:1px solid #374151;background:#1f2937;color:#f3f4f6;font-size:14px;font-weight:600;cursor:pointer">' + copy.retry + '</button>' +
    '</main></body></html>'
  );
}

function offlineLang(request) {
  const header = request.headers?.get?.('accept-language') || '';
  // Primer idioma de la lista que sea es o en manda; el resto no se sirve.
  for (const part of header.split(',')) {
    const tag = part.trim().split(';')[0].toLowerCase();
    if (tag === 'en' || tag.startsWith('en-')) return 'en';
    if (tag === 'es' || tag.startsWith('es-')) return 'es';
  }
  return 'es';
}

self.addEventListener('install', (event) => {
  // Sin precache: nada que preinstalar. skipWaiting CONTROLADO: una versión
  // normal NO se impone a mitad de sesión; espera a que se cierren las
  // pestañas con el SW viejo o a que la página mande {type:'SKIP_WAITING'}
  // (listener abajo). La excepción es el kill-switch: ahí interesa tomar el
  // control cuanto antes para neutralizar el SW roto.
  if (KILL_SWITCH) {
    event.waitUntil(self.skipWaiting());
  }
});

self.addEventListener('message', (event) => {
  if (event.data?.type === 'GET_SW_VERSION') {
    event.ports?.[0]?.postMessage({ type: 'SW_VERSION', version: SW_VERSION });
    return;
  }
  // Activación deliberada desde la página (p. ej. un aviso «hay nueva
  // versión»): solo la página decide cuándo salta el SW en espera.
  if (event.data && event.data.type === 'SKIP_WAITING' && !KILL_SWITCH) {
    self.skipWaiting();
  }
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      // Limpieza de versiones viejas, incluida la caché 'cavaai-shell-v1' que
      // guardaba '/'. Con kill-switch se borra TODO, incluida la actual.
      .then((keys) =>
        Promise.all(keys.filter((key) => KILL_SWITCH || key !== CACHE).map((key) => caches.delete(key)))
      )
      .then(() => (KILL_SWITCH ? self.registration.unregister() : undefined))
      .then(() => self.clients.claim())
  );
});

function isImmutableStatic(url) {
  return (
    url.origin === self.location.origin &&
    (url.pathname.startsWith('/_next/static/') || url.pathname.startsWith('/assets/'))
  );
}

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET') return;

  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return; // APIs externas: fuera
  if (url.pathname.startsWith('/api/')) return; // datos vivos: nunca cache
  if (isImmutableStatic(url)) {
    // Estáticos con hash en el nombre: cache-first (son inmutables).
    event.respondWith(
      caches.match(request).then(
        (cached) =>
          cached ||
          fetch(request).then((response) => {
            // Solo se cachean respuestas limpias, sin Set-Cookie.
            if (response.ok && !response.headers.has('set-cookie')) {
              const copy = response.clone();
              caches.open(CACHE).then((cache) => cache.put(request, copy));
            }
            return response;
          })
      )
    );
    return;
  }

  if (request.mode === 'navigate') {
    // Navegaciones: solo red. Sin cache de '/' ni de ninguna ruta autenticada;
    // si la red falla, página sintética honesta (sin lectura offline).
    // Techo de 15 s: con la radio muerta o un portal cautivo el fetch de
    // navegación puede colgar minutos (pantalla en blanco en 3G flojo)
    // antes de que el navegador se rinda; pasado el techo se enseña el
    // aviso con reintento, que es recuperable, en vez de esperar a ciegas.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 15_000);
    event.respondWith(
      fetch(request, { signal: controller.signal })
        .catch(
          () =>
            new Response(offlineHtml(offlineLang(request)), {
              headers: { 'Content-Type': 'text/html; charset=utf-8' },
            })
        )
        .finally(() => clearTimeout(timer))
    );
  }
});

/*
 * Web Push: avisos de alertas (macro, DCA, filings...). El servidor firma con
 * VAPID y solo envia a quien activo el permiso Y eligio ese tipo de evento.
 * El texto llega ya redactado en español; aqui solo se muestra. Nada se
 * cachea ni se lee de la red.
 */
self.addEventListener('push', (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (_error) {
    data = {};
  }
  const title = typeof data.title === 'string' && data.title ? data.title : 'GerarAI';
  const body = typeof data.body === 'string' ? data.body : '';
  // Solo rutas internas: un payload nunca puede abrir un sitio externo.
  const url = typeof data.url === 'string' && data.url.startsWith('/') && !data.url.startsWith('//') ? data.url : '/alerts';
  const tag = typeof data.tag === 'string' ? data.tag : undefined;
  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      tag,
      icon: '/assets/icons/icon-192.png',
      badge: '/assets/icons/badge-96.png',
      data: { url },
    })
  );
});

/*
 * Rotación de la suscripción: el navegador puede invalidar el endpoint y
 * crear otro sin abrir la app. Sin este handler el dispositivo quedaba
 * muerto en silencio (el panel seguía contándolo) hasta abrir /alerts.
 * Se re-suscribe con las mismas opciones (misma clave VAPID) y se registra
 * en la ruta propia con la cookie de sesión; sin sesión el servidor
 * responde 401 y la reparación al abrir /alerts sigue siendo el respaldo.
 * Nunca se re-suscribe si no había suscripción anterior: eso sería dar de
 * alta un dispositivo que el usuario no activó.
 */
function pushKeyToBase64Url(buffer) {
  if (!buffer) return '';
  let binary = '';
  new Uint8Array(buffer).forEach((byte) => { binary += String.fromCharCode(byte); });
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

self.addEventListener('pushsubscriptionchange', (event) => {
  const oldSubscription = event.oldSubscription;
  if (!oldSubscription) return;
  event.waitUntil(
    (event.newSubscription
      ? Promise.resolve(event.newSubscription)
      : self.registration.pushManager.subscribe(oldSubscription.options)
    ).then((subscription) =>
      fetch('/api/alerts/push/subscriptions', {
        method: 'POST',
        credentials: 'include',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({
          endpoint: subscription.endpoint,
          keys: {
            p256dh: pushKeyToBase64Url(subscription.getKey('p256dh')),
            auth: pushKeyToBase64Url(subscription.getKey('auth')),
          },
          remove_endpoint: oldSubscription.endpoint,
        }),
      })
    ).catch(() => undefined)
  );
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const target = new URL((event.notification.data && event.notification.data.url) || '/alerts', self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((windows) => {
      for (const client of windows) {
        if (client.url === target && 'focus' in client) return client.focus();
      }
      return self.clients.openWindow(target);
    })
  );
});
