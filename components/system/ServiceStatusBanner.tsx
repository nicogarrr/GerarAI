'use client';

import { Info, RefreshCw, X } from 'lucide-react';
import { usePathname } from 'next/navigation';
import { useCallback, useEffect, useRef, useState } from 'react';

import { useOnlineStatus } from '@/hooks/useOnlineStatus';
import { useLocale, useT } from '@/lib/i18n/client';
import type { BackendStatus, ProviderIssue } from '@/lib/system/backend-status-probe';
import {
  classifyProbeResponse,
  parseProbeSince,
  PROBE_CLIENT_TIMEOUT_MS,
  PROBE_CONFIRM_RETRY_MS,
  PROBE_POLL_MS,
  PROBE_UNKNOWN_CONFIRMATIONS,
} from '@/lib/system/status-probe-reading';

const POLL_MS = PROBE_POLL_MS;
const DISMISS_KEY = 'gerarai:service-banner-dismissed';
// Mayor que el presupuesto servidor de la sonda (5 s): abortar a los
// 5 s convertía una respuesta lenta pero válida en «sin comprobar».
const CHECK_TIMEOUT_MS = PROBE_CLIENT_TIMEOUT_MS;

type Labels = { degraded: string; unknown: string; details: string };

// Rutas que muestran precio o fundamentales: solo ahí avisa un degradado
// SOLO de proveedores. En comunidad, ajustes, biblioteca (knowledge),
// moderación y demás pantallas sin dato de mercado era ruido permanente
// en cada página; el degradado genérico, el «sin comprobar» y la caída
// siguen siendo globales. Lista blanca (no negra): una ruta nueva sin
// precio no hereda el aviso por omisión.
const PROVIDER_DATA_PREFIXES = [
  '/empresa', '/inicio', '/hoy', '/portfolio', '/watchlist', '/stocks',
  '/research', '/mercados', '/screener', '/screeners', '/comparador',
  '/discover', '/search', '/alerts', '/calendar', '/cripto', '/dca',
  '/insider', '/ownership', '/politicos', '/propicks', '/recomendaciones',
  '/risk', '/cuellos', '/deals', '/paper-trading', '/track-record',
  '/temas', '/macro-calendar', '/knowledge-graph', '/demo', '/ejemplo', '/t',
] as const;
// Dentro de /research, noticias/fuentes/asistente y el foro de una ficha
// no pintan precio ni fundamentales propios.
const PROVIDER_DATA_EXCLUSIONS = [
  '/research/news', '/research/sources', '/research/assistant',
] as const;

export function isProviderDataRoute(pathname: string | null): boolean {
  if (!pathname) return false;
  // Prefijo de idioma (/en/...) no cambia la pantalla.
  const path = (pathname.replace(/^\/en(?=\/|$)/, '') || '/').replace(/\/$/, '') || '/';
  if (path === '/') return true;
  if (PROVIDER_DATA_EXCLUSIONS.some((prefix) => path === prefix || path.startsWith(`${prefix}/`))) return false;
  if (/^\/research\/[^/]+\/foro(?:\/|$)/.test(path)) return false;
  return PROVIDER_DATA_PREFIXES.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));
}

type Status = BackendStatus | 'unknown';

// Solo la IA degradada (cuota agotada hasta su renovación) no es una
// degradación del servicio para el resto de pantallas: el aviso claro va
// una vez donde se usa la IA (AiAvailabilityNotice, con fecha) y /estado
// sigue mostrando el componente llm degradado. La banda global en cada
// página era ruido genérico («algún componente…») duplicando ese aviso.
// Solo se suprime con prueba completa: components presente, llm no-ok y
// todos los demás componentes ok. Sin components o con otro componente
// no-ok, la banda se pinta como siempre.
function isLlmOnlyDegraded(data: unknown): boolean {
  if (!data || typeof data !== 'object' || !('components' in data)) return false;
  const components = data.components;
  if (!components || typeof components !== 'object') return false;
  const entries = Object.entries(components as Record<string, unknown>);
  return entries.length > 1
    && entries.some(([name, value]) => name === 'llm' && value !== 'ok')
    && entries.every(([name, value]) => name === 'llm' || value === 'ok');
}

// Una comprobación incompleta o una sonda ilegible no confirman una caída.
// Mismo contrato que /estado: HTTP 200 puede ser un servicio degradado.
type ProbeResult = { status: Status; providersOnly: boolean; providerIssues: ProviderIssue[]; since: string | null };

