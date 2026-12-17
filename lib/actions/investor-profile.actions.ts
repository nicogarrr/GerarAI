'use server';

import { z } from 'zod';

import { requireAuthenticatedUser } from '@/lib/auth/require-user';
import { backendMessageForRequest } from '@/lib/research/backend-error-locale';
import { jsonBody, researchRequest } from '@/lib/research/client';
import { AppError } from '@/lib/types/errors';
import { validateUsername } from '@/lib/auth/username-policy';

/**
 * Perfil inversor opt-in: cartera pública (solo símbolos y pesos), seguir
 * inversor y copiar cartera sin órdenes. Las reglas de privacidad las
 * impone el backend (sin opt-in, 404). Un fallo de lectura no es una
 * confirmación de que el titular haya cerrado su perfil.
 */

export type ProfileSettings = {
  username: string | null;
  bio: string;
  profile_public: boolean;
  portfolio_public: boolean;
  exists: boolean;
};

export type PortfolioWeight = {
  symbol: string;
  company: string | null;
  weight_pct: number | null;
};

// Solo los campos que presenta la ficha. Un 200 truncado o de otra cuenta
// no debe habilitar botones sobre un inversor distinto al de la ruta.
const weight = z.object({
  symbol: z.string().trim().min(1),
  company: z.string().nullish(),
  weight_pct: z.number().nullish(),
});
const investorProfile = z.object({
  username: z.string(),
  bio: z.string(),
  mine: z.boolean(),
  following: z.boolean(),
  followers: z.number().int().nonnegative(),
  following_count: z.number().int().nonnegative(),
  portfolio_public: z.boolean(),
  portfolio: z.object({
    items: z.array(weight),
    items_total: z.number().int().nonnegative().nullish(),
    truncated: z.boolean().nullish(),
    weights_unavailable_reason: z.literal('mixed_valuation_bases').nullish(),
  }).nullable(),
  theses: z.array(z.object({
    ticker: z.string().trim().min(1).nullish(), company: z.string().nullish(),
    version: z.number().int(), updated_at: z.string().min(1),
    title: z.string().nullish(),
    publication_id: z.number().int().positive().nullish(),
    visibility: z.enum(['public', 'paid']).nullish(),
  })),
  lists: z.array(z.object({
    id: z.number().int(), title: z.string(), description: z.string(), items: z.array(weight),
    items_total: z.number().int().nonnegative().nullish(),
  })),
  updated_at: z.string().min(1),
}).refine((data) => data.portfolio_public === (data.portfolio !== null))
  .refine((data) => !data.portfolio?.weights_unavailable_reason || data.portfolio.items.length === 0);

export type InvestorProfile = z.infer<typeof investorProfile>;

export type ProfileSummary = {
  username: string;
  bio: string;
  mine: boolean;
  following: boolean;
  followers: number;
  portfolio_public: boolean;
};

export type CopyPortfolioResult = {
  added: number;
  already: number;
  author: string;
  items: PortfolioWeight[];
  items_total?: number;
  truncated?: boolean;
  omitted?: number;
  orders_placed: boolean;
};

type Result<T> = { ok: true; data: T } | { ok: false; status?: number; message?: string };

async function run<T>(task: () => Promise<T>): Promise<Result<T>> {
  try {
    await requireAuthenticatedUser();
    return { ok: true, data: await task() };
  } catch (error) {
    if (!(error instanceof AppError)) return { ok: false };
    const status = error.statusCode;
    if (status >= 400 && status < 500 && status !== 401 && error.code !== 'EXTERNAL_API_ERROR') {
      return { ok: false, status, message: await backendMessageForRequest(error.message) };
    }
    return { ok: false, status };
  }
}

const profilePath = (username: string) =>
  `/api/community/profiles/${encodeURIComponent(username.trim().toLowerCase())}`;

function checkedSettings(data: ProfileSettings): ProfileSettings {
  if (
    !data || (data.username !== null && (typeof data.username !== 'string' || !data.username.trim()))
    || typeof data.bio !== 'string' || typeof data.profile_public !== 'boolean'
    || typeof data.portfolio_public !== 'boolean'
  ) throw new Error('profile settings');
  return { ...data, portfolio_public: data.profile_public && data.portfolio_public };
}

export async function getMyProfileSettings() {
  return run(async () => checkedSettings(await researchRequest<ProfileSettings>('/api/community/profile/me', {
    fast: true, retryOnTimeout: false,
  })));
}

export async function updateMyProfileSettings(input: {
  bio: string;
  profile_public: boolean;
  portfolio_public: boolean;
}) {
  return run(async () => {
    if (
      typeof input?.bio !== 'string' || typeof input.profile_public !== 'boolean'
      || typeof input.portfolio_public !== 'boolean'
    ) throw new Error('profile settings');
    return checkedSettings(await researchRequest<ProfileSettings>('/api/community/profile/me', {
      method: 'PUT', retryOnRateLimit: false,
      body: jsonBody({
        bio: input.bio, profile_public: input.profile_public,
        portfolio_public: input.profile_public && input.portfolio_public,
      }),
    }));
  });
}

export async function getInvestorProfile(username: string): Promise<Result<InvestorProfile>> {
  const result = await run(async () => {
    const name = validateUsername(typeof username === 'string' ? username.trim().replace(/^@/, '') : '');
    if (!name.ok) throw new AppError('profile', 'NOT_FOUND', 404);
    const data = investorProfile.parse(await researchRequest<unknown>(
      profilePath(name.username), { fast: true, retryOnTimeout: false }));
    if (data.username !== name.username) throw new Error('profile mismatch');
    return data;
  });
  // Un perfil privado y uno que no existe comparten destino y mensaje.
  if (!result.ok) return { ok: false, status: result.status === 403 ? 404 : result.status };
  return result;
}

export async function getDiscoverProfiles() {
  return run(async () => {
    const data = await researchRequest<{ profiles: ProfileSummary[] }>(
      '/api/community/profiles', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.profiles)) throw new Error('profiles');
    return data.profiles;
  });
}

export async function getFollowingProfiles() {
  return run(async () => {
    const data = await researchRequest<{ profiles: ProfileSummary[] }>(
      '/api/community/profiles/following', { fast: true, retryOnTimeout: false });
    if (!Array.isArray(data?.profiles)) throw new Error('profiles');
    return data.profiles;
  });
}

export async function followInvestor(username: string) {
  return run(() => researchRequest<{ followed: boolean; author?: string }>(
    `${profilePath(username)}/follow`, { method: 'POST', retryOnRateLimit: false }));
}

export async function unfollowInvestor(username: string) {
  return run(() => researchRequest<{ followed: boolean }>(
    `${profilePath(username)}/follow`, { method: 'DELETE' }));
}

/** Copia símbolos a tu watchlist y devuelve los pesos objetivo. Sin órdenes. */
export async function copyInvestorPortfolio(username: string) {
  return run(() => researchRequest<CopyPortfolioResult>(
    `${profilePath(username)}/copy-portfolio`,
    { method: 'POST', retryOnRateLimit: false }));
}
