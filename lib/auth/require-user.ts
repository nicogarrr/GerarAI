import { cache } from 'react';
import { headers } from 'next/headers';

import { getAuth } from '@/lib/better-auth/auth';
import { isTradingHorizon, type TradingHorizon } from '@/lib/profile/horizon';
import { parseExperienceModeChoice, type ExperienceMode } from '@/lib/ui/experience-mode';
import { parseTextSizeChoice, type TextSize } from '@/lib/ui/text-size';
import { parseBenchmarkSpec } from '@/lib/portfolio/benchmark-catalog';
import { parseHomeLayout, serializeHomeLayout } from '@/lib/home/home-layout';
import { parseSavedStocksSpec, serializeSavedStocksSpec } from '@/lib/search/saved-stocks-spec';
import { parseViewPrefsSpec, serializeViewPrefsSpec } from '@/lib/ui/view-prefs-spec';
import { AppError, AuthenticationError } from '@/lib/types/errors';
import {
  ACCOUNT_PENDING_CODE,
  ACCOUNT_PENDING_MESSAGE,
  ACCOUNT_REJECTED_CODE,
  ACCOUNT_REJECTED_MESSAGE,
  isAccountActive,
  normalizeAccountStatus,
} from '@/lib/auth/account-approval';

export type AuthenticatedUser = {
  id: string;
  email?: string | null;
  name?: string | null;
  /** Nombre público elegido (fase 3); null en cuentas antiguas sin él. */
  username: string | null;
  /** Horizonte guardado (intradia/corto/medio/largo); null si no eligió. */
  tradingHorizon: TradingHorizon | null;
  /** Nivel de detalle guardado en la cuenta; null/ausente si no eligió
   *  (el onboarding le ofrece elegir; la cookie es el respaldo local). */
  experienceMode?: ExperienceMode | null;
  /** Tamaño de letra guardado en la cuenta; null si no eligió. */
  textSize?: TextSize | null;
  /** Referencia de comparación guardada (preset o custom:...); null si no eligió. */
  benchmarkPreference: string | null;
  /** Inicio configurable guardado (spec canónica); null = orden por defecto. */
  homeLayout: string | null;
  /** Favoritos/recientes/comparador (spec canónica); null = sin definir en cuenta; undefined = corrupto/no disponible. */
  savedStocks?: string | null;
  /** Preferencias de vista (spec canónica); null = sin definir o ilegible. */
  viewPrefs?: string | null;
};

/**
 * Resolución de sesión deduplicada POR PETICIÓN (React cache).
 *
 * Antes cada llamada a `requireAuthenticatedUser` ejecutaba
 * `auth.api.getSession`, que valida la sesión contra MongoDB. Una página
 * como /watchlist la invoca decenas de veces por render (layout, acciones y
 * cada fetch a proveedores vía fetchJSON/research-identity), así que una
 * sola vista provocaba ~100+ lecturas de sesión a Atlas en cadena paralela:
 * era el tramo dominante del tiempo de render de servidor.
 *
 * La sesión es inmutable dentro de la petición: la cookie no cambia durante
 * el render, así que resolverla una vez por petición no altera la semántica.
 * Las mutaciones (server actions invocadas desde cliente) son peticiones
 * independientes y vuelven a validar.
 */
const resolveSessionUser = cache(async (): Promise<AuthenticatedUser> => {
  const auth = await getAuth();
  const session = await auth.api.getSession({ headers: await headers() });
  const user = session?.user;
  if (!user?.id) {
    throw new AuthenticationError('User not authenticated');
  }
  // Gate central de aprobación: una sesión de una cuenta pending/rejected
  // (p.ej. creada antes de un rechazo) no abre la app. Coste cero: la sesión
  // ya está cargada y accountStatus viaja en ella (additionalFields). Las
  // cuentas sin el campo (anteriores a la función) cuentan como aprobadas.
  const rawStatus = (user as { accountStatus?: unknown }).accountStatus;
  if (!isAccountActive(rawStatus)) {
    const status = normalizeAccountStatus(rawStatus);
    throw new AppError(
      status === 'rejected' ? ACCOUNT_REJECTED_MESSAGE : ACCOUNT_PENDING_MESSAGE,
      status === 'rejected' ? ACCOUNT_REJECTED_CODE : ACCOUNT_PENDING_CODE,
      403,
    );
  }
  // El username viaja en la sesión (plugin username de better-auth): leerlo
  // aquí no añade ninguna consulta.
  const username = (user as { username?: unknown }).username;
  const rawTradingHorizon = (user as { tradingHorizon?: unknown }).tradingHorizon;
  return {
    id: user.id,
    email: user.email,
    name: user.name,
    username: typeof username === 'string' && username.length > 0 ? username : null,
    tradingHorizon: isTradingHorizon(rawTradingHorizon) ? rawTradingHorizon : null,
    experienceMode: parseExperienceModeChoice((user as { experienceMode?: unknown }).experienceMode),
    textSize: parseTextSizeChoice((user as { textSize?: unknown }).textSize),
    benchmarkPreference: parseBenchmarkSpec((user as { benchmarkPreference?: unknown }).benchmarkPreference)?.spec ?? null,
    homeLayout: (() => {
      const layout = parseHomeLayout((user as { homeLayout?: unknown }).homeLayout);
      return layout ? serializeHomeLayout(layout) : null;
    })(),
    savedStocks: (() => {
      const raw = (user as { savedStocks?: unknown }).savedStocks;
      if (raw === undefined || raw === null) return null;
      const parsed = parseSavedStocksSpec(raw);
      return parsed ? serializeSavedStocksSpec(parsed) : undefined;
    })(),
    viewPrefs: (() => {
      const parsed = parseViewPrefsSpec((user as { viewPrefs?: unknown }).viewPrefs);
      return parsed ? serializeViewPrefsSpec(parsed) : null;
    })(),
  };
});

/** Resolve identity server-side; caller-supplied user IDs are never trusted. */
export async function requireAuthenticatedUser(): Promise<AuthenticatedUser> {
  // P1: el bypass E2E exigía solo NODE_ENV!=production. Si un contenedor prod
  // arranca con NODE_ENV=development por error, el bypass se activaba.
  // Ahora exige además APP_ENV=test (o E2E_AUTH_SECRET coincidente).
  // El bypass exige APP_ENV=test de forma estricta. Un E2E_AUTH_SECRET
  // cualquiera NO vale: antes bastaba con que la variable existiera, asi que
  // cualquier despliegue con un secreto arbitrario dejaba la auth abierta.
  if (
    process.env.E2E_AUTH_BYPASS === '1' &&
    process.env.NODE_ENV !== 'production' &&
    process.env.APP_ENV === 'test'
  ) {
    return { id: 'e2e-browser-user', email: 'browser@gerarai.test', name: 'Browser Analyst', username: 'browser_analyst', tradingHorizon: null, experienceMode: null, textSize: null, benchmarkPreference: null, homeLayout: null, savedStocks: null, viewPrefs: null };
  }
  return resolveSessionUser();
}