/**
 * Hora de Madrid siempre, con su sigla (CET/CEST), como /estado: fijada
 * la zona, banner y detalle coinciden esté donde esté el navegador.
 * Sin segundos (falsa precisión) y con fecha si no es hoy en Madrid:
 * un degradado puede durar días y «desde las 16:35» a secas engaña.
 */
function formatSince(iso: string, locale: string): string {
  const date = new Date(iso);
  const day = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit',
  });
  const sameDay = day.format(date) === day.format(new Date());
  return new Intl.DateTimeFormat(locale === 'en' ? 'en-GB' : 'es-ES', {
    ...(sameDay ? {} : { day: 'numeric', month: 'short' }),
    hour: '2-digit', minute: '2-digit',
    timeZone: 'Europe/Madrid', timeZoneName: 'short',
  }).format(date);
}

/** Detalle real de proveedores degradados, validado contra la lista blanca. */
function parseProviderIssues(data: unknown): ProviderIssue[] {
  if (!data || typeof data !== 'object' || !('providerIssues' in data)) return [];
  const raw = data.providerIssues;
  if (!Array.isArray(raw)) return [];
  return raw.filter((issue): issue is ProviderIssue =>
    typeof issue === 'object' && issue !== null
    && typeof (issue as ProviderIssue).key === 'string'
    && typeof (issue as ProviderIssue).name === 'string'
    && ['rate_limited', 'circuit_open', 'probing'].includes((issue as ProviderIssue).reason));
}

// Solo proveedores (precios/fundamentales) degradados, con la IA como
// mucho también degradada y el resto ok: el aviso nombra qué se ve
// afectado en vez del genérico «algún componente…». Sin prueba
// completa de components no se afirma: manda el mensaje genérico.
function isProvidersOnlyDegraded(data: unknown): boolean {
  if (!data || typeof data !== 'object' || !('components' in data)) return false;
  const components = data.components;
  if (!components || typeof components !== 'object') return false;
  const entries = Object.entries(components as Record<string, unknown>);
  return entries.length > 1
    && entries.some(([name, value]) => name === 'providers' && value !== 'ok')
    && entries.every(([name, value]) => name === 'providers' || name === 'llm' || value === 'ok');
}

async function readStatus(signal: AbortSignal): Promise<ProbeResult> {
  try {
    const res = await fetch('/api/backend-status', { cache: 'no-store', signal });
    // El cuerpo se lee también en 5xx: la sonda declara la caída en el
    // cuerpo con su `since` y tirarlo dejaba la banda sin hora justo en
    // el caso grave. Pero un 5xx SIN ese contrato (502 del proxy, HTML)
    // no confirma caída alguna: es «sin comprobar», igual que en
    // /estado, y necesita confirmación antes de pintarse.
    const data: unknown = await res.json().catch(() => null);
    const resolved: Status = classifyProbeResponse(data);
    if (resolved === 'degraded' && isLlmOnlyDegraded(data)) return { status: 'ok', providersOnly: false, providerIssues: [], since: null };
    return {
      status: resolved,
      providersOnly: resolved === 'degraded' && isProvidersOnlyDegraded(data),
      providerIssues: resolved === 'unknown' ? [] : parseProviderIssues(data),
      since: resolved === 'degraded' || resolved === 'down' ? parseProbeSince(data) : null,
    };
  } catch {
    return { status: 'unknown', providersOnly: false, providerIssues: [], since: null };
  }
}

export function ServiceStatusBanner(labels: Labels) {
  // Sin red ya lo anuncia OnlineBanner. Al reconectar se inicia una
  // comprobación nueva, sin reutilizar el último aviso ni su hora.
  const online = useOnlineStatus();
  return online ? <StatusProbe {...labels} /> : null;
}

function StatusProbe({ degraded, unknown, details }: Labels) {
  const pathname = usePathname();
  const t = useT();
  const locale = useLocale();
  const [status, setStatus] = useState<Status | null>(null);
  const [since, setSince] = useState<string | null>(null);
  const [providersOnly, setProvidersOnly] = useState(false);
  const [providerIssues, setProviderIssues] = useState<ProviderIssue[]>([]);
  const [checking, setChecking] = useState(false);
  const [dismissed, setDismissed] = useState<string | null>(() => {
    // localStorage: cerrar el aviso de ESTE incidente (misma firma
    // proveedor+motivo+since) vale también tras cerrar la pestaña o
    // remontar; un since nuevo es otro incidente y vuelve a avisar.
    // Se lee el cierre heredado de sessionStorage una vez (migración).
    try { return window.localStorage.getItem(DISMISS_KEY) ?? window.sessionStorage.getItem(DISMISS_KEY); } catch { return null; }
  });
  const pending = useRef<AbortController | null>(null);
  const unknownStreak = useRef(0);
  const confirmTimer = useRef<number | null>(null);
  const checkRef = useRef<() => Promise<void>>(async () => {});

  const check = useCallback(async () => {
    if (pending.current || !navigator.onLine || document.visibilityState !== 'visible') return;
    const controller = new AbortController();
    pending.current = controller;
    setChecking(true);
    const timeout = window.setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS);
    const next = await readStatus(controller.signal);
    window.clearTimeout(timeout);
    if (pending.current !== controller) return;
    pending.current = null;
    // Un solo sondeo ilegible (timeout de 5 s con el motor lento, un
    // 502 del borde, un 4xx transitorio) no sustituye el último estado
    // conocido ni se pinta como primer estado: la banda alternaba
    // degradado -> «sin comprobar» -> degradado, y al abrir la pestaña
    // anunciaba «sin comprobar»/caído antes de que la sonda confirmara
    // nada. El segundo desconocido seguido sí se pinta —ya no es un
    // parpadeo— y entre ambos va un reintento corto, sin esperar al
    // sondeo del minuto. Misma regla que /estado.
    if (next.status === 'unknown') {
      unknownStreak.current += 1;
      if (unknownStreak.current < PROBE_UNKNOWN_CONFIRMATIONS) {
        setChecking(false);
        if (confirmTimer.current === null) {
          confirmTimer.current = window.setTimeout(() => {
            confirmTimer.current = null;
            void checkRef.current();
          }, PROBE_CONFIRM_RETRY_MS);
        }
        return;
      }
    } else {
      unknownStreak.current = 0;
      if (confirmTimer.current !== null) {
        window.clearTimeout(confirmTimer.current);
        confirmTimer.current = null;
      }
    }
    // Recuperado (o caído, que no se puede cerrar): el cierre guardado
    // era de ESE incidente. Sin retirarlo, un degradado nuevo horas
    // después, con la misma firma, nacía ya cerrado por el cierre del
    // anterior y la banda no volvía a avisar en toda la sesión.
    if (next.status === 'ok' || next.status === 'down') {
      setDismissed(null);
      try {
        window.localStorage.removeItem(DISMISS_KEY);
        window.sessionStorage.removeItem(DISMISS_KEY);
      } catch { /* sin storage, vale para esta visita */ }
    }
    setStatus(next.status);
    setProvidersOnly(next.providersOnly);
    setProviderIssues(next.providerIssues);
    setSince(next.since);
    setChecking(false);
  }, []);

  useEffect(() => {
    checkRef.current = check;
  }, [check]);

  useEffect(() => {
    void check();
    const timer = setInterval(check, POLL_MS);
    document.addEventListener('visibilitychange', check);
    return () => {
      clearInterval(timer);
      if (confirmTimer.current !== null) window.clearTimeout(confirmTimer.current);
      confirmTimer.current = null;
      document.removeEventListener('visibilitychange', check);
      pending.current?.abort();
      pending.current = null;
    };
  }, [check]);

  // Aviso de limitaciones cerrable de forma persistente: un degradado de
  // proveedores puede durar horas (cuota/freno) y la banda en cada
  // pantalla se volvía ruido permanente; /estado sigue mostrando el
  // componente y cada pantalla declara la fecha de su dato. La firma
  // distingue el tipo de aviso: si empeora a caída (o cambia de
  // degradado genérico a proveedores) vuelve a pintarse. Una caída
  // real no se puede cerrar.
  // La firma incluye QUE proveedores fallan: cerrar el aviso de Yahoo no
  // esconde un fallo nuevo de SEC EDGAR que aparezca después. Y el
  // `since` del servidor: cerrar el degradado de las 10:00 no esconde
  // el de las 18:00 aunque sea del mismo tipo, ni siquiera si la
  // recuperación ocurrió con la pestaña cerrada y el cierre quedó en
  // localStorage (el mismo incidente sondea siempre con su since; al
  // recuperar, el sondeo retira el cierre guardado).
  const issueSignature = providerIssues.map((issue) => `${issue.key}:${issue.reason}`).join(',');
  const signature = status === 'degraded' ? `degraded:${providersOnly ? 'providers' : 'generic'}:${issueSignature}:${since ?? ''}`
    : status === 'unknown' ? 'unknown' : null;
  // Con detalle real se nombra el proveedor y el motivo («Yahoo Finance
  // (límite de peticiones) con limitaciones…»); sin detalle, el mensaje
  // genérico de siempre, sin inventar causa.
  const providersDetail = providerIssues.length > 0
    ? t('ui.system.providersDegradedDetail', {
        providers: new Intl.ListFormat(locale === 'en' ? 'en-GB' : 'es-ES', { style: 'long', type: 'conjunction' })
          .format(providerIssues.map((issue) => t(
            issue.reason === 'rate_limited' ? 'ui.system.providerReasonRateLimited'
              : issue.reason === 'circuit_open' ? 'ui.system.providerReasonCircuitOpen'
                : 'ui.system.providerReasonProbing',
            { name: issue.name },
          ))),
      })
    : null;
  // La causa conocida no se tira: si hay detalle de proveedor se nombra
  // siempre. Antes solo salía cuando proveedores era lo único degradado
  // (con prueba completa de components); en cualquier otro degradado el
  // banner quedaba genérico sin decir qué proveedor fallaba ni por qué.
  // Si además hay otro componente degradado, el genérico se conserva y el
  // detalle se añade, para no minimizar el resto.
  // Solo proveedores degradados: el aviso vive donde hay precio o
  // fundamentales. Genérico/desconocido/caída no se acotan por ruta.
  const providersOnlyHiddenHere = status === 'degraded' && providersOnly && !isProviderDataRoute(pathname);
  const message = providersOnlyHiddenHere ? null
    : signature !== null && dismissed === signature ? null
    : status === 'degraded' && providersOnly ? (providersDetail ?? t('ui.system.providersDegraded'))
    : status === 'degraded' && providersDetail ? `${degraded} ${providersDetail}`
    : status === 'degraded' ? degraded
    : status === 'unknown' ? unknown
      : status === 'down' ? t('ui.system.maintenanceBanner') : null;
  // La hora solo acompaña a un aviso visible: cerrada la banda, la
  // región viva quedaba anunciando la hora sola, sin mensaje.
  const sinceLabel = message && since ? formatSince(since, locale) : null;
  const dismiss = () => {
    if (signature === null) return;
    setDismissed(signature);
    try {
      window.localStorage.setItem(DISMISS_KEY, signature);
      window.sessionStorage.removeItem(DISMISS_KEY);
    } catch { /* sin storage, vale para esta visita */ }
  };

  // :has reacciona al montar/desmontar BackendOffline durante la navegación
  // sin esperar al próximo sondeo. La región viva existe antes del aviso.
  return (
    <div
      data-service-banner={message ? true : undefined}
      className={message
        ? 'flex w-full items-center justify-center gap-1 border-b border-gray-700 bg-surface-2 pl-[calc(0.75rem+env(safe-area-inset-left))] pr-[calc(0.5rem+env(safe-area-inset-right))] text-sm text-gray-300 sm:gap-4 [body:has([data-backend-offline])_&]:hidden'
        : 'sr-only'}
    >
      <span role="status" aria-live="polite" aria-atomic="true" className="min-w-0 py-1">
        {message}
        {sinceLabel ? ` ${t('ui.system.degradedSince', { time: sinceLabel })}` : null}
      </span>
      {message && (
        <>
          <a
            href="/estado"
            title={details}
            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-md text-teal-300 underline underline-offset-4 hover:bg-gray-700 focus-visible:outline-offset-[-2px]"
          >
            <Info aria-hidden="true" className="size-4" />
            <span className="sr-only lg:not-sr-only">{details}</span>
          </a>
          <button
            className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center gap-2 rounded-md font-semibold text-gray-100 hover:bg-gray-700 focus-visible:outline-offset-[-2px]"
            title={t('common.actions.retry')}
            aria-busy={checking}
            aria-disabled={checking}
            onClick={() => void check()}
            type="button"
          >
            <RefreshCw aria-hidden="true" className={checking ? 'size-4 motion-safe:animate-spin' : 'size-4'} />
            <span className="sr-only md:not-sr-only">{t('common.actions.retry')}</span>
          </button>
          {signature !== null && (
            <button
              className="inline-flex min-h-11 min-w-11 shrink-0 items-center justify-center rounded-md text-gray-300 hover:bg-gray-700 focus-visible:outline-offset-[-2px]"
              title={t('common.actions.close')}
              aria-label={t('common.actions.close')}
              onClick={dismiss}
              type="button"
            >
              <X aria-hidden="true" className="size-4" />
            </button>
          )}
        </>
      )}
    </div>
  );
}

export default ServiceStatusBanner;
